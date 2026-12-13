#include "stock_profile.h"
#ifndef ASPEX_STOCK_TREE_TRIAL
#error "The subtree observer is confined to its explicit read-only model build"
#endif
#include "ax_stock_chain.h"
#include "ax_stock_producer_fence.h"
#include "ax_archive_directory.h"
#include "ax_archive_directory_native.h"
#include "ax_archive_v2.h"
#include "ax_sha256.h"
#include "stock_journal_native.h"
#include <stddef.h>

/* Model-only read-only subtree continuation. It uses the already acquired
 * original lease and power-live fences. It neither writes a journal nor
 * invokes any removal callback. Unknown ownership is retained by the caller. */
struct ax_stock_tree_trial_state {
  uint32_t stage;
  int32_t status;
  uint32_t depth, index, bytes, count, first, parent, position, token[2];
  int32_t descriptor;
  uint32_t file_live, file_close_attempted, unknown_open_owner;
  uint8_t raw[32], handle[44];
  struct ax_archive_directory_snapshot scope;
  char path[AX_ARCHIVE_DIRECTORY_PATH_BYTES];
  uint8_t data[4096];
};
_Static_assert(sizeof(struct ax_archive_directory_snapshot) == 164, "directory record layout");
_Static_assert(offsetof(struct ax_stock_tree_trial_state, data) == 812, "tree payload offset");
_Static_assert(sizeof(struct ax_stock_tree_trial_state) == 4908, "tree record extent");
struct ax_stock_tree_trial_state ax_stock_tree_trial_state;
__attribute__((noinline)) void
ax_stock_tree_trial_record(const struct ax_stock_tree_trial_state* state) {
  __asm__ volatile("" : : "r"(state) : "memory");
}
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static uint32_t first_cluster(const uint8_t* p) {
  return (uint32_t)p[26] | (uint32_t)p[27] << 8 | (uint32_t)p[20] << 16 | (uint32_t)p[21] << 24;
}
static int same(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < bytes; i++)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static int32_t record(uint32_t stage, int32_t status) {
  ax_stock_tree_trial_state.stage = stage;
  ax_stock_tree_trial_state.status = status;
  ax_stock_tree_trial_record(&ax_stock_tree_trial_state);
  return status;
}
static int32_t guard(struct ax_stock_producer_fence* fence) {
  return ax_stock_producer_check(fence);
}
static int32_t enter(struct ax_stock_producer_fence* fence, uint32_t first, uint32_t parent) {
  struct ax_stock_tree_trial_state* s = &ax_stock_tree_trial_state;
  int32_t status = guard(fence);
  if (!status)
    status = ax_archive_directory_capture_locked(s->path, first, parent, &s->scope);
  if (!status)
    status = guard(fence);
  s->first = first;
  s->parent = parent;
  return record(1, status);
}
static int32_t raw_slot(struct ax_stock_producer_fence* fence, int32_t descriptor, uint32_t index) {
  struct ax_stock_tree_trial_state* s = &ax_stock_tree_trial_state;
  uint8_t second[32];
  for (uint32_t i = 0; i < 32; i++) {
    s->raw[i] = 0xa5;
    second[i] = 0x5a;
  }
  int32_t status = guard(fence);
  if (status)
    return status;
  uint64_t a = ax_sj_raw_slot(descriptor, index, s->raw),
           b = ax_sj_raw_slot(descriptor, index, second);
  s->index = index;
  s->token[0] = (uint32_t)a;
  s->token[1] = (uint32_t)(a >> 32);
  if (!a || (s->token[1] & 0x80000000u) || a != b || !same(s->raw, second, 32))
    return AX_REMOVAL_E_CONFLICT;
  return guard(fence);
}
static int pool_unchanged(const struct ax_archive_directory_state* before,
                          const struct ax_archive_directory_state* after, uint32_t descriptor) {
  /* A released NAND mutex retains its last owner's word. Preserve every
   * active ownership field, but do not compare that idle historical value. */
  if (before->fs.nand_count || after->fs.nand_count)
    return 0;
  struct ax_archive_fs_state prior = before->fs, current = after->fs;
  prior.nand_owner = current.nand_owner = 0;
  if (!same(&prior, &current, sizeof prior) || before->table != after->table ||
      before->count != after->count || word(before->handles[0] + 4) != word(after->handles[0] + 4))
    return 0;
  for (uint32_t i = 2; i < 8; i++)
    if (i != descriptor && !same(before->handles[i], after->handles[i], 44))
      return 0;
  return 1;
}
struct trial_directory;
static int32_t directory_raw(struct ax_stock_producer_fence*, const struct trial_directory*,
                             uint32_t);
