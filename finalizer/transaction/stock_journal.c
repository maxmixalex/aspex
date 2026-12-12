#include "stock_name_opaque.h"
#include "ax_stock_journal.h"
#include "ax_archive_v2.h"
#include "ax_stock_fs_borrow.h"
#include "stock_journal_native.h"
#include <stddef.h>

struct selected_slot {
  uint32_t present, index, token[2];
  uint8_t raw[32];
};
static const uint16_t names[2][10] = {{'A', 'X', 'U', 'R', '0', '.', 'D', 'A', 'T', 0},
                                      {'A', 'X', 'U', 'R', '1', '.', 'D', 'A', 'T', 0}};
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static int same(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int32_t fail(struct ax_stock_journal* s, int32_t status) {
  if (!s->poisoned)
    s->first_status = status;
  s->poisoned = 1;
  return status;
}
int32_t ax_stock_journal_check_lease(struct ax_stock_journal* s,
                                     const struct ax_stock_fs_borrow* expected) {
  if (!s || s->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (!expected && s->borrower)
    return AX_REMOVAL_E_BUSY;
  if (s->borrower != expected ||
      (expected && (expected->parent != s || expected->initialized != 1 || expected->active != 1 ||
                    !expected->epoch || expected->epoch != s->borrow_epoch || s->busy != 1 ||
                    s->journal.busy != 1 || s->owner.busy != 1)))
    return fail(s, AX_REMOVAL_E_RECOVERY);
  struct ax_stock_journal_state state;
  if (!s->lease_owned || ax_sj_state(&state) || state.thread != s->thread || state.manager ||
      state.fs_pointer != 0x1f84cu || state.fs_count != 1 || state.fs_owner != s->thread ||
      (state.nand_count && state.nand_owner == s->thread))
    return fail(s, AX_REMOVAL_E_RECOVERY);
  return 0;
}
static int32_t lease(struct ax_stock_journal* s) {
  return ax_stock_journal_check_lease(s, NULL);
}
static int32_t enter(struct ax_stock_journal* s, uint32_t closing) {
  if (!s || !s->initialized)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->busy || s->borrower)
    return AX_REMOVAL_E_BUSY;
  if (s->poisoned && !closing)
    return AX_REMOVAL_E_RECOVERY;
  if (lease(s))
    return AX_REMOVAL_E_RECOVERY;
  s->busy = 1;
  return 0;
}
static int raw_name(const uint8_t* raw, uint32_t slot) {
  static const char target[] = "AXUR0   DAT";
  uint32_t matched = 1, exact = 1;
  for (uint32_t i = 0; i < 11; ++i) {
    uint8_t a = raw[i], b = i == 4 ? (uint8_t)('0' + slot) : (uint8_t)target[i];
    exact &= a == b;
    if (a >= 'a' && a <= 'z')
      a -= 'a' - 'A';
    matched &= a == b;
  }
  return matched ? (exact ? 2 : 1) : 0;
}
static int reported_name(const uint16_t* name, uint32_t slot) {
  uint32_t matched = 1, exact = 1;
  for (uint32_t i = 0; i < 10; ++i) {
    uint16_t a = name[i], b = names[slot][i];
    exact &= a == b;
    if (a >= 'a' && a <= 'z')
      a -= 'a' - 'A';
    matched &= a == b;
  }
  return matched ? (exact ? 2 : 1) : 0;
}
/* LongName returns 26 bytes per preceding LFN slot and appends a UTF-16
 * NUL, even for a 20-slot chain (522 bytes). It returns an empty name for an
 * SFN-only entry. Validate the complete raw chain before entering that
 * unbounded original API; it does not validate later ordinals/checksums. */
static int resolved_name(int32_t handle, uint32_t index, const uint8_t raw[32],
                         uint8_t lfn[AX_ARCHIVE_V2_MAX_LFN_SLOTS][32], uint32_t count,
                         uint32_t boundary_safe, uint16_t name[AX_SJ_NAME_UNITS]) {
  const uint8_t* nearest[AX_ARCHIVE_V2_MAX_LFN_SLOTS];
  for (uint32_t i = 0; i < count; ++i)
    nearest[i] = lfn[count - 1u - i];
  struct ax_archive_v2_names derived;
  /* A root scan also encounters retained directories. Parse their real
   * attributes and identity; the AXUR match below still requires a plain file. */
  int32_t status = (raw[11] & 0x10u) ? ax_archive_directory_classify(raw, nearest, count, &derived)
                                     : ax_archive_v2_classify(raw, nearest, count, &derived);
  if (status)
    return 0;
  uint32_t opaque = derived.chain_status == AX_ARCHIVE_V2_UNRESOLVED_LFN;
  /* An unrelated opaque LFN can only be traversed under its exact safe SFN.
   * No opaque chain is ever admitted as a mutable AXUR control identity. */
  if (opaque && (!boundary_safe || !ax_stock_opaque_sfn_only(&derived, nearest, count) ||
                 raw_name(raw, 0) || raw_name(raw, 1)))
    return 0;
  if (!count || opaque) {
    for (uint32_t i = 0; i < derived.alias_bytes / 2u; ++i)
      name[i] = (uint16_t)derived.alias_name[i * 2u] | (uint16_t)derived.alias_name[i * 2u + 1u]
                                                           << 8;
    return 1;
  }
  /* A deleted LFN still has attribute 0x0f. The original backwards walk
   * would consume it beyond the validated chain, so it is not a safe bound. */
  if (!boundary_safe || derived.chain_status != AX_ARCHIVE_V2_VALID_LFN ||
      ax_sj_name(handle, index, name) != (int32_t)(26u * count))
    return 0;
  for (uint32_t i = 0; i < AX_SJ_NAME_UNITS; ++i) {
    uint16_t expected =
        i < derived.long_bytes / 2u
            ? (uint16_t)derived.long_name[i * 2u] | (uint16_t)derived.long_name[i * 2u + 1u] << 8
            : 0;
    if (name[i] != expected)
      return 0;
  }
  return 1;
}
/* Must see the actual raw zero entry, not merely a find-next EOF error. Every
 * successful directory acquisition is closed once; negative acquisition or
 * failed close retains an owner. Every alias/collision is a hard conflict. */
static int32_t scan(struct ax_stock_journal* s, uint32_t slot, struct selected_slot* out) {
  uint8_t first[40] = {0};
  struct selected_slot selected = {0};
  int32_t handle = ax_sj_first(first);
  if (handle < 0) {
    s->unknown_open_owner = 1;
    return fail(s, AX_REMOVAL_E_IO);
  }
  s->directory_live = 1;
  s->directory_close_attempted = 0;
  s->directory_handle = handle;
  int32_t status = AX_REMOVAL_E_RANGE;
  uint32_t lfn = 0, boundary_safe = 1;
  uint8_t preceding[AX_ARCHIVE_V2_MAX_LFN_SLOTS][32];
  for (uint32_t i = 0; i < 65536u; ++i) {
    uint8_t raw[32] = {0};
    uint64_t token = ax_sj_raw_slot(handle, i, raw);
    uint32_t low = (uint32_t)token, high = (uint32_t)(token >> 32);
    if ((!low && !high) || (high & 0x80000000u)) {
      status = AX_REMOVAL_E_IO;
      break;
    }
    if (!raw[0]) {
      status = lfn ? AX_REMOVAL_E_CONFLICT : 0;
      break;
    }
    if (raw[0] == 0xe5u) {
      lfn = 0;
      boundary_safe = raw[11] != 0x0fu;
      continue;
    }
    if (raw[11] == 0x0fu) {
      if (lfn == AX_ARCHIVE_V2_MAX_LFN_SLOTS) {
        status = AX_REMOVAL_E_CONFLICT;
        break;
      }
      for (uint32_t j = 0; j < 32; ++j)
        preceding[lfn][j] = raw[j];
      ++lfn;
      continue;
    }
    /* A verified raw SFN is its own name. For a validated LFN, compare
     * every original output unit, including its rounded padding/terminator.
     * A different SFN with a control-name LFN remains a hard conflict. */
    uint16_t name[AX_SJ_NAME_UNITS] = {0};
    if (!resolved_name(handle, i, raw, preceding, lfn, boundary_safe, name)) {
      status = AX_REMOVAL_E_CONFLICT;
      break;
    }
    int short_match = raw_name(raw, slot), long_match = reported_name(name, slot);
    if (short_match || long_match) {
      if (short_match != 2 || long_match != 2 || selected.present || (lfn && lfn != 1) ||
          raw[11] != 0x20u || (raw[12] & 0x18u)) {
        status = AX_REMOVAL_E_CONFLICT;
        break;
      }
      selected.present = 1;
      selected.index = i;
      selected.token[0] = low;
      selected.token[1] = high;
      for (uint32_t j = 0; j < 32; ++j)
        selected.raw[j] = raw[j];
    }
    lfn = 0;
    boundary_safe = 1;
  }
  s->directory_close_attempted = 1;
  int32_t closed = ax_sj_close(handle);
  if (!closed)
    s->directory_live = 0;
  if (status || closed)
    return fail(s, status ? status : AX_REMOVAL_E_IO);
  if (lease(s))
    return AX_REMOVAL_E_RECOVERY;
  *out = selected;
  return 0;
}
static int32_t bind_handle(int32_t handle, const struct selected_slot* selected, uint32_t mode) {
  uint8_t record[44];
  uint32_t cluster = (uint32_t)selected->raw[26] | (uint32_t)selected->raw[27] << 8 |
                     (uint32_t)selected->raw[20] << 16 | (uint32_t)selected->raw[21] << 24;
  if (ax_sj_handle(handle, record) || record[0] != 1 || (record[1] & 0x80u) || record[2] != mode ||
      word(record + 4) != cluster || word(record + 12) != cluster || word(record + 8) ||
      word(record + 20) || word(record + 28) != selected->token[0] ||
      (((uint32_t)record[1] << 12) | word(record + 32)) != selected->token[1] ||
      word(record + 32) >= 4096u || word(record + 40) != word(selected->raw + 28))
    return AX_REMOVAL_E_CONFLICT;
  return 0;
}
static int32_t open_slot(void* context, uint32_t slot, uint32_t writing) {
  struct ax_stock_journal* s = context;
  if (slot > 1 || writing > 1)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(s, 0);
  if (status)
    return status;
  if (s->file_live || s->directory_live) {
    s->busy = 0;
    return AX_REMOVAL_E_BUSY;
  }
  struct selected_slot selected;
  status = scan(s, slot, &selected);
  if (status)
    goto done;
  if (!selected.present && !writing) {
    status = AX_REMOVAL_E_ABSENT;
    goto done;
  }
  if (writing && selected.present && word(selected.raw + 28) != 512u) {
    status = fail(s, AX_REMOVAL_E_CONFLICT);
    goto done;
  }
  s->slot = slot;
  s->writing = writing;
  s->created = !selected.present;
  s->written = s->file_close_attempted = 0;
  status = ax_sj_open(names[slot], writing ? (selected.present ? "r+" : "w") : "r");
  if (status < 0) {
    s->unknown_open_owner = 1;
    status = fail(s, AX_REMOVAL_E_IO);
    goto done;
  }
  s->file_handle = status;
  s->file_live = 1;
  if (!selected.present) {
    /* Bind even a newly returned descriptor to its real, now-created raw
     * directory identity before writing the first byte. The original w branch preserves mode 2
     * through 0x3B0B80; r/r+ are likewise bound to their actual mode bytes. */
    status = scan(s, slot, &selected);
    if (status)
      goto done;
    if (!selected.present || word(selected.raw + 28) != 0) {
      status = fail(s, AX_REMOVAL_E_CONFLICT);
      goto done;
    }
    status = bind_handle(s->file_handle, &selected, 2);
    if (status) {
      fail(s, status);
      goto done;
    }
  }
  if (!s->created) {
    status = bind_handle(s->file_handle, &selected, writing ? 3u : 1u);
    if (status) {
      fail(s, status); /* Actual descriptor remains retained, never guessed closed. */
      goto done;
    }
  }
  if (writing && !s->created) {
    uint8_t wire[512], tail;
    struct ax_removal_record prior;
    if (ax_sj_read(s->file_handle, wire, 512) != 512 || ax_sj_read(s->file_handle, &tail, 1) != 0 ||
        ax_removal_decode(wire, 512, &prior) || !same(prior.transaction, s->transaction, 16) ||
        ax_sj_seek_start(s->file_handle)) {
      status = fail(s, AX_REMOVAL_E_CONFLICT);
      goto done;
    }
  }
  status = lease(s) ? AX_REMOVAL_E_RECOVERY : s->file_handle;
done:
  s->busy = 0;
  return status;
}
static int32_t read_slot(void* context, int32_t handle, void* output, uint32_t bytes) {
  struct ax_stock_journal* s = context;
  if (!output || (bytes != 512 && bytes != 1))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(s, 0);
  if (status)
    return status;
  if (!s->file_live || s->file_close_attempted || s->writing || s->file_handle != handle)
    status = AX_REMOVAL_E_ARGUMENT;
  else {
    status = ax_sj_read(handle, output, bytes);
    if (status < 0 || (uint32_t)status > bytes)
      status = fail(s, AX_REMOVAL_E_IO);
    else if (lease(s))
      status = AX_REMOVAL_E_RECOVERY;
  }
  s->busy = 0;
  return status;
}
static int32_t write_slot(void* context, int32_t handle, const void* input, uint32_t bytes) {
  struct ax_stock_journal* s = context;
  if (!input || bytes != 512)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(s, 0);
  if (status)
    return status;
  struct ax_removal_record next;
  if (!s->file_live || s->file_close_attempted || !s->writing || s->file_handle != handle ||
      s->written || ax_removal_decode(input, bytes, &next) ||
      !same(next.transaction, s->transaction, 16) ||
      (s->created && (next.phase != AX_REMOVAL_PREPARING || next.generation != s->slot + 1u)))
    status = fail(s, AX_REMOVAL_E_CONFLICT);
  else {
    s->written = 1; /* A short/failed write is never retried in this owner. */
    status = ax_sj_write(handle, input, bytes);
    if (status != 512)
      status = fail(s, AX_REMOVAL_E_IO);
    else if (lease(s))
      status = AX_REMOVAL_E_RECOVERY;
  }
  s->busy = 0;
  return status;
}
static int32_t close_slot(void* context, int32_t handle) {
  struct ax_stock_journal* s = context;
  int32_t status = enter(s, 1);
  if (status)
    return status;
  if (!s->file_live || s->file_close_attempted || s->file_handle != handle)
    status = AX_REMOVAL_E_ARGUMENT;
  else {
    s->file_close_attempted = 1;
    status = ax_sj_close(handle);
    if (status)
      status = fail(s, AX_REMOVAL_E_IO);
    else {
      s->file_live = 0;
      status = lease(s);
    }
  }
  s->busy = 0;
  return status;
}
static int32_t sync_slots(void* context) {
  struct ax_stock_journal* s = context;
  int32_t status = enter(s, 0);
  if (status)
    return status;
  if (s->file_live || s->directory_live || s->unknown_open_owner)
    status = fail(s, AX_REMOVAL_E_BUSY);
  else {
    s->cache_status = ax_sj_cache_flush();
    if (!s->cache_status)
      s->media_status = ax_sj_media_flush();
    if (s->cache_status || s->media_status)
      status = fail(s, AX_REMOVAL_E_IO);
    else
      status = lease(s);
  }
  s->busy = 0;
  return status;
}
int32_t ax_stock_journal_acquire(struct ax_stock_journal* s, const uint8_t transaction[16]) {
  if (!s || !transaction)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->initialized || s->busy || s->poisoned || s->lease_owned || s->borrower || s->borrow_epoch)
    return AX_REMOVAL_E_RECOVERY;
  uint32_t nonzero = 0;
  for (uint32_t i = 0; i < 16; ++i)
    nonzero |= transaction[i];
  if (!nonzero)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_stock_journal_state state;
  if (ax_sj_state(&state) || !state.thread || state.manager || state.fs_pointer != 0x1f84cu ||
      (state.fs_count && state.fs_owner == state.thread) ||
      (state.nand_count && state.nand_owner == state.thread))
    return AX_REMOVAL_E_RECOVERY;
  s->initialized = s->busy = 1;
  s->thread = state.thread;
  s->file_handle = s->directory_handle = -1;
  s->cache_status = s->media_status = AX_REMOVAL_E_RECOVERY;
  for (uint32_t i = 0; i < 16; ++i)
    s->transaction[i] = transaction[i];
  s->lease_owned = 1; /* A failed take can leave ownership uncertain. */
  int32_t status = ax_sj_fs_take();
  if (status || lease(s) || ax_sj_cwd() || lease(s)) {
    s->busy = 0;
    return fail(s, AX_REMOVAL_E_RECOVERY);
  }
  const struct ax_removal_backend physical = {s,          open_slot,  read_slot,
                                              write_slot, close_slot, sync_slots};
  status = ax_removal_owner_init(&s->owner, &physical);
  if (!status)
    s->journal.backend = ax_removal_owner_backend(&s->owner);
  s->busy = 0;
  return status ? fail(s, status) : 0;
}
uint32_t ax_stock_journal_quiescent(const struct ax_stock_journal* s) {
  return s && s->initialized && !s->busy && !s->poisoned && !s->journal.busy && !s->borrower &&
         !s->directory_live && !s->file_live && !s->unknown_open_owner &&
         ax_removal_owner_quiescent(&s->owner);
}
int32_t ax_stock_journal_release(struct ax_stock_journal* s) {
  if (!ax_stock_journal_quiescent(s) || !s->lease_owned)
    return AX_REMOVAL_E_RECOVERY;
  int32_t status = sync_slots(s);
  if (status)
    return status;
  s->busy = 1;
  status = ax_sj_fs_give();
  struct ax_stock_journal_state state;
  if (status || ax_sj_state(&state) || state.thread != s->thread ||
      (state.fs_count && state.fs_owner == s->thread))
    status = fail(s, AX_REMOVAL_E_RECOVERY);
  else
    s->lease_owned = 0;
  s->busy = 0;
  return status;
}
