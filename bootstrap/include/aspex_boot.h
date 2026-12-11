#ifndef ASPEX_BOOT_H
#define ASPEX_BOOT_H
#include <stdint.h>
#include <stddef.h>

#define AXRT_MAGIC 0x54525841u
#define AXRT_FORMAT 1u
#define AXRT_PAIR_FORMAT 2u
#define AXRT_SHELL_MODULE_ABI 0x00010000u
#define AXRT_HEADER_BYTES 64u
#define AX_BOOT_MAGIC 0x31544241u
#define AX_BOOT_ABI 0x00010005u
#define AX_BOOT_CAP_WORKSPACE 1u
#define AX_BOOT_CAP_DISTRIBUTION 2u
#define AX_BOOT_CAP_RUNTIME_UPDATE 4u
#define AX_BOOT_CAP_ENVIRONMENT 8u
#define AX_BOOT_CAP_COLD_MAINTENANCE 16u
#define AX_BOOT_CAP_SHELL_MODULE 32u
#define AX_PLATFORM_APP_ID 0x41535058u
/* Display identity of the environment, independent of the persistent entry's
 * format sentinel and the monotonically increasing AXRT update version. */
#define AX_PLATFORM_DISPLAY_VERSION 0x00030100u
#define AX_BOOT_MIN_RUNTIME 0x00030000u
#ifndef ASPEX_STOCK_REVISION
#define ASPEX_STOCK_REVISION 19148
#endif
#if ASPEX_STOCK_REVISION == 19148
#define AX_BOOT_REVISION 19148u
#elif ASPEX_STOCK_REVISION == 17818
#define AX_BOOT_REVISION 17818u
#else
#error "Unsupported original firmware revision"
#endif
#define AX_BOOT_CHUNK_BYTES 256u
#define AX_BOOT_API_V1_3_BYTES 32u
#define AX_BOOT_API_V1_4_BYTES 40u
#define AX_BOOT_API_V1_5_BYTES 44u
#define AX_BOOT_API_V1_6_BYTES 48u
#define AX_BOOT_HOME_INPUT_ABI 0x00010006u
#define AX_BOOT_CAP_HOME_INPUT 64u
#define AX_BOOT_HOME_INPUT_READY 0x4158494Eu
#define AX_BOOT_HOME_INPUT_CANCELLED (-100)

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
/* AXRT v2 keeps the same Core header/image/relocation prefix and appends one
 * AXRT v1 Shell module. flags stays zero; reserved[] is {Shell file bytes,
 * Shell CRC32, AXRT_SHELL_MODULE_ABI, 0}. Both module versions must match.
 * The outer CRC covers the complete pair. Only the Core is resident while an
 * application runs. Format 1 remains readable and independently updateable. */
struct ax_boot_module_source {
  uint32_t size, abi_version, bytes, version, crc32;
  void* context;
  /* Borrowed only during the enclosing Runtime invocation. Reads are bounded
   * to the selected protected bank's immutable Shell extent and close the
   * original file before returning. No callback may escape this lifetime. */
  int32_t (*read)(void*, uint32_t offset, void*, uint32_t count);
};

