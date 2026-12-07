#ifndef ASPEX_NATIVE_LOADER_H
#define ASPEX_NATIVE_LOADER_H
#include <stdint.h>
#include "aspex.h"

#define AXL_ABI 0x00010007u
#define AXL_PLATFORM 0x36435841u /* AXC6; actual Rev19148 Core adapter */
#define AXL_CORE_VERSION 0x00010007u
#define AXL_HEADER_BYTES 128u
#define AXL_PREVIEW_METADATA_MAX 4096u
#define AXL_CAPS 131071u
#define AXL_STAGE_FILE 1u /* Legacy staging bank, retained for existing installs. */
#define AXL_STAGE_BANK1 0xFFFFFFF1u
#define AXL_STAGE_JOURNAL0 0xFFFFFFF2u
#define AXL_STAGE_JOURNAL1 0xFFFFFFF3u
#define AXL_DIRECTORY0 0xFFFFFFFCu
#define AXL_DIRECTORY1 0xFFFFFFFDu
#define AXL_LEGACY_SLOTS 4u
/* File IDs 2 + 4*slot ... 5 + 4*slot must stay below reserved IDs. */
#define AXL_SLOT_REPRESENTATION_MAX ((AXL_STAGE_BANK1 - 6u) / 4u + 1u)
#define AXL_ENTRY_LEGACY 0u
#define AXL_ENTRY_GUI 1u
#define AXL_METADATA_NAME 1u
#define AXL_METADATA_DESCRIPTION 2u
#define AXL_METADATA_ICON 3u
#define AXL_METADATA_CATALOG_PRIVATE 0xA501u
#define AXL_METADATA_CATALOG_PACKAGE 0xA502u
#define AXL_ICON_MONO1 1u
#define AXL_RECORD_ACTIVE 1u
#define AXL_RECORD_REMOVED 2u
#define AXL_RECORD_DISABLED 3u

enum axl_error {
  AXL_OK = 0,
  AXL_E_NOFILE = -1,
  AXL_E_FORMAT = -2,
  AXL_E_ABI = -3,
  AXL_E_PLATFORM = -4,
  AXL_E_REVISION = -5,
  AXL_E_CAP = -6,
  AXL_E_CRC = -7,
  AXL_E_RESOURCE = -8,
  AXL_E_RELOC = -9,
  AXL_E_ENTRY = -10,
  AXL_E_EXISTS = -11,
  AXL_E_NOTFOUND = -12,
  AXL_E_VERSION = -13,
  AXL_E_BUSY = -14,
  AXL_E_IO = -15,
  AXL_E_APP = -16,
  AXL_E_RETURN = -17,
  AXL_E_DISABLED = -18,
  AXL_E_STATE = -21,
  AXL_E_CONFLICT = -22,
  AXL_E_EXHAUSTED = -23,
  AXL_E_ARGUMENT = -24
};
enum axl_operation {
  AXL_BEGIN = 1,
  AXL_SEAL = 2,
  AXL_REMOVE = 3,
  AXL_INSPECT = 4,
  AXL_STAGE_SIZE = 5,
  AXL_DISABLE = 6,
  AXL_ENABLE = 7
};

/* Core-private stock adapters. File IDs select fixed owned names, never a
 * caller-controlled address/path. open(write=1) means truncate, 0 means read.
 * Only AXL_E_NOFILE means confirmed absence; every other negative open
 * result is an I/O error and must never be treated as an empty catalog slot.
 * read/write return byte counts; 0 read means EOF, close success is zero.
 * allocate/release are the paired stock allocator. publish performs D clean,
 * write-buffer drain and I invalidation on the owned copied ARM image.
 * No host syscall, injected PC, or external memory arena is used. */
struct axl_io {
  void* user;
  int32_t (*open)(void*, uint32_t file, int write);
  int32_t (*read)(void*, int32_t, void*, uint32_t);
  int32_t (*write)(void*, int32_t, const void*, uint32_t);
  int32_t (*close)(void*, int32_t);
  void* (*allocate)(void*, uint32_t);
  void (*release)(void*, void*);
  int32_t (*publish)(void*, void*, uint32_t);
  /* Optional private storage barrier: seal calls this after closing and
   * validating the inactive bank, before publishing its journal record.
   * The integration layer also persists the final journal/Catalog change. */
  int32_t (*sync)(void*);
};
struct axl_header {
  uint32_t abi, app_id, version, caps, image, text, rodata, data, bss, entry, reloc_count, stack,
      heap, memory, crc, file_bytes, format, metadata_bytes, entry_kind;
};
struct axl_image {
  struct axl_header h;
  void* allocation;
  uint8_t *base, *stack_bottom, *stack_top;
  uint32_t allocation_bytes, loaded, busy, calls;
};
/* C stack saved in the private app-stack handoff words, not global writable
 * Core storage. The app must obey ordinary AAPCS and return synchronously. */
