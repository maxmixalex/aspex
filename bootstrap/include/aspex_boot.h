#ifndef ASPEX_BOOT_H
#define ASPEX_BOOT_H
#include <stdint.h>
#include <stddef.h>

#define AXRT_MAGIC 0x54525841u
#define AXRT_FORMAT 1u
#define AXRT_HEADER_BYTES 64u
#define AX_BOOT_MAGIC 0x31544241u
#define AX_BOOT_ABI 0x00010003u
#define AX_BOOT_CAP_WORKSPACE 1u
#define AX_BOOT_CAP_DISTRIBUTION 2u
#define AX_BOOT_CAP_RUNTIME_UPDATE 4u
#define AX_BOOT_CAP_ENVIRONMENT 8u
#define AX_PLATFORM_APP_ID 0x41535058u
#define AX_BOOT_MIN_RUNTIME 0x00030000u
#define AX_BOOT_REVISION 19148u
#define AX_BOOT_CHUNK_BYTES 256u

/* All AXRT fields and relocation words are little-endian u32. CRC32 is the
 * IEEE polynomial over the complete file with crc32 (offset 40) treated as
 * zero. Internal ABS32 sites follow image[], strictly increasing and unique.
 * entry_offset retains the ARM/Thumb state bit. There is no fixed image-size
 * policy ceiling: checked u32 arithmetic and the original allocator apply. */
struct axrt_header {
  uint32_t magic, format, header_bytes, firmware_revision, module_version;
  uint32_t image_bytes, bss_bytes, entry_offset, reloc_count, file_bytes, crc32, flags;
  uint32_t reserved[4];
};

enum ax_boot_request_op {
  AX_BOOT_COMMAND = 1,
  AX_BOOT_APP_ACTIVATE = 2,
  AX_BOOT_APP_MANAGE = 3,
  AX_BOOT_APP_EXPORT = 4,
  AX_BOOT_APP_RECEIVE = 5,
  AX_BOOT_SHELL = 6
};
enum ax_boot_command_kind { AX_BOOT_RUN = 1, AX_BOOT_CONTROL = 2, AX_BOOT_PUT = 3 };
enum ax_boot_manage_kind {
  /* APP_MANAGE with appid=0, argc=0: remove every registered GUI package.
   * Function packages remain installed. Older modules may reject this kind. */
  AX_BOOT_REMOVE_ALL_GUI = 0x10000
};
struct ax_boot_request {
  uint32_t op, kind, argc, appid;
  void** argv;
  void* app;
  const void* self;
  uint32_t reserved;
};
struct ax_boot_api {
  uint32_t magic, abi_version, bytes, firmware_revision;
  const void* catalog_class;
  uint32_t capabilities;
  /* After the caller finishes and closes AXRTSTG.bin, validate and publish it
   * through the permanent journal. The current invocation retains its code;
   * the replacement is loaded on the next invocation. Validation/copy use
   * bounded buffers, not a replacement execution image. This synchronous
   * callback protects the journal actually selected for the caller; repeated
   * updates in one invocation retain that same recovery bank. The caller may
   * write staging, but must not modify banks/journals or retain the callback. */
  int32_t (*runtime_seal)(uint32_t* version);
  uint32_t reserved;
};
typedef uintptr_t (*ax_runtime_dispatch_fn)(const struct ax_boot_api*,
                                            const struct ax_boot_request*);

/* ASPEXRT(op,offset,data): management works while the Runtime is absent.
 * PUT accepts either <=256 bytes as an even-length hexadecimal String, or a
 * legacy u16 number. OFFSET must equal the current staging length.
 * REMOVE disables execution and retains recovery banks. PURGE also truncates
 * the Aspex-owned Runtime/staging files; user Programs/Functions are untouched.
 * SYNC requires offset=data=0 and commits original filesystem caches and NAND
 * mapping state without loading Runtime or shutting down the filesystem.
 * QUERY(offset) exposes 0:active version, 1:state, 2:journal sequence,
 * 3:active bank+1, 4:file bytes, 5:CRC32, 6:bootstrap ABI, 7:load error. */
enum ax_boot_rt_op {
  AX_RT_QUERY = 0,
  AX_RT_BEGIN = 1,
  AX_RT_PUT = 2,
  AX_RT_SEAL = 3,
  AX_RT_REMOVE = 4,
  AX_RT_ROLLBACK = 5,
  AX_RT_PURGE = 6,
  AX_RT_SYNC = 7
};
enum ax_boot_state {
  AX_BOOT_ABSENT = 0,
  AX_BOOT_ACTIVE = 1,
  AX_BOOT_DISABLED = 2,
  AX_BOOT_INVALID = 3
};
enum ax_boot_status {
  AX_BOOT_OK = 0,
  AX_BOOT_E_ARGUMENT = -1,
  AX_BOOT_E_FORMAT = -2,
  AX_BOOT_E_FIRMWARE = -3,
  AX_BOOT_E_MEMORY = -4,
  AX_BOOT_E_IO = -5,
  AX_BOOT_E_CRC = -6,
  AX_BOOT_E_RELOC = -7,
  AX_BOOT_E_VERSION = -8,
  AX_BOOT_E_ABSENT = -9,
  AX_BOOT_E_DISABLED = -10,
  AX_BOOT_E_STATE = -11
};

/* Catalog class/read/write/UI proxies remain in the permanent shim. Runtime
 * callbacks are synchronous and must not publish module pointers. Activation
 * and management use argc=0 and return zero on success. Activation establishes
 * Home before dispatch; management preserves the current Catalog view. Stable
 * proxies present failures through original-OS message widgets. */
uintptr_t ax_boot_catalog_activate(void* app, uint32_t app_id);
uintptr_t ax_boot_catalog_manage(void* app, uint32_t app_id, uint32_t op);
/* Export returns an owned stock-heap message and its positive byte count.
 * The permanent caller releases the message after the synchronous SEND. */
uintptr_t ax_boot_catalog_export(void* app, uint32_t app_id, void** output);
/* RECEIVE borrows one bounded original typed App body. Existing workspaces
 * are updated in place without replacing their private data or attachments. */
uintptr_t ax_boot_catalog_receive(void* existing, uint32_t app_id, const void* typed_body,
                                  uint32_t bytes);
uint32_t ax_boot_catalog_state(void);
void ax_boot_open_shell(void);
int32_t ax_boot_restore_builtin(uint32_t*);
int32_t ax_boot_rollback(uint32_t*);

#if UINTPTR_MAX == UINT32_MAX
_Static_assert(sizeof(struct axrt_header) == 64, "AXRT header");
_Static_assert(sizeof(struct ax_boot_request) == 32, "bootstrap request");
_Static_assert(sizeof(struct ax_boot_api) == 32, "bootstrap API");
#endif
#endif
