#include "stock_memory.h"
#include "stock19148_profile.h"

void *ax_stock_allocate(ax_mem_u32 bytes)
{
    /* Success returns an owned raw block. Stock failure returns NULL after its
     * existing cleanup path. Zero size is deliberately not forwarded. */
    return bytes ? ((void *(*)(ax_mem_u32))AX19148_ALLOCATE)(bytes) : (void *)0;
}

void ax_stock_release(void *owned_raw_block)
{
    /* Treat release as void: observed r0=0 is not a general status contract. */
    if (owned_raw_block)
        ((void (*)(void *))AX19148_RELEASE)(owned_raw_block);
}

void ax_stock_publish_code(void *owned_code, ax_mem_u32 code_bytes)
{
    if (!code_bytes)
        return;
    __asm__ volatile("" ::: "memory");
    /* Resident ARM stock routine: clean 32-byte lines by MVA and drain write
     * buffer. Caller has validated size, address arithmetic and ownership. */
    ((void (*)(void *, ax_mem_u32))AX19148_DCACHE_CLEAN_DRAIN)(owned_code, code_bytes);
    /* Resident ARM stock routine: invalidate entire I-cache, then BX LR.
     * No instruction bytes may change after this publication and before use. */
    ((void (*)(void))AX19148_ICACHE_INVALIDATE)();
    __asm__ volatile("" ::: "memory");
}
