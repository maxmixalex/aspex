/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_SDK_PAGED_H
#define ASPEX_SDK_PAGED_H
#include "aspex.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Optional explicit file-backed storage. This is not malloc, mmap, an MMU,
 * an OS pager, or a process boundary. One synchronous regular-thread caller;
 * never call while holding original OS locks or from an interrupt/callback.
 * Every pointer, view and handle expires with the application invocation. */
struct axp_store;

struct axp_config {
  ax_u32 size;
  ax_u32 logical_bytes;   /* Positive; rounded-up page extent <=0x7fffffff. */
  ax_u32 page_bytes;      /* Power of two, 512..65536. */
  ax_u32 cache_pages;     /* 1..1024; at most the logical page count. */
  ax_u32 ram_limit_bytes; /* Required upper bound for the library allocation. */
};

/* Backend callbacks must not reenter this library. Positive I/O results are
 * byte counts, zero is no progress, negative results are AX_E_*. Short I/O is
 * supported. The file is new, empty, transient and exclusively owned. close
 * deletes it; failed close retains its handle for retry. Failed release must
 * leave its allocation intact for retry; success consumes it. The owner must also
 * clean up an abandoned file/allocation when the invocation ends. */
struct axp_backend {
  void* context;
  void* (*allocate)(void*, ax_u32);
  ax_status (*release)(void*, void*);
  ax_i32 (*open)(void*);
  ax_status (*close)(void*, ax_i32);
  ax_i32 (*read_at)(void*, ax_i32, ax_u32, void*, ax_u32);
  ax_i32 (*write_at)(void*, ax_i32, ax_u32, const void*, ax_u32);
};

#define AXP_READ 1u
#define AXP_WRITE 2u
struct axp_view {
  void* data;
  ax_u32 bytes; /* From the requested offset through this page's logical end. */
  /* Private validation fields. Do not change or retain copies after unpin. */
  struct axp_store* owner;
  ax_u32 slot, token;
};

/* Counters saturate at UINT32_MAX. Bytes include successful short transfers;
 * page reads/writes count only completed pages. misses includes failed loads.
 * allocated_ram_bytes includes control, metadata and cache, not backend/FAT
 * allocations or physical RAM. No counter is a calibrated duration. */
struct axp_stats {
  ax_u32 size;
  ax_u32 logical_bytes, allocated_ram_bytes, cache_bytes, metadata_bytes;
  ax_u32 cache_pages, resident_pages, pinned_pages, dirty_pages, backed_pages;
  ax_u32 hits, misses, evictions, page_reads, page_writes;
  ax_u32 read_bytes, write_bytes, io_errors, busy_errors;
};

/* Pure sizing; output unchanged on error. Bounds include the exact metadata
 * for one u32 backing slot per logical page, frame records, control/alignment. */
ax_status axp_required_ram(const struct axp_config*, ax_u32* bytes);
/* On failure out is null unless file-open and allocation-release both fail.
 * That double failure returns the original open error and a closing-only
 * owner; call destroy on any nonnull owner, even after create failed. */
ax_status axp_create_with_backend(const struct axp_config*, const struct axp_backend*,
                                  struct axp_store** out);
/* Requires optional Runtime transient-file service v1. On older/unavailable
 * runtimes returns AX_E_UNAVAILABLE; no persistent-file fallback. */
ax_status axp_create(const struct ax_api*, const struct axp_config*, struct axp_store** out);

/* Optional delayed backstore. Allocate the same bounded RAM immediately, but
 * open the transient file only on the first actual page transfer. The default
 * create functions above still open immediately. The Runtime adapter validates
 * the transient service at create and again at first open. No file token or
 * volume lease exists before that open: callers must destroy the store before
 * USB/volume transfer or code-overlay retirement, even if it has not spilled.
 * First-open errors leave dirty cache data usable and report the real error;
 * only a later caller operation retries. Destroy never opens a file.
 * Logical size does not reserve disk space; callers retain their capacity and
 * host-ownership admission checks, and the real open checks current ownership. */
ax_status axp_create_lazy_with_backend(const struct axp_config*, const struct axp_backend*,
                                       struct axp_store** out);
ax_status axp_create_lazy(const struct ax_api*, const struct axp_config*, struct axp_store** out);

/* Returns one temporary page view, never a pointer spanning multiple pages.
 * At most one outstanding view per cached page; exhaustion returns AX_E_BUSY.
 * WRITE marks the whole page dirty immediately. READ data must not be changed.
 * Unpin invalidates the pointer. Token exhaustion fails closed. */
ax_status axp_pin(struct axp_store*, ax_u32 offset, ax_u32 mode, struct axp_view*);
ax_status axp_unpin(struct axp_store*, struct axp_view*);
/* Cross-page helpers. completed is always set to the successfully copied
 * prefix (zero on validation failure). Later I/O failure is not transactional.
 * Buffers must be valid, nonoverlapping caller storage for the full count. */
ax_status axp_read(struct axp_store*, ax_u32 offset, void*, ax_u32 count, ax_u32* completed);
ax_status axp_write(struct axp_store*, ax_u32 offset, const void*, ax_u32 count, ax_u32* completed);
/* Writes all dirty pages; no pins may exist. This is not a durability barrier.
 * A failed/short write keeps its resident page dirty and retryable. */
ax_status axp_flush(struct axp_store*);
ax_status axp_get_stats(const struct axp_store*, struct axp_stats*);
/* Discards transient dirty data, closes/deletes the backstore, then releases
 * RAM. Busy pins leave the object usable. A close error leaves a closing-only
 * object for destroy retry; failed RAM release also retains the object.
 * The runtime owns final scope cleanup. */
ax_status axp_destroy(struct axp_store** owner);

#ifdef __cplusplus
}
#endif
#endif
