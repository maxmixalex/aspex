#include "stock_continuity_native.h"
#include "stock_boot_quiet_native.h"

extern void ax_runtime_dispatch(void);
extern uint8_t ax_stock_component_last[];
#ifdef ASPEX_NATIVE_FINALIZER
extern uint32_t ax_finalizer_resident_end;
#endif
static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)(uintptr_t)address;
}
static void words(uint32_t* output, uint32_t address, uint32_t count) {
  for (uint32_t i = 0; i < count; ++i)
    output[i] = word(address + i * 4u);
}
static uint32_t ram(uint32_t address, uint32_t bytes) {
  return address >= 0x1000u && address <= 0x80000u - bytes && !(address & 3u);
}
static int32_t allocation(struct ax_stock_cache_allocation* out, uint32_t pointer) {
  if (!ram(pointer, 4) || pointer < 0x1020u || !(pointer & 4095u))
    return -1;
  uint32_t address = word(0x1f01cu), previous = 0, found = 0, count = 0;
  while (address) {
    if (++count > 32 || !ram(address, 44))
      return -1;
    uint32_t record[11];
    words(record, address, 11);
    if (record[1] != previous)
      return -1;
    uint32_t pages = record[7] & 65535u, start = record[4];
    if (!pages || pages > 128u || !ram(start, pages * 4096u))
      return -1;
    if (pointer >= start && pointer < start + pages * 4096u) {
      if (found++)
        return -1;
      out->address = address;
      for (uint32_t i = 0; i < 11; ++i)
        out->words[i] = record[i];
    }
    previous = address;
    address = record[0];
  }
  if (found != 1 || !ram(out->words[2], 56))
    return -1;
  words(out->pool, out->words[2], 14);
  /* Exact EFF7E guard and EF5B0/F005C byte-pool header selection. Page-aligned
   * inputs would call the translation service; this bounded RAM path rejects
   * that different allocator branch instead of speculating about it. */
  out->block_start = pointer - (word(pointer - 4u) == 0xdeadfaceu ? 16u : 12u);
  out->block_end = word(out->block_start);
  out->block_pool = word(out->block_start + 4u);
  return 0;
}
int32_t ax_swc_capture(struct ax_stock_continuity_snapshot* s) {
  if (!s || ax_sbq_capture_locked(&s->boot))
    return -1;
  words(s->cache, 0x1ff40u, 80);
  words(s->ring, 0x18ad0u, 16);
  words(s->dpc_stack, 0x18b10u, 256);
  s->delivered[0] = s->dpc_stack[244];
  s->delivered[1] = s->dpc_stack[245];
  s->arena[0] = (uint32_t)(uintptr_t)ax_runtime_dispatch;
  uintptr_t last = (uintptr_t)ax_stock_component_last;
  /* Keep the relocated literal inside the admitted image/BSS. Its exclusive
   * end is computed after relocation, never an out-of-range ABS32 addend. */
  __asm__ volatile("" : "+r"(last));
  s->arena[1] = (uint32_t)last + 1u;
#ifdef ASPEX_NATIVE_FINALIZER
  /* The same ordinary allocator owner also retains immutable evidence after
   * the linked BSS. Entry validates that exact adjacent package before this
   * capture, and every cache/worker check excludes the complete live owner. */
  if (ax_finalizer_resident_end <= s->arena[1] || ax_finalizer_resident_end > 0x80000u)
    return -1;
  s->arena[1] = ax_finalizer_resident_end;
#endif
  s->fs_pointer = word(0x1f878u);
  words(s->fs_mutex, 0x1f84cu, 4);
  words(s->nand_mutex, 0x22050u, 4);
  words(s->heap_mutex, 0x1f03cu, 4);
  s->heap_debug = word(0x1f0b8u) & 255u;
  for (uint32_t i = 0; i < 10; ++i) {
    s->allocations[i] = (struct ax_stock_cache_allocation){0};
    const uint32_t* r = s->cache + 12u + i * 5u;
    if (i && r[1] && allocation(&s->allocations[i], r[4]))
      return -1;
  }
  return 0;
}
