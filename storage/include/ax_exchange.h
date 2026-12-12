#ifndef ASPEX_EXCHANGE_H
#define ASPEX_EXCHANGE_H

#include "aspex.h"

/* One mounted exchange volume belongs to the synchronous Runtime instance.
 * The original OS keeps ownership of its NAND mapper and backing file. The
 * PC sees only 512-byte sectors inside that file while host ownership is set. */
#define AX_EXCHANGE_SECTOR_BYTES 512u
#define AX_EXCHANGE_HEADER_BYTES 4096u
#define AX_EXCHANGE_DEFAULT_SECTORS 65536u
#define AX_EXCHANGE_NAME_BYTES 768u
#define AX_EXCHANGE_E_BUSY (-11)
#define AX_EXCHANGE_E_DIRTY (-12)
#define AX_EXCHANGE_E_RANGE (-13)
#define AX_EXCHANGE_E_NOT_FOUND (-14)
#define AX_EXCHANGE_E_EXISTS (-15)
#define AX_EXCHANGE_E_NOT_DIR (-16)
#define AX_EXCHANGE_E_READ_ONLY (-17)
#define AX_EXCHANGE_E_NO_SPACE (-18)
#define AX_EXCHANGE_OPEN_READ 1u
#define AX_EXCHANGE_OPEN_WRITE 2u
#define AX_EXCHANGE_OPEN_CREATE 4u
#define AX_EXCHANGE_OPEN_TRUNCATE 8u
#define AX_EXCHANGE_OPEN_EXCLUSIVE 16u
#define AX_EXCHANGE_OPEN_APPEND 32u
#define AX_EXCHANGE_ATTRIBUTE_DIRECTORY 1u
#define AX_EXCHANGE_ATTRIBUTE_READ_ONLY 2u

struct ax_exchange;
struct ax_exchange_file;
struct ax_exchange_dir;

struct ax_exchange_backend {
  void* context;
  /* Transfers must be exact, return AX_OK, and check offset + length overflow.
   * All writes are within an already allocated, fixed-size backing file. */
  ax_status (*read_at)(void*, ax_u32, void*, ax_u32);
  ax_status (*write_at)(void*, ax_u32, const void*, ax_u32);
  ax_status (*sync)(void*);
  ax_u32 (*size)(void*);
  void* (*allocate)(ax_u32);
  void (*release)(void*);
};

enum ax_exchange_owner {
  AX_EXCHANGE_OWNER_DEVICE = 0,
  AX_EXCHANGE_OWNER_HOST = 1,
  AX_EXCHANGE_OWNER_RECOVERY = 2,
  AX_EXCHANGE_OWNER_EJECTED = 3,
  AX_EXCHANGE_OWNER_INSPECTION = 4,
};
struct ax_exchange_status {
  ax_u32 sector_count;
  ax_u32 free_sectors;
  ax_u32 open_files;
  ax_u32 open_directories;
  ax_u32 generation;
  enum ax_exchange_owner owner;
  ax_u32 dirty;
};
struct ax_exchange_info {
  ax_u32 size;
  ax_u32 attributes;
  ax_u16 modified_date; /* FAT packed date; currently the configured build date. */
  ax_u16 modified_time; /* FAT packed time. */
};
struct ax_exchange_entry {
  struct ax_exchange_info info;
  char name[AX_EXCHANGE_NAME_BYTES]; /* UTF-8, always NUL-terminated. */
};
struct ax_exchange_stock_space {
  ax_u32 bytes_per_sector;
  ax_u32 sectors_per_cluster;
  ax_u32 total_sectors;
  ax_u32 free_clusters;
  ax_u32 free_bytes;
};
/* Aspex creation/growth policy, not an estimate of the original OS's needs.
 * Keep this much original allocator space available after a new allocation. */
#define AX_EXCHANGE_ORIGINAL_RESERVE_BYTES (4u * 1024u * 1024u)
struct ax_exchange_stock_usage {
  ax_u32 total_bytes, free_bytes, allocation_unit;
  /* Disjoint categories in the original filesystem. The active file includes
   * its header, inner FAT free space, integrity area and any retained tail. */
  ax_u32 active_bytes, retained_bytes, other_bytes, reserve_bytes;
};
struct ax_exchange_stock_plan {
  ax_u32 allocated_bytes, additional_bytes, free_after_bytes, reserve_bytes;
};
/* Internal mounted-container identity for explicit self-exclusion during an
 * original-file archive. Includes the integrity area and allocated tail;
 * sector_count below still describes only the inner Mass Storage volume. */
struct ax_exchange_stock_identity {
  ax_u32 backing_bytes, sector_count, volume_generation, selector_generation, bank;
  ax_u16 name[32];
};

/* Format only a newly created and fully allocated backing file. This never
 * retries or reformats a corrupt existing volume. The caller owns the backend
 * and must keep its context alive until ax_exchange_close succeeds. */
ax_status ax_exchange_format(const struct ax_exchange_backend*, ax_u32 sectors);
ax_status ax_exchange_open(const struct ax_exchange_backend*, struct ax_exchange**);
ax_status ax_exchange_close(struct ax_exchange*);
ax_status ax_exchange_get_status(struct ax_exchange*, struct ax_exchange_status*);
ax_status ax_exchange_sync(struct ax_exchange*);
/* Internal synchronous read lease for semantic-tree verification. The caller
 * closes every direct FatFs handle before end. While leased all normal path,
 * sync, ownership and capacity operations are blocked; status is memory-only.
 * No backend write_at is permitted, even on mount failure. The borrowed LFN
 * buffer remains readable after f_readdir until the next FatFs operation.
 * The same access object must remain alive and be passed to end; a reentrant
 * caller cannot release another call's lease with a copied descriptor. */
