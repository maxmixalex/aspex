#include "ax_archive_directory_native.h"
#include "ax_stock_file_proof.h"
#include "stock_file_scope_internal.h"
#include "stock_fs_borrow_internal.h"
#include "stock_journal_native.h"
#include "stock_name_opaque.h"

#define FILE_EOF 0xf0305008u
#define HANDLE_COUNT 8u

static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static uint32_t same(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static void copy(void* a, const void* b, uint32_t bytes) {
  uint8_t* x = a;
  const uint8_t* y = b;
  for (uint32_t i = 0; i < bytes; ++i)
    x[i] = y[i];
}
static int32_t fail(struct ax_stock_file_reader* r, int32_t status) {
  if (!r)
    return AX_REMOVAL_E_ARGUMENT;
  if (!r->poisoned)
    r->first_status = status;
  r->poisoned = 1;
  if (r->child)
    ax_stock_fs_retain_error(r->child, r->parent, status);
  return status;
}
static uint32_t bound(const struct ax_stock_file_reader* r) {
  return r->child && r->parent && r->child->parent == r->parent && r->epoch &&
         r->child->epoch == r->epoch && r->parent->borrower == r->child &&
         r->parent->borrow_epoch == r->epoch;
}
static int32_t check(struct ax_stock_file_reader* r);
static int32_t enter(struct ax_stock_file_reader* r, uint32_t phase) {
  if (!r || r->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (r->busy)
    return fail(r, AX_REMOVAL_E_BUSY);
  if (r->phase != phase || r->poisoned)
    return fail(r, AX_REMOVAL_E_RECOVERY);
  r->busy = 1;
  int32_t status = check(r);
  if (status)
    r->busy = 0;
  return status;
}
static uint32_t scope_bound(const struct ax_stock_file_reader* r, const struct ax_stock_fs_io* io) {
  return r->child == io->child && r->parent == io->parent && r->epoch == io->epoch;
}
static int32_t retain_scope(struct ax_stock_file_reader* r, const struct ax_stock_fs_io* io,
                            int32_t status) {
  /* Preserve the authority captured before the callback, including when a
   * callback corrupts the reader's binding. Never follow a substituted pointer.
   */
  r->child = io->child;
  r->parent = io->parent;
  r->epoch = io->epoch;
  return fail(r, status);
}
static uint32_t owned_handles(const struct ax_stock_file_reader* r) {
  const struct ax_stock_fs_borrow* child = r->child;
  if (!child || child->directory_live > 1 || child->file_live > 1 ||
      child->directory_handle != r->directory_handle || child->file_handle != r->file_handle)
    return 0;
  if (child->directory_live &&
      (r->directory_handle < 0 || (uint32_t)r->directory_handle >= HANDLE_COUNT ||
       child->directory_open_attempted != 1 || child->directory_close_attempted))
    return 0;
  if (child->file_live && (r->file_handle < 0 || (uint32_t)r->file_handle >= HANDLE_COUNT ||
                           child->file_open_attempted != 1 || child->file_close_attempted))
    return 0;
  return (child->directory_live || r->directory_handle == -1) &&
         (child->file_live || r->file_handle == -1);
}
static int32_t scoped_pool(struct ax_stock_file_reader* r) {
  if (r->scope_active > 1 || r->child->scope_live != r->scope_active)
    return AX_REMOVAL_E_RECOVERY;
  if (!r->scope_active || !r->scope_ready)
    return 0;
  struct ax_archive_directory_state actual;
  int32_t status = ax_archive_directory_state_locked(&actual);
  if (status || r->poisoned || actual.fs.thread != r->scope.thread ||
      actual.fs.fs_owner != r->scope.fs_owner ||
      word(actual.handles[0] + 4) != r->scope.first_cluster)
    return AX_REMOVAL_E_CONFLICT;
  /* CWD identity and every non-owned pool entry stay exact. Actual dot slots
   * are read only through the owned stream in scan_exact/raw_slot; fd0 is
   * never treated as a readable directory stream. */
  for (uint32_t i = 0; i < HANDLE_COUNT; ++i) {
    uint32_t is_directory = r->directory_handle >= 0 && i == (uint32_t)r->directory_handle;
    uint32_t is_file = r->file_handle >= 0 && i == (uint32_t)r->file_handle;
    if (is_directory || is_file) {
      const uint8_t* current = actual.handles[i];
      if (i < 2 || r->scope_pool[i][0] || current[0] != 1 || current[1] ||
          current[2] != (is_directory ? 0x11u : 1u) ||
          word(current + 4) != (is_directory ? r->scope.first_cluster : r->first_cluster))
        return AX_REMOVAL_E_CONFLICT;
      uint32_t bit = is_directory ? 1u : 2u;
      uint8_t* saved = is_directory ? r->scope_directory_handle : r->initial_handle;
      if (!(r->scope_bound_handles & bit)) {
        copy(saved, current, 44);
        r->scope_bound_handles |= bit;
      } else {
        for (uint32_t j = 0; j < 44; ++j)
          if (!((j >= 8 && j <= 24) || (j >= 36 && j < 40)) && current[j] != saved[j])
            return AX_REMOVAL_E_CONFLICT;
      }
    } else if (r->scope_closed_mask & (1u << i)) {
      /* Only a certainly closed, previously inactive owned slot may retain
       * original cursor bytes. It must remain inactive. */
      if (i < 2 || actual.handles[i][0])
        return AX_REMOVAL_E_CONFLICT;
    } else if (!same(actual.handles[i], r->scope_pool[i], 44)) {
      return AX_REMOVAL_E_CONFLICT;
    }
  }
  return 0;
}
static int32_t io_begin(struct ax_stock_file_reader* r, struct ax_stock_fs_io* io) {
  if (!bound(r) || r->poisoned || !owned_handles(r))
    return fail(r, AX_REMOVAL_E_RECOVERY);
  int32_t status = ax_stock_fs_io_begin(r->child, io);
  if (!io->child)
    return fail(r, status ? status : AX_REMOVAL_E_RECOVERY);
  if (!scope_bound(r, io) || !owned_handles(r)) {
    retain_scope(r, io, AX_REMOVAL_E_RECOVERY);
    if (io->active)
      ax_stock_fs_io_end(io, AX_REMOVAL_E_RECOVERY);
    return AX_REMOVAL_E_RECOVERY;
  }
  if (!status)
    status = scoped_pool(r);
  if (!scope_bound(r, io))
    status = retain_scope(r, io, status ? status : AX_REMOVAL_E_RECOVERY);
  if (!status && !owned_handles(r))
    status = fail(r, AX_REMOVAL_E_RECOVERY);
  if (status) {
    if (io->active)
      ax_stock_fs_io_end(io, status);
    return fail(r, status);
  }
  return 0;
}
static int32_t io_end(struct ax_stock_file_reader* r, struct ax_stock_fs_io* io, int32_t status) {
  if (!scope_bound(r, io)) {
    retain_scope(r, io, status ? status : AX_REMOVAL_E_RECOVERY);
    status = status ? status : AX_REMOVAL_E_RECOVERY;
  }
  if (!status)
    status = scoped_pool(r);
  if (!scope_bound(r, io))
    status = retain_scope(r, io, status ? status : AX_REMOVAL_E_RECOVERY);
  status = ax_stock_fs_io_end(io, status);
  if (!scope_bound(r, io))
    return retain_scope(r, io, status ? status : AX_REMOVAL_E_RECOVERY);
  return status || r->poisoned || !owned_handles(r)
             ? fail(r, status ? status : AX_REMOVAL_E_RECOVERY)
             : 0;
}
static int32_t check(struct ax_stock_file_reader* r) {
  struct ax_stock_fs_io io = {0};
  int32_t status = io_begin(r, &io);
  return status ? status : io_end(r, &io, 0);
}
static int32_t directory(struct ax_stock_file_reader* r) {
  if (r->child->directory_live != 1 || r->child->directory_close_attempted ||
      r->child->directory_handle < 0 || (uint32_t)r->child->directory_handle >= HANDLE_COUNT)
    return fail(r, AX_REMOVAL_E_RECOVERY);
  struct ax_stock_fs_io io = {0};
  int32_t status = io_begin(r, &io);
  if (status)
    return status;
  status = ax_sj_handle(r->child->directory_handle, r->handle);
  status = io_end(r, &io, status ? AX_REMOVAL_E_CONFLICT : 0);
  if (!status && (r->handle[0] != 1 || r->handle[1] ||
                  (r->scope_active && word(r->handle + 4) != r->scope.first_cluster)))
    status = fail(r, AX_REMOVAL_E_CONFLICT);
  return status;
}
static int32_t raw_slot(struct ax_stock_file_reader* r, uint32_t index,
                        struct ax_archive_v2_slot* out) {
  uint64_t tokens[2];
  for (uint32_t pass = 0; pass < 2; ++pass) {
    int32_t status = directory(r);
    if (status)
      return status;
    uint8_t* data = pass ? r->raw_b : r->raw_a;
    for (uint32_t i = 0; i < 32; ++i)
      data[i] = pass ? 0x5a : 0xa5;
    struct ax_stock_fs_io io = {0};
    status = io_begin(r, &io);
    if (status)
      return status;
    tokens[pass] = ax_sj_raw_slot(r->child->directory_handle, index, data);
    status = io_end(r, &io, 0);
    if (status)
      return status;
  }
  int32_t status = directory(r);
  if (status)
    return status;
  uint32_t low = (uint32_t)tokens[0], high = (uint32_t)(tokens[0] >> 32);
  if (!low || high >= 4096u || (high & 31u) || tokens[0] != tokens[1] ||
      !same(r->raw_a, r->raw_b, 32))
    return fail(r, AX_REMOVAL_E_CONFLICT);
  *out = (struct ax_archive_v2_slot){.index = index, .token_low = low, .token_high = high};
  copy(out->raw, r->raw_a, 32);
  return 0;
}
static uint32_t name_match(const uint8_t* bytes, uint32_t count,
                           const struct ax_stock_file_reader* r) {
  if (count != r->name_units * 2u)
    return 0;
  uint32_t exact = 1;
  for (uint32_t i = 0; i < r->name_units; ++i) {
    uint32_t a = (uint32_t)bytes[i * 2u] | (uint32_t)bytes[i * 2u + 1u] << 8;
    uint32_t b = r->name[i];
    exact &= a == b;
    if (a >= 'a' && a <= 'z')
      a -= 'a' - 'A';
    if (b >= 'a' && b <= 'z')
      b -= 'a' - 'A';
    if (a != b)
      return 0;
  }
  return exact ? 2u : 1u;
}
static int32_t resolve(struct ax_stock_file_reader* r, const struct ax_archive_v2_slot* sfn,
                       uint32_t count, uint32_t safe) {
  const uint8_t* nearest[AX_ARCHIVE_V2_MAX_LFN_SLOTS];
  for (uint32_t i = 0; i < count; ++i)
    nearest[i] = r->lfn[count - 1u - i].raw;
  /* Parse directory/volume names too, to reject a same-name collision. Only
   * the selected ordinary file may be opened. Checksum covers the unchanged
   * SFN. */
  copy(r->raw_a, sfn->raw, 32);
  r->raw_a[11] &= (uint8_t)~0x18u;
  if (!safe || ax_archive_v2_classify(r->raw_a, nearest, count, &r->derived))
    return fail(r, AX_REMOVAL_E_CONFLICT);
  if (r->derived.chain_status == AX_ARCHIVE_V2_UNRESOLVED_LFN)
    return ax_stock_opaque_sfn_only(&r->derived, nearest, count) ? 0
                                                                 : fail(r, AX_REMOVAL_E_CONFLICT);
  if (!count)
    return 0;
  for (uint32_t i = 0; i < AX_SJ_NAME_UNITS; ++i)
    r->native_name[i] = 0;
  struct ax_stock_fs_io io = {0};
  int32_t status = io_begin(r, &io);
  if (status)
    return status;
  int32_t bytes = ax_sj_name(r->child->directory_handle, sfn->index, r->native_name);
  status = io_end(r, &io, bytes == (int32_t)(26u * count) ? 0 : AX_REMOVAL_E_CONFLICT);
  if (status)
    return status;
  for (uint32_t i = 0; i < AX_SJ_NAME_UNITS; ++i) {
    uint16_t expected = i < r->derived.long_bytes / 2u
                            ? (uint16_t)r->derived.long_name[i * 2u] |
                                  (uint16_t)r->derived.long_name[i * 2u + 1u] << 8
                            : 0;
    if (r->native_name[i] != expected)
      return fail(r, AX_REMOVAL_E_CONFLICT);
  }
  return 0;
}
static int32_t identity(struct ax_stock_file_reader* r) {
  for (uint32_t i = 0; i < r->slot_count; ++i) {
    struct ax_archive_v2_slot actual;
    int32_t status = raw_slot(r, r->slots[i].index, &actual);
    if (status)
      return status;
    if (actual.token_low != r->slots[i].token_low || actual.token_high != r->slots[i].token_high ||
        !same(actual.raw, r->slots[i].raw, 32))
      return fail(r, AX_REMOVAL_E_CONFLICT);
  }
  return 0;
}
static int32_t close_owned(struct ax_stock_file_reader* r, uint32_t directory_kind) {
  /* A poisoned child scope can contain an uncertain native descriptor.
   * Preserve every such owner; ordinary root-reader cleanup is unchanged. */
  if (r->scope_active) {
    if (r->poisoned)
      return r->first_status;
    int32_t checked = check(r);
    if (checked)
      return checked;
  }
  if (!bound(r))
    return fail(r, AX_REMOVAL_E_RECOVERY);
  int32_t expected = directory_kind ? r->directory_handle : r->file_handle;
  if (expected < 0 || (uint32_t)expected >= HANDLE_COUNT ||
      (directory_kind ? r->child->directory_handle : r->child->file_handle) != expected)
    return fail(r, AX_REMOVAL_E_RECOVERY);
  const struct ax_stock_fs_io owned = {r->child, r->parent, r->epoch, 0};
  int32_t status = directory_kind ? ax_stock_fs_borrow_close_directory(owned.child)
                                  : ax_stock_fs_borrow_close_file(owned.child);
  if (!scope_bound(r, &owned) || !bound(r))
    return retain_scope(r, &owned, status ? status : AX_REMOVAL_E_RECOVERY);
  if (status)
    return fail(r, status);
  if (directory_kind)
    r->directory_handle = -1;
  else
    r->file_handle = -1;
  if (r->scope_active) {
    r->scope_closed_mask |= 1u << (uint32_t)expected;
    if (!r->poisoned)
      return check(r);
  }
  return 0;
}
static int32_t close_file(struct ax_stock_file_reader* r) {
  return close_owned(r, 0);
}
static int32_t close_directory(struct ax_stock_file_reader* r) {
  return close_owned(r, 1);
}
static const struct ax_archive_v2_slot* handle_locator(const struct ax_stock_file_reader* r) {
  if (!r->slot_count || r->slot_count > AX_ARCHIVE_V2_MAX_SLOTS ||
      r->slots[0].index != r->sfn_slot || r->slots[0].role != AX_ARCHIVE_V2_SFN)
    return 0;
  if (!r->scope_active)
    return &r->slots[0];
  if (!r->scope_ready || r->scope.phase != 4 || r->scope.first_cluster < 2 || r->sfn_slot < 2)
    return 0;
  /* The qualified child lookup seeks to the SFN's absolute position. The
   * original read-only FILE_OPEN then seeks back one slot before binding its
   * parent locator. Obtain that slot's actual token, never subtract an offset:
   * a preceding sector/cluster need not be physically adjacent. The complete
   * identity() check independently rereads this slot as well as the SFN. */
  const struct ax_archive_v2_slot* previous = 0;
  for (uint32_t i = 1; i < r->slot_count; ++i) {
    if (r->slots[i].index == r->sfn_slot - 1u) {
      if (previous)
        return 0;
      previous = &r->slots[i];
    }
  }
  return previous;
}

static int32_t handle(struct ax_stock_file_reader* r, uint32_t initial, uint32_t eof) {
  struct ax_stock_fs_io io = {0};
  int32_t status = io_begin(r, &io);
  if (status)
    return status;
  status = ax_sj_handle(r->child->file_handle, r->handle);
  status = io_end(r, &io, status ? AX_REMOVAL_E_CONFLICT : 0);
  if (status)
    return status;
  const uint8_t* h = r->handle;
  const struct ax_archive_v2_slot* locator = handle_locator(r);
  if (!locator || h[0] != 1 || h[1] || h[2] != 1 || word(h + 4) != r->first_cluster ||
      word(h + 8) != r->position || word(h + 28) != locator->token_low ||
      word(h + 32) != locator->token_high || word(h + 40) != r->bytes ||
      word(h + 36) != (eof ? FILE_EOF : 0u) ||
      (initial && (word(h + 12) != r->first_cluster || word(h + 20))))
    return fail(r, AX_REMOVAL_E_CONFLICT);
  if (initial)
    copy(r->initial_handle, h, 44);
  else {
    /* Preserve unknown bytes, while allowing the qualified absolute/sector
     * cursors, current cluster/sector, the one-byte sector index at +24 and
     * status to advance. Qualified LDRB/STRB access leaves +25..27 unchanged.
     */
    for (uint32_t i = 0; i < 44; ++i)
      if (!((i >= 8 && i <= 24) || (i >= 36 && i < 40)) && h[i] != r->initial_handle[i])
        return fail(r, AX_REMOVAL_E_CONFLICT);
  }
  return 0;
}

int32_t ax_stock_file_reader_init(struct ax_stock_file_reader* r,
                                  struct ax_stock_fs_borrow* child) {
  if (!r || !child)
    return AX_REMOVAL_E_ARGUMENT;
  const uint8_t* raw = (const uint8_t*)r;
  for (uint32_t i = 0; i < sizeof *r; ++i)
    if (raw[i])
      return AX_REMOVAL_E_RECOVERY;
  r->child = child;
  r->parent = child->parent;
  r->epoch = child->epoch;
  r->directory_handle = r->file_handle = -1;
  r->initialized = r->busy = 1;
  int32_t status = check(r);
  if (!status && (child->directory_open_attempted || child->file_open_attempted ||
                  child->directory_live || child->file_live || child->scope_live))
    status = fail(r, AX_REMOVAL_E_RECOVERY);
  if (!status)
    r->phase = AX_STOCK_FILE_READY;
  r->busy = 0;
  return status;
}

static uint32_t overlaps(const void*, uint32_t, const void*, uint32_t);

int32_t ax_stock_file_reader_init_scoped(struct ax_stock_file_reader* r,
                                         struct ax_stock_fs_borrow* child, const char* path,
                                         uint32_t first, uint32_t parent) {
  if (!r || !child || !path || first < 2)
    return AX_REMOVAL_E_ARGUMENT;
  uint32_t path_bytes = 0;
  while (path_bytes < AX_ARCHIVE_DIRECTORY_PATH_BYTES && path[path_bytes])
    ++path_bytes;
  if (path_bytes < 4 || path_bytes == AX_ARCHIVE_DIRECTORY_PATH_BYTES ||
      overlaps(path, path_bytes + 1u, r, sizeof *r) ||
      overlaps(path, path_bytes + 1u, child, sizeof *child) ||
      (child->parent && overlaps(path, path_bytes + 1u, child->parent, sizeof *child->parent)))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = ax_stock_file_reader_init(r, child);
  if (status)
    return status;
  r->busy = 1;
  struct ax_stock_fs_io io = {0};
  status = io_begin(r, &io);
  if (status)
    goto done;
  /* Publish responsibility before CWD can change even if its return is lost. */
  r->scope_active = child->scope_live = 1;
  status = ax_archive_directory_capture_locked(path, first, parent, &r->scope);
  if (!status) {
    struct ax_archive_directory_state actual;
    status = ax_archive_directory_state_locked(&actual);
    if (!status &&
        (r->scope.phase != 4 || r->scope.first_cluster != first ||
         r->scope.parent_cluster != parent || actual.fs.thread != r->scope.thread ||
         actual.fs.fs_owner != r->scope.fs_owner || word(actual.handles[0] + 4) != first))
      status = AX_REMOVAL_E_CONFLICT;
    if (!status) {
      copy(r->scope_pool, actual.handles, sizeof r->scope_pool);
      r->scope_ready = 1;
    }
  }
  status = io_end(r, &io, status);
done:
  r->busy = 0;
  return status;
}

static int32_t restore_scope(struct ax_stock_file_reader* r) {
  if (!r->scope_active)
    return r->child->scope_live ? fail(r, AX_REMOVAL_E_RECOVERY) : 0;
  if (!r->scope_ready || r->scope_restore_attempted || r->poisoned || r->child->directory_live ||
      r->child->file_live)
    return fail(r, AX_REMOVAL_E_RECOVERY);
  struct ax_stock_fs_io io = {0};
  int32_t status = io_begin(r, &io);
  if (status)
    return status;
  r->scope_restore_attempted = 1;
  struct ax_archive_directory_snapshot root;
  status = ax_archive_directory_capture_locked("A:/", 0, 0, &root);
  if (!status) {
    struct ax_archive_directory_state actual;
    status = ax_archive_directory_state_locked(&actual);
    if (!status && (root.phase != 4 || root.first_cluster || root.parent_cluster ||
                    actual.fs.thread != r->scope.thread ||
                    actual.fs.fs_owner != r->scope.fs_owner || word(actual.handles[0] + 4)))
      status = AX_REMOVAL_E_CONFLICT;
    for (uint32_t i = 2; !status && i < HANDLE_COUNT; ++i) {
      if (r->scope_closed_mask & (1u << i)) {
        if (actual.handles[i][0])
          status = AX_REMOVAL_E_CONFLICT;
      } else if (!same(actual.handles[i], r->scope_pool[i], 44)) {
        status = AX_REMOVAL_E_CONFLICT;
      }
    }
  }
  if (!status) {
    r->scope_ready = r->scope_active = 0;
    r->child->scope_live = 0;
  }
  return io_end(r, &io, status);
}

static int32_t open_directory(struct ax_stock_file_reader* r) {
  int32_t status;
  struct ax_stock_fs_io io = {0};
  status = io_begin(r, &io);
  if (status)
    return status;
  io.child->directory_open_attempted = 1;
  int32_t descriptor = ax_sj_first(r->first);
  if (descriptor < 0 || (uint32_t)descriptor >= HANDLE_COUNT ||
      (r->scope_active && (descriptor < 2 || r->scope_pool[descriptor][0]))) {
    io.child->unknown_open_owner = 1;
    status = AX_REMOVAL_E_IO;
  } else {
    r->directory_handle = io.child->directory_handle = descriptor;
    io.child->directory_live = 1;
  }
  status = io_end(r, &io, status);
  if (status)
    return status;
  return 0;
}

int32_t ax_stock_file_scan_exact(struct ax_stock_file_reader* r, const uint16_t* name,
                                 uint32_t units) {
  if (!name || !units || units > 255u)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(r, AX_STOCK_FILE_READY);
  if (status)
    return status;
  if (r->child->directory_open_attempted || r->child->file_open_attempted ||
      r->child->directory_live || r->child->file_live) {
    r->busy = 0;
    return fail(r, AX_REMOVAL_E_RECOVERY);
  }
  copy(r->name, name, units * 2u);
  r->name[units] = 0;
  r->name_units = units;
  if (!ax_archive_v2_component(r->name, units * 2u)) {
    status = fail(r, AX_REMOVAL_E_ARGUMENT);
    goto done;
  }
  status = open_directory(r);
  if (status)
    goto done;
  uint32_t count = 0, safe = 1, ended = 0;
  for (uint32_t index = 0; index < AX_ARCHIVE_V2_MAX_FILES; ++index) {
    struct ax_archive_v2_slot current;
    status = raw_slot(r, index, &current);
    if (status)
      goto done;
    if (r->scope_active && index < 2) {
      const struct ax_archive_v2_slot* dot = &r->scope.dots[index];
      if (current.index != dot->index || current.token_low != dot->token_low ||
          current.token_high != dot->token_high || !same(current.raw, dot->raw, 32)) {
        status = fail(r, AX_REMOVAL_E_CONFLICT);
        goto done;
      }
      r->outer = current;
      continue;
    }
    if (!current.raw[0]) {
      if (count) {
        status = fail(r, AX_REMOVAL_E_CONFLICT);
        goto done;
      }
      ended = 1;
      break;
    }
    if (current.raw[0] == 0xe5u) {
      count = 0;
      safe = current.raw[11] != 15u;
      r->outer = current;
      continue;
    }
    if (current.raw[11] == 15u) {
      if (count == AX_ARCHIVE_V2_MAX_LFN_SLOTS) {
        status = fail(r, AX_REMOVAL_E_RANGE);
        goto done;
      }
      r->lfn[count++] = current;
      continue;
    }
    status = resolve(r, &current, count, safe);
    if (status)
      goto done;
    if (current.raw[11] & 0x18u)
      ++r->observed_nonfiles;
    else
      ++r->observed_files;
    uint32_t long_name = count && r->derived.chain_status == AX_ARCHIVE_V2_VALID_LFN;
    const uint8_t* formal = long_name ? r->derived.long_name : r->derived.alias_name;
    uint32_t length = long_name ? r->derived.long_bytes : r->derived.alias_bytes;
    uint32_t matched = name_match(formal, length, r);
    if (matched || name_match(r->derived.alias_name, r->derived.alias_bytes, r)) {
      if (matched != 2 || r->slot_count || (current.raw[11] & 0xd8u)) {
        status = fail(r, AX_REMOVAL_E_CONFLICT);
        goto done;
      }
      r->slots[0] = current;
      r->slots[0].role = AX_ARCHIVE_V2_SFN;
      r->slot_count = 1;
      for (uint32_t i = 0; i < count; ++i) {
        r->slots[r->slot_count] = r->lfn[count - i - 1u];
        r->slots[r->slot_count++].role = AX_ARCHIVE_V2_LFN;
      }
      r->boundary_kind =
          index == count ? AX_ARCHIVE_V2_DIRECTORY_START : AX_ARCHIVE_V2_OUTER_BOUNDARY;
      if (index != count) {
        r->slots[r->slot_count] = r->outer;
        r->slots[r->slot_count++].role = AX_ARCHIVE_V2_OUTER;
      }
      r->sfn_slot = index;
      r->bytes = word(current.raw + 28);
      r->first_cluster = (uint32_t)current.raw[26] | (uint32_t)current.raw[27] << 8 |
                         (uint32_t)current.raw[20] << 16 | (uint32_t)current.raw[21] << 24;
      if (r->bytes > AX_ARCHIVE_V2_MAX_FILE_BYTES || (r->bytes && r->first_cluster < 2u)) {
        status = fail(r, AX_REMOVAL_E_RANGE);
        goto done;
      }
    }
    r->outer = current;
    count = 0;
    safe = 1;
  }
  if (!ended) {
    status = fail(r, AX_REMOVAL_E_RANGE);
    goto done;
  }
  if (r->slot_count) {
    status = identity(r);
    if (!status)
      r->phase = AX_STOCK_FILE_PRESENT;
  } else {
    status = close_directory(r);
    if (!status)
      status = restore_scope(r);
    if (!status && !r->poisoned)
      r->phase = AX_STOCK_FILE_ABSENT;
  }
  if (!status)
    status = check(r);
done:
  r->busy = 0;
  return status;
}

int32_t ax_stock_file_open_bound(struct ax_stock_file_reader* r) {
  int32_t status = enter(r, AX_STOCK_FILE_PRESENT);
  if (status)
    return status;
  status = identity(r);
  if (status)
    goto done;
  struct ax_stock_fs_io io = {0};
  status = io_begin(r, &io);
  if (status)
    goto done;
  io.child->file_open_attempted = 1;
  int32_t descriptor = ax_sj_open(r->name, "r");
  if (descriptor < 0 || (uint32_t)descriptor >= HANDLE_COUNT ||
      descriptor == io.child->directory_handle ||
      (r->scope_active && (descriptor < 2 || r->scope_pool[descriptor][0]))) {
    io.child->unknown_open_owner = 1;
    status = AX_REMOVAL_E_IO;
  } else {
    r->file_handle = io.child->file_handle = descriptor;
    io.child->file_live = 1;
  }
  status = io_end(r, &io, status);
  if (!status)
    status = handle(r, 1, 0);
  if (!status)
    status = identity(r);
  if (!status)
    status = handle(r, 0, 0);
  if (!status)
    r->phase = AX_STOCK_FILE_OPEN;
done:
  r->busy = 0;
  return status;
}

static uint32_t overlaps(const void* a, uint32_t bytes, const void* b, uint32_t count) {
  uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
  return x <= y ? y - x < bytes : x - y < count;
}

int32_t ax_stock_file_read_digest(struct ax_stock_file_reader* r,
                                  struct ax_stock_file_digest* out) {
  if (!r || !out || overlaps(out, sizeof *out, r, sizeof *r) ||
      (r->child && overlaps(out, sizeof *out, r->child, sizeof *r->child)) ||
      (r->parent && overlaps(out, sizeof *out, r->parent, sizeof *r->parent)))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(r, AX_STOCK_FILE_OPEN);
  if (status)
    return status;
  if (r->position) {
    status = fail(r, AX_REMOVAL_E_RECOVERY);
    goto done;
  }
  ax_sha256_begin(&r->hash);
  for (;;) {
    status = identity(r);
    if (!status)
      status = handle(r, 0, 0);
    if (status)
      goto done;
    uint32_t left = r->bytes - r->position;
    uint32_t count = left > AX_STOCK_FILE_CHUNK ? AX_STOCK_FILE_CHUNK : left;
    uint32_t request = count ? count : 1u;
    for (uint32_t i = 0; i < request; ++i)
      r->scratch[i] = 0xa5;
    struct ax_stock_fs_io io = {0};
    status = io_begin(r, &io);
    if (status)
      goto done;
    int32_t got = ax_sj_read(r->child->file_handle, r->scratch, request);
    status = io_end(r, &io, got == (int32_t)count ? 0 : AX_REMOVAL_E_IO);
    if (status)
      goto done;
    r->position += count;
    status = handle(r, 0, !count);
    if (!status)
      status = identity(r);
    if (status)
      goto done;
    if (!count) {
      if (r->scratch[0] != 0xa5)
        status = fail(r, AX_REMOVAL_E_CONFLICT);
      break;
    }
    ax_sha256_update(&r->hash, r->scratch, count);
  }
  if (status)
    goto done;
  r->candidate.bytes = r->bytes;
  ax_sha256_end(&r->hash, r->candidate.sha256);
  status = close_file(r);
  if (!status && !r->poisoned)
    status = close_directory(r);
  if (!status)
    status = restore_scope(r);
  if (!status)
    status = check(r);
  if (!status) {
    r->phase = AX_STOCK_FILE_SEALED;
    *out = r->candidate;
  }
done:
  r->busy = 0;
  return status;
}

int32_t ax_stock_file_reader_end(struct ax_stock_file_reader* r) {
  if (!r || r->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (r->busy)
    return fail(r, AX_REMOVAL_E_BUSY);
  if (r->phase == AX_STOCK_FILE_ENDED || !bound(r))
    return fail(r, AX_REMOVAL_E_RECOVERY);
  r->busy = 1;
  int32_t status = 0;
  if (r->child->file_live)
    status = close_file(r);
  if (!status && r->child->directory_live)
    status = close_directory(r);
  if (!status && r->poisoned)
    status = r->first_status;
  if (!status)
    status = restore_scope(r);
  if (!status)
    status = check(r);
  if (!status)
    r->phase = AX_STOCK_FILE_ENDED;
  r->busy = 0;
  return status;
}

/* Internal streaming census. It shares the exact native descriptor and scope
 * ownership checks used for ordinary files; it provides no mutation authority. */
int32_t ax_stock_directory_reader_begin(struct ax_stock_file_reader* r) {
  int32_t status = enter(r, AX_STOCK_FILE_READY);
  if (status)
    return status;
  if (r->child->directory_open_attempted || r->child->file_open_attempted)
    status = fail(r, AX_REMOVAL_E_RECOVERY);
  if (!status)
    status = open_directory(r);
  if (!status) {
    r->position = r->bytes = 0;
    r->phase = 7;
  }
  r->busy = 0;
  return status;
}
int32_t ax_stock_directory_reader_next(struct ax_stock_file_reader* r,
                                       struct ax_archive_v2_slot* output) {
  if (!r || !output || overlaps(output, sizeof *output, r, sizeof *r) ||
      (r->child && overlaps(output, sizeof *output, r->child, sizeof *r->child)) ||
      (r->parent && overlaps(output, sizeof *output, r->parent, sizeof *r->parent)))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(r, 7);
  if (status)
    return status;
  if (r->bytes || r->position >= AX_ARCHIVE_V2_MAX_FILES)
    status = fail(r, AX_REMOVAL_E_RANGE);
  struct ax_archive_v2_slot slot;
  if (!status)
    status = raw_slot(r, r->position, &slot);
  if (!status && r->scope_active && r->position < 2) {
    const struct ax_archive_v2_slot* expected = &r->scope.dots[r->position];
    if (slot.index != expected->index || slot.token_low != expected->token_low ||
        slot.token_high != expected->token_high || !same(slot.raw, expected->raw, 32))
      status = fail(r, AX_REMOVAL_E_CONFLICT);
  }
  if (!status) {
    ++r->position;
    r->bytes = !slot.raw[0];
    *output = slot;
  }
  r->busy = 0;
  return status;
}
