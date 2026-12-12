#include "c_worker_arena.h"
#include <assert.h>
#include <stdint.h>
#include <string.h>
struct slot {
  unsigned char* pointer;
  ax_u32 bytes;
  unsigned char marker;
};
int main(void) {
  _Alignas(8) unsigned char storage[4096 + 16];
  /* Initialize exactly the complete fixture array, including guard regions. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(storage, 0x5a, sizeof(storage));
  struct ax_c_arena arena;
  assert(ax_c_arena_init(&arena, storage + 8, 4096) == AX_OK);
  struct slot slots[24] = {0};
  uint32_t random = 0x1842;
  for (unsigned step = 0; step < 20000; ++step) {
    random = random * 1664525u + 1013904223u;
    struct slot* slot = &slots[random % 24];
    for (ax_u32 i = 0; i < slot->bytes; ++i)
      assert(slot->pointer[i] == slot->marker);
    ax_u32 bytes = (random >> 8) % 900;
    if (!slot->pointer && !bytes)
      bytes = 1;
    if (random & 1) {
      unsigned char* p = ax_c_arena_resize(&arena, slot->pointer, bytes);
      if (!bytes) {
        slot->pointer = NULL;
        slot->bytes = 0;
      } else if (p) {
        for (ax_u32 i = 0; i < slot->bytes && i < bytes; ++i)
          assert(p[i] == slot->marker);
        for (ax_u32 i = slot->bytes; i < bytes; ++i)
          assert(p[i] == 0);
        slot->pointer = p;
        slot->bytes = bytes;
        slot->marker = (unsigned char)random;
        /* p owns the successful allocation of exactly bytes below. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memset(p, slot->marker, bytes);
      } else
        for (ax_u32 i = 0; i < slot->bytes; ++i)
          assert(slot->pointer[i] == slot->marker);
    } else {
      void* old = slot->pointer;
      assert(ax_c_arena_release(&arena, old) == AX_OK);
      if (old)
        assert(ax_c_arena_release(&arena, old) == AX_E_HANDLE);
      *slot = (struct slot){0};
    }
    ax_u32 total = 0, blocks = 0;
    for (unsigned i = 0; i < 24; ++i) {
      total += slots[i].bytes;
      blocks += slots[i].pointer != NULL;
    }
    assert(total == arena.requested && blocks == arena.blocks && arena.charged <= 4096);
    for (unsigned i = 0; i < 8; ++i)
      assert(storage[i] == 0x5a && storage[4104 + i] == 0x5a);
  }
  for (unsigned i = 0; i < 24; ++i)
    assert(ax_c_arena_release(&arena, slots[i].pointer) == AX_OK);
  assert(!arena.blocks && !arena.charged && !arena.requested && arena.failures);
  void* whole = ax_c_arena_allocate(&arena, 4080);
  assert(whole && !ax_c_arena_allocate(&arena, 1));
  assert(ax_c_arena_release(&arena, whole) == AX_OK);
  return 0;
}
