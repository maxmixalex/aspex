/* SPDX-License-Identifier: MIT. Fixed-region allocator, no OS allocation. */
#include "c_worker_arena.h"
#include <stdint.h>
#include <string.h>

#define BLOCK_TAG 0x41524342u
struct block {
  ax_u32 bytes, requested, used, tag;
};
static int valid(const struct ax_c_arena* a, const struct block* b) {
  uintptr_t offset = (uintptr_t)b - (uintptr_t)a->base;
  return offset <= a->bytes - sizeof(*b) && b->tag == BLOCK_TAG && b->bytes >= 24 &&
         !(b->bytes & 7u) && b->bytes <= a->bytes - offset && b->used <= 1 &&
         b->requested <= b->bytes - sizeof(*b);
}
int ax_c_arena_contains(const struct ax_c_arena* a, const void* p) {
  return a && a->base && (uintptr_t)p >= (uintptr_t)a->base + sizeof(struct block) &&
         (uintptr_t)p < (uintptr_t)a->base + a->bytes;
}
ax_status ax_c_arena_init(struct ax_c_arena* a, void* p, ax_u32 bytes) {
  if (!a || !p || ((uintptr_t)p & 7u) || bytes < 24 || (bytes & 7u))
    return AX_E_ARGUMENT;
  *a = (struct ax_c_arena){.base = p, .bytes = bytes};
  /* The complete region belongs to this stopped/unused arena. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(p, 0, bytes);
  *(struct block*)p = (struct block){bytes, 0, 0, BLOCK_TAG};
  return AX_OK;
}
static struct block* next(const struct ax_c_arena* a, const struct block* b) {
  ax_u8* p = (ax_u8*)b + b->bytes;
  return p == a->base + a->bytes ? NULL : (void*)p;
}
static void split(struct block* b, ax_u32 bytes) {
  ax_u32 remaining = b->bytes - bytes;
  if (remaining >= 24) {
    *(struct block*)((ax_u8*)b + bytes) = (struct block){remaining, 0, 0, BLOCK_TAG};
    b->bytes = bytes;
  }
}
static void failed(struct ax_c_arena* a, ax_u32 bytes) {
  ++a->failures;
  a->last_failed = bytes;
}
void* ax_c_arena_allocate(struct ax_c_arena* a, ax_u32 bytes) {
  if (!bytes)
    bytes = 1;
  if (bytes > UINT32_MAX - sizeof(struct block) - 7u) {
    failed(a, bytes);
    return NULL;
  }
  ax_u32 required = (bytes + sizeof(struct block) + 7u) & ~7u;
  for (struct block* b = (void*)a->base; b; b = next(a, b)) {
    if (!valid(a, b))
      break;
    if (b->used || b->bytes < required)
      continue;
    split(b, required);
    b->used = 1;
    b->requested = bytes;
    ++a->blocks;
    a->requested += bytes;
    a->charged += b->bytes;
    if (a->charged > a->peak)
      a->peak = a->charged;
    void* payload = b + 1;
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memset(payload, 0, bytes);
    return payload;
  }
  failed(a, bytes);
  return NULL;
}
static struct block* find(struct ax_c_arena* a, void* p, struct block** previous) {
  *previous = NULL;
  if (!ax_c_arena_contains(a, p))
    return NULL;
  for (struct block* b = (void*)a->base; b; b = next(a, b)) {
    if (!valid(a, b))
      return NULL;
    if (b + 1 == p)
      return b->used ? b : NULL;
    *previous = b;
  }
  return NULL;
}
static void merge_next(struct ax_c_arena* a, struct block* b) {
  struct block* n = next(a, b);
  if (n && valid(a, n) && !n->used)
    b->bytes += n->bytes;
}
ax_status ax_c_arena_release(struct ax_c_arena* a, void* p) {
  if (!p)
    return AX_OK;
  struct block* previous;
  struct block* b = find(a, p, &previous);
  if (!b)
    return AX_E_HANDLE;
  --a->blocks;
  a->requested -= b->requested;
  a->charged -= b->bytes;
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(p, 0, b->bytes - sizeof(*b));
  b->used = b->requested = 0;
  merge_next(a, b);
  if (previous && !previous->used)
    previous->bytes += b->bytes;
  return AX_OK;
}
void* ax_c_arena_resize(struct ax_c_arena* a, void* p, ax_u32 bytes) {
  if (!p)
    return ax_c_arena_allocate(a, bytes);
  struct block* previous;
  struct block* b = find(a, p, &previous);
  if (!b)
    return NULL;
  if (!bytes) {
    (void)ax_c_arena_release(a, p);
    return NULL;
  }
  if (bytes <= UINT32_MAX - sizeof(*b) - 7u) {
    ax_u32 required = (bytes + sizeof(*b) + 7u) & ~7u;
    ax_u32 old_extent = b->bytes;
    struct block* n = next(a, b);
    if (b->bytes >= required || (n && valid(a, n) && !n->used && b->bytes + n->bytes >= required)) {
      if (b->bytes < required)
        b->bytes += n->bytes;
      split(b, required);
      if (bytes > b->requested)
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memset((ax_u8*)p + b->requested, 0, bytes - b->requested);
      a->requested = a->requested - b->requested + bytes;
      a->charged = a->charged - old_extent + b->bytes;
      if (a->charged > a->peak)
        a->peak = a->charged;
      b->requested = bytes;
      n = next(a, b);
      if (n && !n->used)
        merge_next(a, n);
      return p;
    }
  }
  void* result = ax_c_arena_allocate(a, bytes);
  if (!result)
    return NULL;
  ax_u32 copied = b->requested < bytes ? b->requested : bytes;
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(result, p, copied);
  (void)ax_c_arena_release(a, p);
  return result;
}
