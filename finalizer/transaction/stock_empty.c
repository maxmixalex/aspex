#include "ax_stock_empty.h"
#include "stock_fs_borrow_internal.h"
#include "aspex_boot.h"
#include "ax_sha256.h"

static int same(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static int overlap(const void* a, uint32_t an, const void* b, uint32_t bn) {
  uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
  return x > UINTPTR_MAX - an || y > UINTPTR_MAX - bn || (x < y + bn && y < x + an);
}
static uint32_t path_bytes(const char* path) {
  if (!path || path[0] != 'A' || path[1] != ':' || path[2] != '/')
    return 0;
  uint32_t base = 0, extension = 0, dot = 0;
  for (uint32_t i = 3; i < AX_ARCHIVE_DIRECTORY_PATH_BYTES; ++i) {
    uint8_t c = (uint8_t)path[i];
    if (!c || c == '/') {
      if (!base || (dot && !extension))
        return 0;
      if (!c)
        return i + 1u;
      base = extension = dot = 0;
    } else if (c == '.') {
      if (!base || dot)
        return 0;
      dot = 1;
    } else {
      if (c <= 32 || c >= 127 || c == '"' || c == '*' || c == ':' || c == '<' || c == '>' ||
          c == '?' || c == '\\' || c == '|' || c == '+' || c == ',' || c == ';' || c == '=' ||
          c == '[' || c == ']' || (dot ? ++extension > 3 : ++base > 8))
        return 0;
    }
  }
  return 0;
}
static int32_t fail(struct ax_stock_empty* s, int32_t status) {
  if (!s->poisoned || !s->first_status)
    s->first_status = status ? status : AX_REMOVAL_E_RECOVERY;
  s->poisoned = 1;
  if (s->child.active)
    ax_stock_fs_borrow_poison(&s->child, s->first_status);
  else if (s->parent && !s->parent->poisoned) {
    s->parent->first_status = s->first_status;
    s->parent->poisoned = 1;
  }
  return s->first_status;
}
static int32_t guard(struct ax_stock_empty* s) {
  if (!s->parent || !s->chain || s->chain->owner != s->parent || !s->producer || !s->worker ||
      s->producer->worker != s->worker || s->poisoned || ax_stock_producer_check(s->producer) ||
      ax_stock_continuity_check(s->worker) ||
      (s->child.active ? ax_stock_fs_borrow_check(&s->child)
                       : !ax_stock_journal_quiescent(s->parent)))
    return fail(s, AX_REMOVAL_E_RECOVERY);
  return 0;
}
static int32_t begin_empty(struct ax_stock_empty* s, const char* path, uint32_t first,
                           uint32_t parent) {
  struct ax_stock_fs_io io = {0};
  int32_t status = ax_stock_fs_io_begin(&s->child, &io);
  if (!status) {
    status = ax_archive_empty_begin_locked(&s->empty, path, first, parent, s->chain->visited);
    status = ax_stock_fs_io_end(&io, status);
  }
  return status ? fail(s, status) : guard(s);
}
static void hash_word(struct ax_sha256* hash, uint32_t n) {
  uint8_t p[4];
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(n >> (8u * i));
  ax_sha256_update(hash, p, 4);
}
static void chain_digest(const struct ax_stock_chain_link* links, uint32_t count, uint8_t out[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, "AXDCHAIN1", 9);
  hash_word(&hash, AX_BOOT_REVISION);
  hash_word(&hash, links[0].cluster);
  for (uint32_t i = 0; i < count; ++i) {
    hash_word(&hash, links[i].cluster);
    hash_word(&hash, links[i].next);
  }
  ax_sha256_end(&hash, out);
}

int32_t ax_stock_empty_verify(struct ax_stock_empty* s, struct ax_stock_journal* parent,
                              struct ax_stock_chain* chain,
                              struct ax_stock_producer_fence* producer,
                              struct ax_stock_worker_continuity* worker, const char* path,
                              const struct ax_stock_chain_link* links, uint32_t count,
                              uint32_t parent_cluster, struct ax_archive_empty_proof* output) {
  uint32_t path_size = path_bytes(path);
  if ((AX_BOOT_REVISION != 17818u && AX_BOOT_REVISION != 19148u) || !s || !parent || !chain ||
      !producer || !worker || !links || !output || !path_size || !count ||
      count > AX_STOCK_CHAIN_LIMIT - 2u ||
      (parent_cluster && (parent_cluster < 2u || parent_cluster >= AX_STOCK_CHAIN_LIMIT)) ||
      links[0].cluster == parent_cluster)
    return AX_REMOVAL_E_ARGUMENT;
  const void* inputs[] = {parent, chain, producer, worker, path, links};
  const uint32_t sizes[] = {sizeof *parent, sizeof *chain, sizeof *producer,
                            sizeof *worker, path_size,     count * sizeof *links};
  if (overlap(s, sizeof *s, output, sizeof *output))
    return AX_REMOVAL_E_ARGUMENT;
  for (uint32_t i = 0; i < 6; ++i)
    if (overlap(s, sizeof *s, inputs[i], sizes[i]) ||
        overlap(output, sizeof *output, inputs[i], sizes[i]))
      return AX_REMOVAL_E_ARGUMENT;
  for (uint32_t i = 0; i < 4; ++i)
    for (uint32_t j = 0; j < 6; ++j)
      if (i != j && overlap(inputs[i], sizes[i], inputs[j], sizes[j]))
        return AX_REMOVAL_E_ARGUMENT;
  if (s->initialized || s->busy || s->poisoned || chain->owner != parent ||
      producer->worker != worker || !chain->initialized || s->parent || s->chain || s->producer ||
      s->worker || s->empty.initialized || s->empty.scope_live || s->empty.poisoned)
    return AX_REMOVAL_E_RECOVERY;
  s->initialized = s->busy = 1;
  s->parent = parent;
  s->chain = chain;
  s->producer = producer;
  s->worker = worker;
  int32_t status = guard(s);
  if (!status)
    status = ax_stock_chain_check(chain, links, count, 0);
  if (!status)
    status = ax_stock_fs_borrow_begin(&s->child, parent);
  if (status)
    return fail(s, status);
  s->child.scope_live = 1;
  status = begin_empty(s, path, links[0].cluster, parent_cluster);
  while (!status && !s->empty.closed) {
    status = guard(s);
    struct ax_stock_fs_io io = {0};
    if (!status)
      status = ax_stock_fs_io_begin(&s->child, &io);
    if (!status) {
      struct ax_archive_v2_slot slot = {0};
      uint32_t present = 0;
      status = ax_archive_empty_step_locked(&s->empty, &slot, &present);
      if (!status && s->empty.nonempty)
        status = AX_REMOVAL_E_CONFLICT;
      status = ax_stock_fs_io_end(&io, status);
    }
    if (!status)
      status = guard(s);
  }
  struct ax_archive_empty_proof result = {0};
  struct ax_stock_fs_io io = {0};
  if (!status)
    status = ax_stock_fs_io_begin(&s->child, &io);
  if (!status) {
    status = ax_archive_empty_finish_locked(&s->empty, &result);
    status = ax_stock_fs_io_end(&io, status);
  }
  uint8_t digest[32];
  chain_digest(links, count, digest);
  if (!status && (result.chain_count != count || !same(digest, result.chain_sha256, 32)))
    status = AX_REMOVAL_E_CONFLICT;
  if (status)
    return fail(s, status);
  s->child.scope_live = 0;
  status = ax_stock_fs_borrow_end(&s->child);
  if (!status)
    status = ax_stock_chain_check(chain, links, count, 0);
  if (!status)
    status = guard(s);
  if (status)
    return fail(s, status);
  s->busy = 0;
  *output = result;
  return 0;
}
