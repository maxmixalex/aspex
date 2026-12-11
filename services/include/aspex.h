#ifndef ASPEX_NATIVE_CORE_API_H
#define ASPEX_NATIVE_CORE_API_H
/* Integrated Core: synchronous ARM EABI, little-endian, 32-bit pointers.
 * A native build targets one exact original firmware address space. SDK
 * applications negotiate with the supplied API's firmware_revision. */
typedef unsigned int ax_u32;
typedef signed int ax_i32;
typedef unsigned short ax_u16;
typedef unsigned char ax_u8;
typedef struct ax_value ax_value;
typedef ax_i32 ax_status;
#define AX_ABI_MAJOR 1u
#define AX_ABI_MINOR 8u
#define AX_API_V1_3_BYTES 104u
#define AX_API_V1_4_BYTES 112u
#define AX_API_V1_5_BYTES 116u
#define AX_API_V1_6_FILES_BYTES 124u
#define AX_API_V1_6_PATH_BYTES 128u
#define AX_API_V1_6_BYTES 132u
#define AX_API_V1_8_BYTES 136u
#define AX_API_MAGIC 0x31505841u
#define AX_REV19148 19148u
#define AX_REV17818 17818u
#ifndef ASPEX_STOCK_REVISION
#define ASPEX_STOCK_REVISION 19148
#endif
#if ASPEX_STOCK_REVISION == 19148
#define AX_TARGET_REVISION AX_REV19148
#elif ASPEX_STOCK_REVISION == 17818
#define AX_TARGET_REVISION AX_REV17818
#else
#error "Unsupported original firmware revision"
#endif
#define AX_OK 0
#define AX_E_ARGUMENT (-1)
#define AX_E_ABI (-2)
#define AX_E_FIRMWARE (-3)
#define AX_E_CAPABILITY (-4)
#define AX_E_TYPE (-5)
#define AX_E_UNAVAILABLE (-6)
#define AX_E_IO (-7)
#define AX_E_CANCELLED (-8)
#define AX_E_RESOURCE (-9)
#define AX_E_HANDLE (-10)
#define AX_E_BUSY (-11)
#define AX_E_DIRTY (-12)
#define AX_E_RANGE (-13)
#define AX_E_NOT_FOUND (-14)
#define AX_E_EXISTS (-15)
#define AX_E_NOT_DIR (-16)
#define AX_E_READ_ONLY (-17)
#define AX_E_NO_SPACE (-18)
#define AX_CAP_INTEGER 1u
#define AX_CAP_TIME_KEY 2u
#define AX_CAP_NUMERIC_ADD 4u
#define AX_CAP_STOCK_MODAL 8u
#define AX_CAP_FILE_READ 16u
#define AX_CAP_DIRECT_GRAPHICS 32u
#define AX_CAP_DYNAMIC_LOAD 64u /* Core-owned loading; no recursive app API. */
#define AX_CAP_FIXED_FILE_TEST 128u
#define AX_CAP_MEMORY 256u
#define AX_CAP_APP_FILES 512u
#define AX_CAP_MANAGED_GRAPHICS 1024u
#define AX_CAP_NAMED_FILES 2048u
#define AX_CAP_REALLOC 4096u
#define AX_CAP_WORKSPACE_FILES 8192u
#define AX_CAP_FILE_SEEK 16384u
#define AX_CAP_PATH_FILES 32768u
#define AX_CAP_STORAGE_MANAGEMENT 65536u
#define AX_CAP_SYSTEM_SERVICES 131072u
/* Optional exit-only transfer to an empty original Home input line. This bit
 * is supplied by a supporting environment invocation, never inferred from
 * the ABI version. It does not authorize evaluation or variable assignment. */
#define AX_CAP_HOME_INPUT 262144u
/* Service identities are independent of firmware addresses. A provider may
 * be absent even when query_service itself is present. */
