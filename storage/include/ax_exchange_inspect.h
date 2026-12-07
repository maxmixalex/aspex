#ifndef ASPEX_EXCHANGE_INSPECT_H
#define ASPEX_EXCHANGE_INSPECT_H
#include "ax_exchange.h"

/* Internal no-repair inspection, not a public App ABI or removal permission.
 * This prevents this layer from calling source.write_at. Original filesystem
 * open/close/sync may have internal cache/media effects; no NAND-zero-write
 * guarantee is made. Every source must remain exclusively owned and stable. */
enum ax_exchange_inspect_slot_state {
  AX_INSPECT_SLOT_UNKNOWN = 0,
  AX_INSPECT_SLOT_ZERO = 1,
  AX_INSPECT_SLOT_VALID = 2,
  AX_INSPECT_SLOT_INVALID = 3,
  AX_INSPECT_SLOT_IO = 4
};
enum ax_exchange_inspect_reason {
  AX_INSPECT_OK = 0,
  AX_INSPECT_ARGUMENT = 1,
  AX_INSPECT_IO = 2,
  AX_INSPECT_BAD_RECORD = 3,
  AX_INSPECT_SINGLE_RECORD = 4,
  AX_INSPECT_BANK_CONFLICT = 5,
  AX_INSPECT_GENERATION = 6,
  AX_INSPECT_GEOMETRY_CONFLICT = 7,
  AX_INSPECT_DIRTY = 8,
  AX_INSPECT_GROWING = 9,
  AX_INSPECT_CHANGED = 10,
  AX_INSPECT_BUSY = 11,
  AX_INSPECT_MEMORY = 12,
  AX_INSPECT_CLOSE_UNCERTAIN = 13,
  AX_INSPECT_MISSING = 14
};
struct ax_exchange_inspect_slot {
  ax_u32 state, generation, bank, version, sectors, limit, flags, boot_crc;
};
struct ax_exchange_inspect_pair {
  ax_u32 reason, selected, generation, bank, sectors, limit, backing_bytes, legacy_zero;
  struct ax_exchange_inspect_slot slot[2];
};
struct ax_exchange_inspect_report {
  ax_u32 reason, close_uncertain;
  struct ax_exchange_inspect_pair selector, header;
};

/* Pure parsing. Slots must each contain exactly 512 caller-owned bytes. Only
 * two all-zero selectors select legacy bank 0. Otherwise both must be valid,
 * agree on bank and have strictly adjacent, nonzero generations without wrap.
 * Headers similarly require a converged geometry and a clean newest record;
 * an older dirty record is the normal preceding transaction and is allowed.
 * Invalid/single/ambiguous pairs never fall back to an older bank or repair. */
ax_status ax_exchange_inspect_selectors(const ax_u8[2][512], struct ax_exchange_inspect_pair*);
ax_status ax_exchange_inspect_headers(const ax_u8[2][512], ax_u32 backing_bytes,
                                      struct ax_exchange_inspect_pair*);

/* Separate opener: copies callbacks, reserves the single FatFs namespace before
 * any callback, reads -> syncs -> independently rereads exact control records.
 * It never calls ordinary open, resize_abort or mark-dirty. write_at is replaced
 * by a permanent rejecting stub, even when the caller supplied a writer.
 * Use only read_begin/read_end (including AXMSTRE2), memory-only status and close.
 * Normal paths/MSC/capacity/sync cannot grant writing after a read lease ends.
 * The caller owns backend.context; generic close consumes only the volume and
 * releases it even if sync/unmount fails. It cannot close a raw source handle. */
ax_status ax_exchange_open_readonly(const struct ax_exchange_backend*,
                                    struct ax_exchange_inspect_report*, struct ax_exchange**);

/* Exact original names, opened with "r" only; no source is created or repaired.
 * Before any original open, reserve the global namespace and check ordinary
 * stock ownership. Failed original close retains recovery responsibility and
 * the namespace reservation until restart; it is never retried as a presumed
 * live handle. report.close_uncertain distinguishes this from a closed source.
 * The caller must retain this adapter/module and its recovery state until that
 * restart; unloading or reinitializing it does not resolve an unknown handle.
 * The early finalizer availability of these original calls is not established. */
ax_status ax_exchange_stock_open_readonly(struct ax_exchange_inspect_report*, struct ax_exchange**);
ax_status ax_exchange_stock_close_readonly(struct ax_exchange*, struct ax_exchange_inspect_report*);
#endif
