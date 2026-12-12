#include "ax_archive_empty.h"
#include "aspex_boot.h"

enum { ENTER = 1, CHAIN = 2, SLOT1 = 3, NEXT1 = 4, SLOT2 = 5, NEXT2 = 6, RESTORE = 7, DONE = 8 };
static int same(const void* a, const void* b, uint32_t n) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < n; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static int overlap(const void* a, uint32_t an, const void* b, uint32_t bn) {
  uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
  return x > UINTPTR_MAX - an || y > UINTPTR_MAX - bn || (x < y + bn && y < x + an);
}
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static uint32_t cluster(const uint8_t* p) {
  return (uint32_t)p[26] | (uint32_t)p[27] << 8 | (uint32_t)p[20] << 16 | (uint32_t)p[21] << 24;
}
static void hash_word(struct ax_sha256* h, uint32_t n) {
  uint8_t p[4];
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(n >> (i * 8u));
  ax_sha256_update(h, p, 4);
}
static uint32_t path_bytes(const char* path) {
  if (!path || path[0] != 'A' || path[1] != ':' || path[2] != '/')
    return 0;
  uint32_t base = 0, ext = 0, dot = 0;
  for (uint32_t i = 3; i < AX_ARCHIVE_DIRECTORY_PATH_BYTES; ++i) {
    uint8_t c = (uint8_t)path[i];
    if (!c || c == '/') {
      if (!base || (dot && !ext))
        return 0;
      if (!c)
        return i + 1u;
      base = ext = dot = 0;
    } else if (c == '.') {
      if (!base || dot)
        return 0;
      dot = 1;
    } else if (c <= 32 || c >= 127 || c == '"' || c == '*' || c == ':' || c == '<' || c == '>' ||
               c == '?' || c == '\\' || c == '|' || c == '+' || c == ',' || c == ';' || c == '=' ||
               c == '[' || c == ']' || (dot ? ++ext > 3 : ++base > 8))
      return 0;
  }
  return 0;
}
static int32_t fail(struct ax_archive_empty* s, int32_t status) {
  if (!s->poisoned || !s->first_status)
    s->first_status = status ? status : AX_ARCHIVE_V2_E_BINDING;
  s->poisoned = 1;
  s->busy = 0;
  return s->first_status;
}
static int valid_cluster(const struct ax_archive_empty* s, uint32_t c) {
  return c >= 2u && c < 65536u &&
         c - 2u <
             (s->geometry.total_sectors - s->geometry.data_sector) / s->geometry.cluster_sectors;
}
static int32_t scope_check(struct ax_archive_empty* s) {
  struct ax_archive_directory_state actual;
  const struct ax_archive_directory_state* expected = s->scope_live ? &s->scope : &s->root;
  if (ax_archive_directory_state_locked(&actual) || actual.table != expected->table ||
      actual.count != expected->count || actual.fs.thread != expected->fs.thread ||
      actual.fs.fs_owner != expected->fs.fs_owner ||
      !same(actual.handles, expected->handles, sizeof actual.handles))
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  struct ax_archive_cache_geometry geometry;
  if (ax_archive_cache_geometry_locked(expected, &geometry) ||
      !same(&geometry, &s->geometry, sizeof geometry))
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  return 0;
}
static void reset_walk(struct ax_archive_empty* s) {
  for (uint32_t i = 0; i < AX_ARCHIVE_EMPTY_VISITED_BYTES; ++i)
    s->visited[i] = 0;
  s->cursor = s->first_cluster;
  s->local = s->index = s->count = s->saw_eof = 0;
  ax_sha256_begin(&s->chain_hash);
  ax_sha256_update(&s->chain_hash, "AXDCHAIN1", 9);
  hash_word(&s->chain_hash, AX_BOOT_REVISION);
  hash_word(&s->chain_hash, s->first_cluster);
  ax_sha256_begin(&s->scope_hash);
  ax_sha256_update(&s->scope_hash, "AXDIRS01", 8);
  hash_word(&s->scope_hash, AX_BOOT_REVISION);
  hash_word(&s->scope_hash, s->first_cluster);
  hash_word(&s->scope_hash, s->parent_cluster);
}
static int32_t next_cluster(struct ax_archive_empty* s, uint32_t* next) {
  if (!valid_cluster(s, s->cursor) || s->count >= 65534u)
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  uint32_t at = s->cursor / 8u, bit = 1u << (s->cursor & 7u);
  if (s->visited[at] & bit)
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  s->visited[at] |= (uint8_t)bit;
  if (s->cache.live || s->cache.poisoned)
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  s->cache = (struct ax_archive_cache_owner){0};
  int32_t status = ax_archive_cache_next_locked(&s->cache, &s->scope, s->cursor, next);
  if (status)
    return fail(s, status);
  hash_word(&s->chain_hash, s->cursor);
  hash_word(&s->chain_hash, *next);
  ++s->count;
  return scope_check(s);
}
static int dot(const struct ax_archive_v2_slot* p, uint32_t index, uint32_t expected) {
  if (p->index != index || p->role != AX_ARCHIVE_V2_SFN || p->raw[0] != '.' ||
      (index && p->raw[1] != '.') || p->raw[11] != 0x10u || cluster(p->raw) != expected ||
      word(p->raw + 28))
    return 0;
  for (uint32_t i = index ? 2u : 1u; i < 11; ++i)
    if (p->raw[i] != ' ')
      return 0;
  return 1;
}
int32_t ax_archive_empty_begin_locked(struct ax_archive_empty* s, const char* path, uint32_t first,
                                      uint32_t parent,
                                      uint8_t visited[AX_ARCHIVE_EMPTY_VISITED_BYTES]) {
  uint32_t n = path_bytes(path);
  if (!s || !visited || !n || first < 2u || first >= 65536u || parent == 1u || parent >= 65536u ||
      first == parent || overlap(s, sizeof *s, visited, AX_ARCHIVE_EMPTY_VISITED_BYTES) ||
      overlap(s, sizeof *s, path, n) || overlap(visited, AX_ARCHIVE_EMPTY_VISITED_BYTES, path, n))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  /* Fresh storage is required; no old ownership may be overwritten. */
  const uint8_t* bytes = (const uint8_t*)s;
  for (uint32_t i = 0; i < sizeof *s; ++i)
    if (bytes[i])
      return AX_ARCHIVE_V2_E_BINDING;
  struct ax_archive_directory_state root;
  if (ax_archive_directory_state_locked(&root) || word(root.handles[0] + 4) ||
      ax_archive_cache_storage_locked(&root, s, sizeof *s) ||
      ax_archive_cache_storage_locked(&root, visited, AX_ARCHIVE_EMPTY_VISITED_BYTES))
    return AX_ARCHIVE_V2_E_BINDING;
  s->initialized = s->busy = 1;
  s->path = path;
  s->path_bytes = n;
  s->visited = visited;
  s->first_cluster = first;
  s->parent_cluster = parent;
  s->root = root;
  if (ax_archive_cache_geometry_locked(&root, &s->geometry) || !valid_cluster(s, first) ||
      (parent && !valid_cluster(s, parent)))
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  s->phase = ENTER;
  s->busy = 0;
  return 0;
}
static int32_t restore(struct ax_archive_empty* s) {
  if (scope_check(s) || s->cache.live || s->cache.poisoned)
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  /* Keep scope_live until both actual A:/ and full baseline pool are proved. */
  int32_t status = ax_archive_directory_native_cwd("A:/");
  struct ax_archive_directory_state actual;
  if (status || ax_archive_directory_state_locked(&actual) ||
      !same(actual.handles, s->root.handles, sizeof actual.handles))
    return fail(s, status);
  s->scope_live = 0;
  if (scope_check(s))
    return s->first_status;
  s->closed = 1;
  return 0;
}
int32_t ax_archive_empty_step_locked(struct ax_archive_empty* s, struct ax_archive_v2_slot* output,
                                     uint32_t* present) {
  if (!s || !output || !present || overlap(s, sizeof *s, output, sizeof *output) ||
      overlap(s, sizeof *s, present, sizeof *present) ||
      overlap(output, sizeof *output, present, sizeof *present))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (!s->initialized || s->busy || s->poisoned || s->closed || s->nonempty || !s->visited ||
      overlap(output, sizeof *output, s->visited, AX_ARCHIVE_EMPTY_VISITED_BYTES) ||
      overlap(present, sizeof *present, s->visited, AX_ARCHIVE_EMPTY_VISITED_BYTES) ||
      overlap(output, sizeof *output, s->path, s->path_bytes) ||
      overlap(present, sizeof *present, s->path, s->path_bytes))
    return AX_ARCHIVE_V2_E_BINDING;
  s->busy = 1;
  if (scope_check(s))
    return s->first_status;
  const struct ax_archive_directory_state* scope = s->scope_live ? &s->scope : &s->root;
  if (ax_archive_cache_storage_locked(scope, output, sizeof *output) ||
      ax_archive_cache_storage_locked(scope, present, sizeof *present))
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  struct ax_archive_v2_slot slot = {0};
  uint32_t emitted = 0;
  uint32_t event_kind = 0, event_pass = 0, event_cluster = 0, event_next = 0;
  if (s->phase == ENTER) {
    s->scope_live = 1; /* published before original CWD, including failure */
    int32_t status = ax_archive_directory_native_cwd(s->path);
    if (status || ax_archive_directory_state_locked(&s->scope) || s->scope.table != s->root.table ||
        s->scope.count != s->root.count || s->scope.fs.thread != s->root.fs.thread ||
        s->scope.fs.fs_owner != s->root.fs.fs_owner ||
        word(s->scope.handles[0] + 4) != s->first_cluster || s->scope.handles[0][1] ||
        s->scope.handles[0][2] != 0x13 ||
        !same(s->root.handles + 2, s->scope.handles + 2, 6u * 44u))
      return fail(s, status);
    s->result.revision = AX_BOOT_REVISION;
    s->result.first_cluster = s->first_cluster;
    s->result.parent_cluster = s->parent_cluster;
    s->result.thread = s->scope.fs.thread;
    s->result.fs_owner = s->scope.fs.fs_owner;
    for (uint32_t i = 0; i < 44; ++i)
      s->result.handle[i] = s->scope.handles[0][i];
    reset_walk(s);
    s->phase = CHAIN;
  } else if (s->phase == CHAIN || s->phase == NEXT1 || s->phase == NEXT2) {
    event_kind = 2;
    event_pass = s->phase == CHAIN ? 0u : s->phase == NEXT1 ? 1u : 2u;
    event_cluster = s->cursor;
    uint32_t next = 0;
    int32_t status = next_cluster(s, &next);
    if (status)
      return status;
    event_next = next;
    if (next == AX_ARCHIVE_EMPTY_EOF) {
      uint8_t digest[32];
      ax_sha256_end(&s->chain_hash, digest);
      if (s->phase == CHAIN) {
        s->result.chain_count = s->count;
        for (uint32_t i = 0; i < 32; ++i)
          s->result.chain_sha256[i] = digest[i];
        reset_walk(s);
        s->phase = SLOT1;
      } else {
        if (!s->saw_eof || s->count != s->result.chain_count ||
            !same(digest, s->result.chain_sha256, 32))
          return fail(s, AX_ARCHIVE_V2_E_BINDING);
        if (s->phase == NEXT1) {
          s->first = s->result;
          reset_walk(s);
          s->phase = SLOT2;
        } else {
          if (s->result.eof_index != s->first.eof_index ||
              !same(s->result.dots, s->first.dots, sizeof s->result.dots) ||
              !same(s->result.scope_sha256, s->first.scope_sha256, 32))
            return fail(s, AX_ARCHIVE_V2_E_BINDING);
          for (uint32_t i = 0; i < 32; ++i)
            s->result.second_scope_sha256[i] = s->result.scope_sha256[i];
          s->result.passes = 2;
          s->phase = RESTORE;
        }
      }
    } else {
      s->cursor = next;
      s->local = 0;
      if (s->phase == NEXT1 && !s->saw_eof)
        s->phase = SLOT1;
      if (s->phase == NEXT2 && !s->saw_eof)
        s->phase = SLOT2;
    }
  } else if (s->phase == SLOT1 || s->phase == SLOT2) {
    event_kind = 1;
    event_pass = s->phase == SLOT1 ? 1u : 2u;
    if (s->cache.live || s->cache.poisoned || s->index >= AX_ARCHIVE_V2_MAX_FILES)
      return fail(s, AX_ARCHIVE_V2_E_BINDING);
    s->cache = (struct ax_archive_cache_owner){0};
    int32_t status =
        ax_archive_cache_slot_locked(&s->cache, &s->scope, s->cursor, s->local, s->index, &slot);
    if (status)
      return fail(s, status);
    if (s->index < 2u) {
      if (!dot(&slot, s->index, s->index ? s->parent_cluster : s->first_cluster))
        return fail(s, AX_ARCHIVE_V2_E_BINDING);
      s->result.dots[s->index] = slot;
    } else if (slot.raw[0] && slot.raw[0] != 0xe5) {
      /* This successful raw read proves only that the scope is not empty.
       * No failed FindFirst/IO result participates. Preserve a healthy owner
       * solely so the ordinary helper can close to A:/ before fd traversal. */
      s->nonempty = 1;
      event_kind = 3;
    }
    hash_word(&s->scope_hash, slot.index);
    hash_word(&s->scope_hash, slot.token_low);
    hash_word(&s->scope_hash, slot.token_high);
    ax_sha256_update(&s->scope_hash, slot.raw, 32);
    if (s->index >= 2u && !slot.raw[0]) {
      s->saw_eof = 1;
      s->result.eof_index = s->index;
      hash_word(&s->scope_hash, s->index);
      ax_sha256_end(&s->scope_hash, s->result.scope_sha256);
    }
    ++s->index;
    ++s->local;
    emitted = 1;
    if (s->saw_eof || s->local == s->geometry.sector_bytes * s->geometry.cluster_sectors / 32u)
      s->phase = s->phase == SLOT1 ? NEXT1 : NEXT2;
  } else if (s->phase == RESTORE) {
    if (restore(s))
      return s->first_status;
    s->complete = 1;
    s->result.completed = 1;
    s->phase = DONE;
  } else
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  if (!s->closed && scope_check(s))
    return s->first_status;
  s->event_kind = event_kind;
  s->event_pass = event_pass;
  s->event_cluster = event_cluster;
  s->event_next = event_next;
  s->busy = 0;
  if (emitted)
    *output = slot;
  *present = emitted;
  return 0;
}
int32_t ax_archive_empty_close_locked(struct ax_archive_empty* s) {
  if (!s || !s->initialized || s->busy || s->poisoned || s->closed)
    return AX_ARCHIVE_V2_E_BINDING;
  s->busy = 1;
  int32_t status = s->scope_live ? restore(s) : scope_check(s);
  if (status)
    return status;
  s->closed = 1;
  s->busy = 0;
  return 0;
}
int32_t ax_archive_empty_finish_locked(struct ax_archive_empty* s,
                                       struct ax_archive_empty_proof* output) {
  if (!s || !output || overlap(s, sizeof *s, output, sizeof *output))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (!s->initialized || s->busy || s->poisoned || !s->closed || !s->complete || s->scope_live ||
      s->cache.live || s->cache.poisoned || s->phase != DONE || s->result.passes != 2 ||
      !s->result.completed ||
      overlap(output, sizeof *output, s->visited, AX_ARCHIVE_EMPTY_VISITED_BYTES) ||
      overlap(output, sizeof *output, s->path, s->path_bytes))
    return AX_ARCHIVE_V2_E_BINDING;
  if (scope_check(s) || ax_archive_cache_storage_locked(&s->root, output, sizeof *output))
    return fail(s, AX_ARCHIVE_V2_E_BINDING);
  *output = s->result;
  return 0;
}