#define AX_SERVICE_TEXT 1u
#define AX_SERVICE_GRAPHICS 2u
#define AX_SERVICE_TRANSIENT_FILES 3u
#define AX_SERVICE_SYSTEM_INFORMATION 4u
#define AX_SERVICE_DISPLAY 5u
#define AX_SERVICE_THREADS 6u
#define AX_SERVICE_HARDWARE 7u
#define AX_SERVICE_EXECUTABLE_MEMORY 8u
#define AX_SERVICE_ORIGINAL_OBJECTS 9u
#define AX_SERVICE_EXPERIMENTAL 1u
#define AX_SERVICE_UI_THREAD 2u
#define AX_FILE_READ 1u
#define AX_FILE_WRITE 2u
#define AX_FILE_UPDATE 3u
#define AX_FILE_REPLACE 4u
#define AX_FILE_APPEND 5u
#define AX_FILE_APPEND_READ 6u
#define AX_SEEK_SET 0u
#define AX_SEEK_CUR 1u
#define AX_SEEK_END 2u
#define AX_PATH_READ 1u
#define AX_PATH_WRITE 2u
#define AX_PATH_CREATE 4u
#define AX_PATH_TRUNCATE 8u
#define AX_PATH_EXCLUSIVE 16u
#define AX_PATH_APPEND 32u
#define AX_PATH_DIRECTORY 1u
#define AX_PATH_READ_ONLY 2u
/* FAT long names contain at most 255 UTF-16 units. This UTF-8 buffer
 * accommodates that format limit, including its terminating zero. */
#define AX_PATH_NAME_BYTES 768u
#define AX_FILE_SLOT_MAX 0xFFFFFFFFu
/* Allocation succeeds according to the original OS heap, not a fixed quota. */
#define AX_KEY_NONE 0xFFFFFFFFu
#define AX_KEY_INTERNAL 0xD2u
#define AX_KEY_ON_C 46u
#define AX_KEY_F1 0u
#define AX_KEY_F2 1u
#define AX_KEY_F3 2u
#define AX_KEY_F4 3u
#define AX_KEY_F5 4u
#define AX_KEY_F6 5u
#define AX_KEY_UP 9u
#define AX_KEY_RIGHT 10u
#define AX_KEY_LEFT 14u
#define AX_KEY_DOWN 15u
#define AX_VALUE_REAL 0u
#define AX_VALUE_INTEGER 1u
#define AX_VALUE_STRING 2u
#define AX_VALUE_ERROR 5u
#define AX_RESULT_U32 0u
#define AX_RESULT_OBJECT 1u
#define AX_RESULT_HOME_INPUT 2u

/* All input objects and the original argv[argc] context are borrowed for this
 * invocation. Apps never retain, mutate, cache, dispose or release them. */
struct ax_call {
  ax_u32 argc;
  const ax_value* const* argv;
  const void* context;
};
/* A successful OBJECT is immediately handed to the stock dispatcher by Core:
 * either a fresh count-zero original object or a non-owned stock constant.
 * After receiving an OBJECT, an app must return AX_OK without another failure
 * branch. Never release a count-zero result or raw-free an object pool slot. */
struct ax_result {
  ax_u32 kind;
  union {
    ax_u32 number;
    ax_value* object;
    /* HOME_INPUT: <=30 printable ASCII bytes plus NUL, borrowed until Core
     * copies it after a successful app return. All scopes must then finish
     * before Bootstrap inserts the copy. Check AX_CAP_HOME_INPUT first.
     * Keep the original result in app storage: unavailable/busy/cleanup
     * failure cancels the transfer; existing Home input is never replaced. */
    const char* input;
  } value;
};
/* Preserved ABI 1.1 type/slot; this minimal Core exports it as NULL without
 * FILE_READ or FIXED_FILE_TEST capability. Original slot semantics were:
 * IDs 0 ASPEXFS.hpprgm, 1 ASPEXNO.hpprgm absent, 2 ASPEXTST.dat read,
 * 3 ASPEXTST.dat fixed replacement/read. limit<=64; successful opens close
 * exactly once. Raw signed results are preserved; uncalled operations=-6. */
