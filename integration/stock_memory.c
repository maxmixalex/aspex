#include "stock_memory.h"
#include "stock19148_profile.h"

void* ax_stock_allocate(ax_mem_u32 bytes) {
  void* owned = (void*)0;
  if (!bytes || bytes > AX19148_ALLOCATION_MAX_BYTES)
    return (void*)0;

  /* Unlike 0xEF40F, this original entry returns its allocation status without
   * posting error 43, releasing the UI reserve or unwinding the interpreter.
   * A failed allocator may have touched its out parameter during rollback;
   * only a successful call transfers ownership to us. */
  if (((int (*)(void**, ax_mem_u32, ax_mem_u32, ax_mem_u32))AX19148_ALLOCATE_STATUS)(&owned, bytes,
                                                                                     1, 2) != 0 ||
      !owned)
    return (void*)0;

  if ((ax_mem_u32)owned > (ax_mem_u32)-1 - bytes ||
      ((int (*)(void*, ax_mem_u32))AX19148_ALLOCATION_GUARD)(owned, bytes) != 0) {
    /* The public release wrapper decrements the live-block counter. This
     * rejected allocation has not entered that accounting yet. */
    ((int (*)(void*))AX19148_RELEASE_RAW)(owned);
    return (void*)0;
  }

  /* Keep the same allocation/release accounting as the original wrapper.
   * This is the verified Rev19148 RAM global, not an ordinary C allocation.
   * Calls are restricted to the main interpreter thread by our adapter. */
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
  ++*(volatile ax_mem_u32*)AX19148_ALLOCATION_COUNT;
  return owned;
}

void ax_stock_release(void* owned_raw_block) {
  /* Treat release as void: observed r0=0 is not a general status contract. */
  if (owned_raw_block)
    ((void (*)(void*))AX19148_RELEASE)(owned_raw_block);
}

void ax_stock_publish_code(void* owned_code, ax_mem_u32 code_bytes) {
  if (!code_bytes)
    return;
  __asm__ volatile("" ::: "memory");
  /* Resident ARM stock routine: clean 32-byte lines by MVA and drain write
   * buffer. Caller has validated size, address arithmetic and ownership. */
  ((void (*)(void*, ax_mem_u32))AX19148_DCACHE_CLEAN_DRAIN)(owned_code, code_bytes);
  /* Resident ARM stock routine: invalidate entire I-cache, then BX LR.
   * No instruction bytes may change after this publication and before use. */
  ((void (*)(void))AX19148_ICACHE_INVALIDATE)();
  __asm__ volatile("" ::: "memory");
}
