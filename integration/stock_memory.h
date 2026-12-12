#ifndef ASPEX_PHASE6_STOCK_MEMORY_H
#define ASPEX_PHASE6_STOCK_MEMORY_H

/* Exact Rev19148 only. Main interpreter thread; IRQ/FIQ and stock pager/heap
 * state inherited. Raw blocks are not stock object-pool values. Allocation
 * failure returns NULL without entering the original UI error unwinder. */
typedef unsigned int ax_mem_u32;
void* ax_stock_allocate(ax_mem_u32 bytes);
void ax_stock_release(void* owned_raw_block);
void ax_stock_publish_code(void* owned_code, ax_mem_u32 code_bytes);

#endif