struct ax_file_sample {
  ax_i32 open_result, read_result, tail_result, close_result;
  ax_i32 write_open_result, write_result, write_close_result;
  ax_u32 count, checksum;
};
struct ax_path_info {
  ax_u32 bytes, attributes;
  ax_u16 modified_date, modified_time; /* FAT packed date/time. */
};
struct ax_directory_entry {
  struct ax_path_info info;
  char name[AX_PATH_NAME_BYTES];
};
/* Exchange-volume paths are absolute UTF-8. The stock OS filesystem is not
 * exposed. Handles share file_read/write/seek/size/close and scope cleanup.
 * All operations reject host ownership; unclean volumes allow recovery
 * reads only until a host repair and clean eject. No operation autoformats. */
struct ax_path_api {
  ax_u32 size;
  ax_i32 (*open)(void*, const char*, ax_u32 flags);
  ax_status (*stat)(void*, const char*, struct ax_path_info*);
  ax_i32 (*dir_open)(void*, const char*);
  ax_i32 (*dir_read)(void*, ax_i32, struct ax_directory_entry*); /* 1 entry, 0 EOF */
  ax_status (*dir_close)(void*, ax_i32);
  ax_status (*mkdir)(void*, const char*);
  ax_status (*unlink)(void*, const char*);
  ax_status (*rename)(void*, const char*, const char*);
};
#define AX_INSTALL_AXF 1u
#define AX_INSTALL_AXRT 2u
#define AX_INSTALL_HPAPP 3u
#define AX_INSTALL_AXAPP 4u
struct ax_install_info {
  ax_u32 kind, app_id, version, file_bytes;
  /* Diagnostic detail retains the loader/Bootstrap result when public status
   * is AX_E_IO/AX_E_TYPE. Success has detail zero. No code is executed. */
  ax_i32 detail;
};
#define AX_STORAGE_UNKNOWN_FREE 0xFFFFFFFFu
/* Original allocator space is independent of free space inside the FAT
 * container. Sizes include the original allocation unit, not physical NAND. */
struct ax_storage_space {
  ax_u32 total_bytes, free_bytes, allocation_unit;
};
struct ax_storage_status {
  /* free_sectors is AX_STORAGE_UNKNOWN_FREE when FAT cannot be inspected. */
  ax_u32 sectors, free_sectors, dirty, host_owned;
};
#define AX_PACKAGE_NAME_BYTES 128u
#define AX_PACKAGE_V1_6_BYTES 172u
/* Description is separate from the original installation receipt so an older
 * ABI 1.6 caller still supplies the same 20-byte receipt. Text is UTF-8 and
 * zero terminated; a long display name is shortened at a character boundary.
 * Requirements describe the package, even when compatibility rejects it. */
struct ax_package_info {
  ax_u32 size;
  struct ax_install_info package;
  ax_u32 minimum_abi, minimum_core, required_capabilities, minimum_bootstrap;
  ax_u32 installed_version;
  char name[AX_PACKAGE_NAME_BYTES];
  /* Optional ABI 1.7 thumbnail, row-major LSB-first monochrome. */
  ax_u32 icon_width, icon_height;
  ax_u8 icon[32];
};
#define AX_INSTALL_CHECKING 1u
#define AX_INSTALL_COPYING 2u
#define AX_INSTALL_COMMITTING 3u
#define AX_INSTALL_CATALOG 4u
#define AX_INSTALL_COMPLETE 5u
/* A borrowed synchronous callback. It may update its UI but must not start
 * another install or change the source/volume. total=0 means an operation
 * without a byte count. No callback or application pointer survives return. */
typedef void (*ax_install_progress)(void*, ax_u32 phase, ax_u32 done, ax_u32 total);
#define AX_STORAGE_V1_BYTES 24u
#define AX_STORAGE_DESCRIPTION_BYTES 28u
#define AX_STORAGE_PROGRESS_BYTES 32u
#define AX_STORAGE_CAPACITY_BYTES 40u
/* Platform operations are synchronous. transfer owns the USB controller and
 * screen until clean host eject or an explicitly confirmed interruption.
 * Callers close every exchange file/directory first. create never reformats
 * existing data. Installation requires an explicit caller/user decision. */