struct axl_trace {
  uint32_t before[8], after[8];
  uintptr_t expected_sp, returned_sp;
  int32_t app_status;
  uint32_t calls;
};
struct axl_record {
  uint32_t valid, sequence, state, bank, app_id, version, content_crc, file_bytes, journal;
};
/* UTF-8 text and icon are borrowed slices, with explicit byte lengths.
 * Metadata read owns allocation until free; enumerate owns it only for the
 * callback. The internal name is always zero-terminated ASCII. */
struct axl_metadata {
  struct axl_header h;
  uint32_t minimum_core;
  void* allocation;
  const uint8_t* encoded;
  uint32_t encoded_bytes;
  char internal_name[32];
  const char *display_name, *description;
  uint32_t display_name_bytes, description_bytes;
  const uint8_t* icon;
  uint32_t icon_bytes, icon_width, icon_height, icon_format;
};
struct axl_catalog_entry {
  uint32_t slot;
  struct axl_record record;
  struct axl_metadata metadata;
};
typedef int32_t (*axl_catalog_visitor)(void*, const struct axl_catalog_entry*);
struct axl_receipt {
  uint32_t app_id, version, slot, sequence, bank, staged_bytes, committed;
  int32_t status;
};

/* All mutable state is owned by the caller or allocated stock heap.
 * Initialize axl_image to all zero before load. A loaded image must be
 * unloaded before reuse; load rejects a nonempty destination. */
int32_t axl_load(const struct axl_io*, uint32_t, const struct ax_api*, struct axl_image*);
int32_t axl_invoke(struct axl_image*, const struct ax_api*, const struct ax_call*,
                   struct ax_result*, struct axl_trace*);
int32_t axl_unload(const struct axl_io*, struct axl_image*);
/* Zero count is a validated no-op at the current committed offset.
 * A nonmatching offset is STATE. A failed bank write leaves the committed
 * stage unchanged; query STAGE_SIZE after an uncertain journal close. */
int32_t axl_put_bytes(const struct axl_io*, uint32_t offset, const void*, uint32_t count);
/* Replace a staging bank from a durable seekable source in one transaction.
 * The reader returns exactly the requested bytes, or a negative error. The
 * previous stage remains selected until the complete copy is read back and
 * synchronized. Memory use is bounded independently of package size. */
typedef int32_t (*axl_source_read)(void*, uint32_t offset, void*, uint32_t count);
/* Unverified display preview, not a validation or execution permission. Reads
 * one header and at most AXL_PREVIEW_METADATA_MAX bytes of metadata, with no
 * image/CRC/relocation reads. The caller supplies the actual source length and
 * owns its open/close lifetime. Allocates metadata only; free it on success.
 * Errors clear metadata. Complete validation remains required before RUN. */
int32_t axl_preview_source(const struct axl_io*, const struct ax_api*, axl_source_read,
                           void* source, uint32_t source_bytes, struct axl_metadata*);
/* Read-only package validation, including every relocation offset and target.
 * Both adapters must address the same stable source. Allocates metadata only,
 * never an executable image/BSS/stack, and never publishes or invokes code.
 * On success the caller owns metadata until axl_metadata_free; errors clear it.
 * A later SEAL/START still loads and validates the actual execution allocation. */
int32_t axl_validate_source(const struct axl_io*, uint32_t file, const struct ax_api*,
                            axl_source_read, void* source, struct axl_metadata*);
int32_t axl_stage_source(const struct axl_io*, axl_source_read, void*, uint32_t bytes);
int32_t axl_put(const struct axl_io*, uint32_t offset, uint32_t u16value);
int32_t axl_control(const struct axl_io*, const struct ax_api*, uint32_t op, uint32_t arg,
                    struct axl_receipt*);
int32_t axl_find(const struct axl_io*, uint32_t app_id, struct axl_record*, uint32_t* file);
/* Enumerates active and disabled records; nonzero visitor status stops and
 * is returned. Mutation during enumeration is not supported. */
int32_t axl_enumerate(const struct axl_io*, const struct ax_api*, axl_catalog_visitor, void*);
int32_t axl_metadata_read(const struct axl_io*, const struct ax_api*, uint32_t app_id,
                          struct axl_metadata*);
void axl_metadata_free(const struct axl_io*, struct axl_metadata*);
int32_t axl_run(const struct axl_io*, const struct ax_api*, uint32_t app_id, const struct ax_call*,
                struct ax_result*, struct axl_trace*);
int32_t axl_native_call(uintptr_t, const struct ax_api*, const struct ax_call*, struct ax_result*,
                        uintptr_t, struct axl_trace*);
#endif