static int32_t file_content(struct ax_stock_producer_fence* fence,
                            const struct trial_directory* directory) {
  struct ax_stock_tree_trial_state* s = &ax_stock_tree_trial_state;
  if (s->scope.phase != 4 || s->scope.first_cluster != s->first ||
      (s->first ? s->first < 2 || s->index < 2 : s->parent != 0))
    return record(4, AX_REMOVAL_E_CONFLICT);
  uint32_t index = s->index, identity_token[2] = {s->token[0], s->token[1]}, locator[2];
  uint8_t identity_raw[32];
  for (uint32_t i = 0; i < 32; ++i)
    identity_raw[i] = s->raw[i];
  /* Root FILE_OPEN binds the SFN itself. Child lookup seeks back one real
   * slot; observe that slot rather than subtracting a physical token. */
  int32_t status = 0;
  locator[0] = identity_token[0];
  locator[1] = identity_token[1];
  if (s->first) {
    status = directory_raw(fence, directory, index - 1u);
    if (status)
      return record(4, status);
    locator[0] = s->token[0];
    locator[1] = s->token[1];
  }
  status = directory_raw(fence, directory, index);
  if (status || !same(identity_raw, s->raw, 32) ||
      !same(identity_token, s->token, sizeof identity_token) || !locator[0] ||
      locator[1] >= 4096u || (locator[1] & 31u) ||
      (s->first && same(locator, identity_token, sizeof locator)))
    return record(4, status ? status : AX_REMOVAL_E_CONFLICT);
  uint8_t alias[30];
  uint32_t bytes = 0;
  status = ax_archive_v2_alias(s->raw, alias, &bytes);
  if (status)
    return status;
  uint16_t name[16] = {0};
  for (uint32_t i = 0; i < bytes / 2; i++)
    name[i] = (uint16_t)(alias[2 * i] | (uint32_t)alias[2 * i + 1] << 8);
  struct ax_archive_directory_state before, after;
  status = ax_archive_directory_state_locked(&before);
  if (status)
    return record(4, status);
  int32_t descriptor = ax_sj_open(name, "r");
  s->descriptor = descriptor;
  if (descriptor < 2 || descriptor >= 8 || before.handles[descriptor][0]) {
    s->unknown_open_owner = 1;
    return AX_REMOVAL_E_IO;
  }
  s->file_live = 1;
  s->file_close_attempted = 0;
  status = guard(fence);
  if (!status)
    status = ax_sj_handle(descriptor, s->handle);
  if (!status)
    status = ax_archive_directory_state_locked(&after);
  if (status || !pool_unchanged(&before, &after, (uint32_t)descriptor) ||
      !same(s->handle, after.handles[descriptor], 44))
    return record(4, status ? status : AX_REMOVAL_E_CONFLICT);
  const uint8_t* h = s->handle;
  uint32_t cluster = first_cluster(s->raw), size = word(s->raw + 28);
  if (status || h[0] != 1 || (h[1] & 0x80u) || h[2] != 1 || word(h + 4) != cluster ||
      word(h + 12) != cluster || word(h + 8) || word(h + 20) || word(h + 28) != locator[0] ||
      word(h + 32) >= 4096 || (((uint32_t)h[1] << 12) | word(h + 32)) != locator[1] ||
      word(h + 40) != size)
    return record(4, status ? status : AX_REMOVAL_E_CONFLICT);
  s->position = 0;
  s->bytes = size;
  record(4, 0);
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  while (s->position < size) {
    uint32_t n = size - s->position;
    if (n > sizeof s->data)
      n = sizeof s->data;
    int32_t got = ax_sj_read(descriptor, s->data, n);
    if (got != (int32_t)n)
      return record(5, AX_REMOVAL_E_IO);
    status = guard(fence);
    if (status)
      return record(5, status);
    s->bytes = n;
    record(5, 0);
    ax_sha256_update(&hash, s->data, n);
    s->position += n;
  }
  uint8_t tail;
  if (ax_sj_read(descriptor, &tail, 1) != 0)
    return record(6, AX_REMOVAL_E_IO);
  status = guard(fence);
  if (status)
    return record(6, status);
  s->file_close_attempted = 1;
  if (ax_sj_close(descriptor))
    return record(6, AX_REMOVAL_E_IO);
  status = ax_archive_directory_state_locked(&after);
  if (status || after.handles[descriptor][0] ||
      !pool_unchanged(&before, &after, (uint32_t)descriptor))
    return record(6, status ? status : AX_REMOVAL_E_CONFLICT);
  s->file_live = 0;
  status = guard(fence);
  if (status)
    return record(6, status);
  ax_sha256_end(&hash, s->data);
  s->bytes = 32;
  return record(6, 0);
}
static int32_t append_alias(uint32_t length, const uint8_t raw[32], uint32_t* written) {
  uint8_t alias[30];
  struct ax_archive_v2_names names;
  int32_t status = ax_archive_directory_classify(raw, 0, 0, &names);
  if (status)
    return status;
  if (length > 3) {
    if (length >= AX_ARCHIVE_DIRECTORY_PATH_BYTES - 1)
      return AX_REMOVAL_E_RANGE;
    ax_stock_tree_trial_state.path[length++] = '/';
  }
  for (uint32_t i = 0; i < names.alias_bytes; i++)
    alias[i] = names.alias_name[i];
  for (uint32_t i = 0; i < names.alias_bytes / 2; i++) {
    if (alias[2 * i + 1] || alias[2 * i] < 33 || alias[2 * i] >= 127 ||
        length >= AX_ARCHIVE_DIRECTORY_PATH_BYTES - 1)
      return AX_REMOVAL_E_CONFLICT;
    ax_stock_tree_trial_state.path[length++] = (char)alias[2 * i];
  }
  ax_stock_tree_trial_state.path[length] = 0;
  *written = length;
  return 0;
}
struct trial_directory {
  struct ax_archive_directory_state before;
  int32_t descriptor;
  uint32_t live, close_attempted, bound;
  uint8_t opened[44];
};
static int directory_pool(const struct trial_directory* d,
                          const struct ax_archive_directory_state* after, uint32_t live) {
  if (d->descriptor < 2 || d->descriptor >= 8 || d->before.table != after->table ||
      d->before.count != after->count ||
      word(d->before.handles[0] + 4) != word(after->handles[0] + 4))
    return 0;
  for (uint32_t i = 2; i < 8; ++i)
    if (i != (uint32_t)d->descriptor && !same(d->before.handles[i], after->handles[i], 44))
      return 0;
  const uint8_t* h = after->handles[d->descriptor];
  if (live && d->bound) {
    for (uint32_t i = 0; i < 44; ++i)
      if (!(i >= 8 && i <= 24) && !(i >= 36 && i < 40) && h[i] != d->opened[i])
        return 0;
  }
  return live ? h[0] == 1 && !(h[1] & 0x80u) && h[2] == 0x11u &&
                    word(h + 4) == word(d->before.handles[0] + 4)
              : !h[0];
}
static int32_t directory_guard(struct ax_stock_producer_fence* fence,
                               const struct trial_directory* d) {
  struct ax_archive_directory_state after;
  int32_t status = guard(fence);
  if (!status)
    status = ax_archive_directory_state_locked(&after);
  return status ? status : directory_pool(d, &after, 1) ? 0 : AX_REMOVAL_E_CONFLICT;
}
static int32_t directory_open(struct ax_stock_producer_fence* fence, struct trial_directory* d) {
  *d = (struct trial_directory){0};
  int32_t status = guard(fence);
  if (!status)
    status = ax_archive_directory_state_locked(&d->before);
  if (status)
    return status;
  uint8_t entry[40] = {0};
  d->descriptor = ax_archive_directory_native_first(entry);
  if (d->descriptor < 2 || d->descriptor >= 8 || d->before.handles[d->descriptor][0]) {
    ax_stock_tree_trial_state.unknown_open_owner = 1;
    return AX_REMOVAL_E_IO;
  }
  d->live = 1;
  status = directory_guard(fence, d);
  struct ax_archive_directory_state opened;
  if (!status)
    status = ax_archive_directory_state_locked(&opened);
  if (status || !directory_pool(d, &opened, 1))
    return status ? status : AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 0; i < 44; ++i)
    d->opened[i] = opened.handles[d->descriptor][i];
  d->bound = 1;
  return 0;
}
static int32_t directory_close(struct ax_stock_producer_fence* fence, struct trial_directory* d) {
  if (!d->live || d->close_attempted)
    return AX_REMOVAL_E_CONFLICT;
  int32_t status = directory_guard(fence, d);
  if (status)
    return status;
  d->close_attempted = 1;
  status = ax_archive_directory_native_close(d->descriptor);
  struct ax_archive_directory_state after;
  if (!status)
    status = ax_archive_directory_state_locked(&after);
  if (status || !directory_pool(d, &after, 0))
    return status ? status : AX_REMOVAL_E_CONFLICT;
  d->live = 0;
  return guard(fence);
}
static int32_t directory_raw(struct ax_stock_producer_fence* fence, const struct trial_directory* d,
                             uint32_t index) {
  int32_t status = directory_guard(fence, d);
  if (!status)
    status = raw_slot(fence, d->descriptor, index);
  if (!status)
    status = directory_guard(fence, d);
  return status;
}
static int32_t walk(struct ax_stock_chain* chain, struct ax_stock_producer_fence* fence,
                    struct ax_stock_chain_link* links, uint32_t capacity, uint32_t first,
                    uint32_t parent, uint32_t length, uint32_t depth) {
  struct ax_stock_tree_trial_state* s = &ax_stock_tree_trial_state;
  if (depth > 4 || first < 2)
    return AX_REMOVAL_E_RANGE;
  s->depth = depth;
  int32_t status = enter(fence, first, parent);
  if (status)
    return status;
  status = ax_stock_chain_collect(chain, first, 0, links, capacity);
  s->count = chain->count;
  if (record(3, status))
    return status;
  uint32_t cluster_bytes = chain->geometry.sector_bytes * chain->geometry.cluster_sectors;
  uint64_t slots = (uint64_t)chain->count * (cluster_bytes >> 5);
  if (cluster_bytes < 32 || (cluster_bytes & 31u) || !slots || slots > 65536u)
    return AX_REMOVAL_E_RANGE;
  struct trial_directory directory;
  status = directory_open(fence, &directory);
  if (status)
    return status;
  uint32_t limit = (uint32_t)slots;
  for (uint32_t index = 0; index < limit; index++) {
    s->depth = depth;
    s->first = first;
    s->parent = parent;
    status = directory_raw(fence, &directory, index);
    if (record(2, status))
      return status;
    if (!s->raw[0]) {
      status = directory_close(fence, &directory);
      return record(7, status);
    }
    if (index < 2 || s->raw[0] == 0xe5u || s->raw[11] == 15u)
      continue;
    if (s->raw[0] == '.' || (s->raw[11] & 0xc8u))
      return AX_REMOVAL_E_CONFLICT;
    uint32_t child = first_cluster(s->raw);
    if (s->raw[11] & 0x10u) {
      uint8_t retained[32];
      for (uint32_t i = 0; i < 32; ++i)
        retained[i] = s->raw[i];
      uint32_t tokens[2] = {s->token[0], s->token[1]}, child_length;
      status = append_alias(length, s->raw, &child_length);
      if (!status)
        status = directory_close(fence, &directory);
      if (!status)
        status = walk(chain, fence, links, capacity, child, first, child_length, depth + 1);
      if (status)
        return status;
      s->path[length] = 0;
      s->depth = depth;
      status = enter(fence, first, parent);
      if (!status)
        status = directory_open(fence, &directory);
      if (!status)
        status = directory_raw(fence, &directory, index);
      if (status || !same(retained, s->raw, 32) || !same(tokens, s->token, sizeof tokens))
        return status ? status : AX_REMOVAL_E_CONFLICT;
    } else {
      status = ax_stock_chain_collect(chain, child, word(s->raw + 28), links, capacity);
      s->count = chain->count;
      if (record(3, status))
        return status;
      status = file_content(fence, &directory);
      if (status)
        return status;
      /* file_content closed its separately owned descriptor. Capture its
       * inactive bytes only after the complete before/after pool proof. */
      struct ax_archive_directory_state after_file;
      status = ax_archive_directory_state_locked(&after_file);
      if (status || s->descriptor < 2 || s->descriptor >= 8 ||
          s->descriptor == directory.descriptor || after_file.handles[s->descriptor][0])
        return status ? status : AX_REMOVAL_E_CONFLICT;
      for (uint32_t i = 0; i < 44; ++i)
        directory.before.handles[s->descriptor][i] = after_file.handles[s->descriptor][i];
    }
  }
  return AX_REMOVAL_E_RANGE;
}
int32_t ax_stock_tree_trial(struct ax_stock_chain* chain, struct ax_stock_producer_fence* fence,
                            struct ax_stock_chain_link* links, uint32_t capacity,
                            const uint8_t root_raw[32]) {
  struct ax_stock_tree_trial_state* s = &ax_stock_tree_trial_state;
  *s = (struct ax_stock_tree_trial_state){0};
  s->path[0] = 'A';
  s->path[1] = ':';
  s->path[2] = '/';
  uint32_t length;
  int32_t status = append_alias(3, root_raw, &length);
  if (!status)
    status = walk(chain, fence, links, capacity, first_cluster(root_raw), 0, length, 1);
  if (status)
    return record(9, status);
  s->path[3] = 0;
  s->depth = 0;
  status = enter(fence, 0, 0);
  return record(8, status);
}