struct ax_exchange_read_access {
  void* (*allocate)(ax_u32);
  void (*release)(void*);
  const ax_u16* lfn;
  const ax_u32* sector_reads;
  ax_u32 sectors;
};
#define AX_EXCHANGE_READ_SECTOR_LIMIT 16777216u
ax_status ax_exchange_read_begin(struct ax_exchange*, struct ax_exchange_read_access*);
ax_status ax_exchange_read_end(struct ax_exchange*, const struct ax_exchange_read_access*);
/* Idempotently create the primary filesystem directories. Never replaces a
 * conflicting file and never clears recovery ownership. */
ax_status ax_exchange_prepare_primary(struct ax_exchange*);
/* Internal growth transaction. prepare persists a rollback BPB before the
 * adapter appends storage; commit publishes capacity only after allocation.
 * abort and cold open restore the old geometry from CRC-checked backups.
 * AX_E_UNAVAILABLE means this geometry requires a copied migration. */
ax_status ax_exchange_resize_prepare(struct ax_exchange*, ax_u32 sectors);
/* Read-only geometry check: AX_OK means in-place growth is supported;
 * AX_E_UNAVAILABLE means a retained-source copy is needed. No intent, BPB,
 * header, allocation or ownership change is made. */
ax_status ax_exchange_resize_probe(struct ax_exchange*, ax_u32 sectors);
ax_status ax_exchange_resize_commit(struct ax_exchange*);
ax_status ax_exchange_resize_abort(struct ax_exchange*);
/* Copy and verify a whole clean volume into an allocated fresh backend with
 * bounded working memory. The source remains mounted and unchanged. */
ax_status ax_exchange_copy(struct ax_exchange*, const struct ax_exchange_backend*, ax_u32);

/* Host entry fails while any device-side file or directory is open. It
 * unmounts FatFs, commits the dirty marker and backing file, then grants USB
 * access. Only a successful eject publishes a clean header. Interrupted
 * transfers stay marked dirty and can be re-exported for host filesystem
 * repair; they are never automatically formatted or silently marked clean. */
ax_status ax_exchange_host_begin(struct ax_exchange*);
ax_status ax_exchange_host_read(struct ax_exchange*, ax_u32 lba, void*, ax_u32 sectors);
ax_status ax_exchange_host_write(struct ax_exchange*, ax_u32 lba, const void*, ax_u32 sectors);
ax_status ax_exchange_host_eject(struct ax_exchange*);
ax_status ax_exchange_host_end(struct ax_exchange*);

/* Device paths are absolute UTF-8 paths inside the exchange filesystem.
 * No stock OS path or NAND address is exposed. Calls reject host ownership;
 * recovery ownership permits reads only. Seek never extends a file: writes
 * at end append normally. File/directory pointers are private Runtime data. */
ax_status ax_exchange_file_open(struct ax_exchange*, const char*, ax_u32 flags,
                                struct ax_exchange_file**);
ax_status ax_exchange_file_read(struct ax_exchange_file*, void*, ax_u32, ax_u32*);
ax_status ax_exchange_file_write(struct ax_exchange_file*, const void*, ax_u32, ax_u32*);
ax_status ax_exchange_file_seek(struct ax_exchange_file*, ax_i32 offset, ax_u32 origin,
                                ax_u32* position);
ax_status ax_exchange_file_size(struct ax_exchange_file*, ax_u32*);
ax_status ax_exchange_file_close(struct ax_exchange_file*);
ax_status ax_exchange_stat(struct ax_exchange*, const char*, struct ax_exchange_info*);
ax_status ax_exchange_dir_open(struct ax_exchange*, const char*, struct ax_exchange_dir**);
/* AX_OK with entry.name[0] == 0 means end of directory. */
ax_status ax_exchange_dir_read(struct ax_exchange_dir*, struct ax_exchange_entry*);
ax_status ax_exchange_dir_close(struct ax_exchange_dir*);
ax_status ax_exchange_mkdir(struct ax_exchange*, const char*);
ax_status ax_exchange_unlink(struct ax_exchange*, const char*);
ax_status ax_exchange_rename(struct ax_exchange*, const char*, const char*);

/* Rev19148 adapter: existing ASPEXUSB.DAT when create_sectors is zero, or
 * explicit creation when it does not exist. No arbitrary stock paths. The
 * adapter owns its stock file descriptor and closes it on stock_close. */
ax_status ax_exchange_stock_open(ax_u32 create_sectors, struct ax_exchange**);
ax_status ax_exchange_stock_close(struct ax_exchange*);
/* Only larger capacities; no open file/directory handles or host owner.
 * The output may change after a copied migration. A failed publication never
 * permits deleting the old container. Caller must retain the returned mount. */
ax_status ax_exchange_stock_resize(struct ax_exchange**, ax_u32 sectors);
/* Snapshot the original allocator's current free-cluster count under its
 * filesystem mutex. This does not scan NAND or reserve space for a caller. */
ax_status ax_exchange_stock_space(struct ax_exchange_stock_space*);
/* Read only; all streams must be closed and device ownership retained. Never
 * add inner FAT usage to these outer-filesystem allocation categories. */
ax_status ax_exchange_stock_usage(struct ax_exchange*, struct ax_exchange_stock_usage*);
ax_status ax_exchange_stock_plan(struct ax_exchange*, ax_u32 sectors, int grow,
                                 struct ax_exchange_stock_plan*);
ax_status ax_exchange_stock_identity(struct ax_exchange*, struct ax_exchange_stock_identity*);

#endif