struct ax_storage_api {
  ax_u32 size;
  ax_status (*status)(void*, struct ax_storage_status*);
  ax_status (*create)(void*, ax_u32 sectors);
  ax_status (*transfer)(void*);
  ax_status (*inspect)(void*, const char* absolute_path, struct ax_install_info*);
  ax_status (*install)(void*, const char* absolute_path, struct ax_install_info*);
  ax_status (*describe)(void*, const char* absolute_path, struct ax_package_info*);
  ax_status (*install_progress)(void*, const char* absolute_path, struct ax_install_info*,
                                ax_install_progress, void* progress_context);
  /* ABI 1.7 extensions; check size before using these appended entries.
   * Resize grows a clean volume, preserves its files, and requires all
   * application streams and directory iterators to be closed. */
  ax_status (*resize)(void*, ax_u32 sectors);
  ax_status (*original_space)(void*, struct ax_storage_space*);
};
/* Caller initializes size. On success table and context are borrowed for the
 * current synchronous application invocation only. Each table has its own
 * size/version prefix. Query uses an EXACT service version; no provider or
 * unsupported version returns an error without changing this descriptor.
 * EXPERIMENTAL services require application-specific acceptance; UI_THREAD
 * services may only be called by the original foreground invocation. No
 * descriptor grants an address space, process isolation or background life. */