/* Borrow the root census stream without opening or closing it. The caller
 * retains that descriptor and the outer FS lease on every failure. */
int32_t ax_stock_tree_trial_root_file(struct ax_stock_producer_fence* fence, int32_t descriptor,
                                      uint32_t index, uint32_t low, uint32_t high,
                                      const uint8_t raw[32]) {
  struct ax_stock_tree_trial_state* s = &ax_stock_tree_trial_state;
  *s = (struct ax_stock_tree_trial_state){.index = index, .token = {low, high}};
  s->path[0] = 'A';
  s->path[1] = ':';
  s->path[2] = '/';
  if (descriptor < 2 || descriptor >= 8 || !raw[0] || raw[0] == 0xe5u || raw[11] == 15u ||
      (raw[11] & 0xd8u) || !(low | high) || (high & 0x80000000u))
    return record(9, AX_REMOVAL_E_CONFLICT);
  int32_t status = enter(fence, 0, 0);
  struct trial_directory directory = {.descriptor = descriptor, .live = 1};
  if (!status)
    status = ax_archive_directory_state_locked(&directory.before);
  if (status || !directory_pool(&directory, &directory.before, 1))
    return record(9, status ? status : AX_REMOVAL_E_CONFLICT);
  for (uint32_t i = 0; i < 44; ++i)
    directory.opened[i] = directory.before.handles[descriptor][i];
  directory.bound = 1;
  status = directory_raw(fence, &directory, index);
  if (status || !same(s->raw, raw, 32) || s->token[0] != low || s->token[1] != high)
    return record(9, status ? status : AX_REMOVAL_E_CONFLICT);
  status = file_content(fence, &directory);
  return status ? status : record(8, 0);
}