enum ax_boot_request_op {
  AX_BOOT_COMMAND = 1,
  AX_BOOT_APP_ACTIVATE = 2,
  AX_BOOT_APP_MANAGE = 3,
  AX_BOOT_APP_EXPORT = 4,
  AX_BOOT_APP_RECEIVE = 5,
  AX_BOOT_SHELL = 6,
  AX_BOOT_MAINTENANCE = 7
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
struct ax_boot_maintenance_source;
struct ax_boot_home_input {
  uint32_t bytes;
  void* context;
  /* Synchronous bounded deep copy only. Bootstrap commits after Runtime
   * returns READY and its executable allocation has been released. */
  int32_t (*capture)(void*, const char*);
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
  /* ABI 1.4 tail. Check bytes before reading these fields. Publication is
   * synchronous and never calls SAVE or starts the staged tool. */
  int32_t (*maintenance_arm)(const struct ax_boot_maintenance_source*);
  int32_t (*maintenance_cancel)(void);
  /* ABI 1.5 tail, null for a monolithic v1 Runtime. */
  const struct ax_boot_module_source* shell_module;
  /* Optional ABI 1.6 tail. Absent from the advertised ABI 1.5 prefix. */
  const struct ax_boot_home_input* home_input;
};

/* Portable Runtime-side validation of the optional Bootstrap tail. */
const struct ax_boot_home_input* ax_boot_home_provider(const struct ax_boot_api*);

#define AX_BOOT_COLD_CONTEXT_MAGIC 0x314D4341u /* ACM1 */
#define AX_BOOT_MAINTENANCE_ARCHIVE_ONLY 1u
#define AX_BOOT_ORIGIN_PRIMARY_RESTORE 1u
#define AX_BOOT_MAINTENANCE_APP_ID 0x41584447u /* AXDG; archive/diagnostic helper */
#define AX_BOOT_MAINTENANCE_CONTEXT_BYTES 96u
enum ax_boot_maintenance_phase {
  AX_BOOT_MAINTENANCE_ARMED = 1,
  AX_BOOT_MAINTENANCE_CANCELLED = 2,
  AX_BOOT_MAINTENANCE_ENTERED = 3,
  AX_BOOT_MAINTENANCE_COMPLETE = 4,
  AX_BOOT_MAINTENANCE_FAILED = 5,
  AX_BOOT_MAINTENANCE_PREPARING = 6
};

/* A borrowed context constructed only at the original primary-thread boundary
 * after settings/view restoration and before its first event-queue dispatch.
 * This provenance is not proof of a hardware cold reset or successful SAVE.
 * restore_reason is the unmodified stock retry value, not a cold-boot flag.
 * Only ARCHIVE_ONLY is supported. No field authorizes native-file conversion.
 * The Runtime passes this same context through ax_call.context while invoking
 * the fixed-bank helper, with argc=0. It must not retain this stack pointer. */
struct ax_boot_cold_context {
  uint32_t magic, bytes, format, origin;
  uint32_t mode, restore_reason, sequence, helper_bank;
  uint32_t helper_bytes, helper_version;
  uint8_t nonce[16], helper_sha256[32];
  uint32_t intent_phase, reserved;
};

/* Permanent-shim storage APIs use only AXMI0/1.dat and AXMH0/1.axf. The source
 * callback borrows its context for this synchronous bounded copy; the shim
 * never retains application memory. A successful arm stages an inactive
 * helper, checks its complete SHA-256 and AXF identity, then publishes a
 * checked, synced intent. It does not launch a helper or invoke stock SAVE. */
struct ax_boot_maintenance_source {
  uint32_t bytes, version;
  uint8_t nonce[16], sha256[32];
  void* context;
  int32_t (*read)(void*, uint32_t, void*, uint32_t);
};
int32_t ax_boot_maintenance_arm(const struct ax_boot_maintenance_source*);
int32_t ax_boot_maintenance_cancel(void);
int32_t ax_boot_maintenance_read(const struct ax_boot_cold_context*, uint32_t, void*, uint32_t);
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
_Static_assert(offsetof(struct ax_boot_api, maintenance_arm) == AX_BOOT_API_V1_3_BYTES,
               "Bootstrap 1.3 prefix");
_Static_assert(offsetof(struct ax_boot_api, shell_module) == AX_BOOT_API_V1_4_BYTES,
               "Bootstrap 1.4 prefix");
_Static_assert(offsetof(struct ax_boot_api, home_input) == AX_BOOT_API_V1_5_BYTES,
               "Bootstrap 1.5 prefix");
_Static_assert(sizeof(struct ax_boot_api) == AX_BOOT_API_V1_6_BYTES, "bootstrap API");
_Static_assert(sizeof(struct ax_boot_cold_context) == AX_BOOT_MAINTENANCE_CONTEXT_BYTES,
               "startup maintenance context");
#endif
#endif