struct ax_service {
  ax_u32 size, id, version, flags, table_bytes;
  const void* table;
  void* context;
};
struct ax_api {
  ax_u32 magic;
  ax_u16 major, minor;
  ax_u32 size, firmware_revision, capabilities;
  ax_status (*negotiate)(ax_u32, ax_u32, ax_u32, ax_u32);
  ax_u32 (*type)(const ax_value*);
  ax_status (*read_u31)(const ax_value*, ax_u32*);
  ax_u32 (*time_now)(void);   /* firmware units, not calibrated milliseconds */
  ax_u32 (*key_wait)(ax_u32); /* finite 0..30000, D2 internal event possible */
  ax_status (*numeric_add)(const struct ax_call*, struct ax_result*);
  ax_status (*stock_modal)(const struct ax_call*, struct ax_result*);     /* NULL here */
  ax_status (*fixed_file_sample)(ax_u32, ax_u32, struct ax_file_sample*); /* NULL here */
  /* ABI 1.2: borrowed validated G0 only. Do not free or retain surface.
   * Drawing restores the original child-layer field before returning.
   * Shades are logical 0 white..7 black; values >7 draw nothing. Rev19148's
   * current packed LCD mode quantizes to four levels (0/2/4/7 encoded).
   * redraw invokes original UI restoration, not a framebuffer flush. */
  void* (*surface)(void);
  void (*pixel)(void*, ax_i32, ax_i32, ax_u32);
  void (*line)(void*, ax_i32, ax_i32, ax_i32, ax_i32, ax_u32);
  void (*redraw)(void*);
  /* ABI 1.3. Context is borrowed for this one synchronous invocation.
   * File slots map to private app-id names. READ opens existing data;
   * WRITE replaces it. Handles, buffers and surfaces cannot outlive the
   * call. Core cleans up resources on return, including app errors. */
  void* context;
  ax_i32 (*file_open)(void*, ax_u32 slot, ax_u32 mode);
  ax_i32 (*file_read)(void*, ax_i32 handle, void*, ax_u32 count);
  ax_i32 (*file_write)(void*, ax_i32 handle, const void*, ax_u32 count);
  ax_status (*file_close)(void*, ax_i32 handle);
  void* (*mem_alloc)(void*, ax_u32 bytes);
  ax_status (*mem_free)(void*, void*);
  void* (*managed_surface)(void*);
  ax_status (*managed_redraw)(void*);
  /* ABI 1.4. Names are UTF-8 leaves in the app's private namespace.
   * Slots 0..255 preserve ABI 1.3 filenames; all u32 slots are accepted.
   * Counts and allocation sizes are representation-checked, then the
   * original filesystem/allocator decides available resources. */
  ax_i32 (*file_open_named)(void*, const char*, ax_u32 mode);
  void* (*mem_realloc)(void*, void*, ax_u32 bytes);
  /* ABI 1.5 prefix retained for existing binaries. In Aspex 3 / ABI 1.7 this
   * is an alias of file_open_named: /Data/<eight-hex-digit-app-ID>/<leaf>.
   * The namespace follows the stable app ID when its AXF is moved or renamed;
   * it does not create an original App object or require an App workspace.
   * Older Runtime 2.x implementations used original-App workspace blobs.
   * Private means an app-ID namespace, not access control or a process sandbox. */
  ax_i32 (*file_open_workspace)(void*, const char*, ax_u32 mode);
  /* ABI 1.6. Seek returns the new position, size the file length. Negative
   * returns are errors. Positions/counts use the stock signed 31-bit range.
   * Seeking beyond EOF does not allocate; a later write zero-fills the gap.
   * UPDATE opens existing data for reading/writing; REPLACE truncates and
   * opens for both; APPEND and APPEND_READ always write at the current end. */
  ax_i32 (*file_seek)(void*, ax_i32 handle, ax_i32 offset, ax_u32 origin);
  ax_i32 (*file_size)(void*, ax_i32 handle);
  const struct ax_path_api* paths;
  const struct ax_storage_api* storage;
  /* ABI 1.8 append-only service discovery. Check minor, size and capability
   * before reading this field; older compiled AXFs retain the 132-byte prefix. */
  ax_status (*query_service)(void*, ax_u32 id, ax_u32 version, struct ax_service*);
};
typedef ax_status (*ax_app_entry)(const struct ax_api*, const struct ax_call*, struct ax_result*);
#ifdef __arm__
#if defined(__cplusplus)
#define AX_STATIC_ASSERT static_assert
#else
#define AX_STATIC_ASSERT _Static_assert
#endif
AX_STATIC_ASSERT(sizeof(ax_u32) == 4 && sizeof(void*) == 4, "ARM 32-bit ABI");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, fixed_file_sample) == 48, "ABI 1.0 prefix");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, surface) == 52, "ABI 1.1 prefix");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, context) == 68, "ABI 1.2 prefix");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, file_open_named) == AX_API_V1_3_BYTES,
                 "ABI 1.3 prefix");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, file_open_workspace) == AX_API_V1_4_BYTES,
                 "ABI 1.4 service table prefix");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, file_seek) == AX_API_V1_5_BYTES,
                 "ABI 1.5 service table prefix");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, paths) == AX_API_V1_6_FILES_BYTES,
                 "ABI 1.6 random-access prefix");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, query_service) == AX_API_V1_6_BYTES,
                 "ABI 1.6 and 1.7 complete prefix");
AX_STATIC_ASSERT(sizeof(struct ax_api) == AX_API_V1_8_BYTES && sizeof(struct ax_service) == 28,
                 "ABI 1.8 service discovery");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, storage) == AX_API_V1_6_PATH_BYTES,
                 "ABI 1.6 path prefix");
AX_STATIC_ASSERT(sizeof(struct ax_path_info) == 12 && sizeof(struct ax_path_api) == 36,
                 "ABI 1.6 path services");
AX_STATIC_ASSERT(sizeof(struct ax_install_info) == 20 &&
                     __builtin_offsetof(struct ax_storage_api, describe) == AX_STORAGE_V1_BYTES &&
                     __builtin_offsetof(struct ax_storage_api, resize) ==
                         AX_STORAGE_PROGRESS_BYTES &&
                     sizeof(struct ax_storage_api) == AX_STORAGE_CAPACITY_BYTES,
                 "ABI storage prefixes and capacity extensions");
AX_STATIC_ASSERT(sizeof(struct ax_call) == 12 && sizeof(struct ax_result) == 8,
                 "stock call/result");
#undef AX_STATIC_ASSERT
#endif
#endif
