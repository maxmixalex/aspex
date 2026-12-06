#ifndef ASPEX_NATIVE_CORE_API_H
#define ASPEX_NATIVE_CORE_API_H
/* Rev19148 integrated Core: synchronous ARM EABI, little-endian, 32-bit
 * pointers. This is a compatibility contract in one address space. */
typedef unsigned int ax_u32;
typedef signed int ax_i32;
typedef unsigned short ax_u16;
typedef unsigned char ax_u8;
typedef struct ax_value ax_value;
typedef ax_i32 ax_status;
#define AX_ABI_MAJOR 1u
#define AX_ABI_MINOR 5u
#define AX_API_V1_4_BYTES 112u
#define AX_API_MAGIC 0x31505841u
#define AX_REV19148 19148u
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
#define AX_FILE_READ 1u
#define AX_FILE_WRITE 2u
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
  /* ABI 1.5. Named blobs owned by the currently activated original App.
   * SAVE copies them; subsequent changes belong to that one workspace.
   * SEND carries them with the App, and DELETE removes that copy's blobs.
   * READ opens an invocation-owned snapshot; WRITE commits on successful
   * close. The existing read/write/close functions operate on these handles.
   * Application-id named files above retain their shared ABI 1.4 namespace.
   * The capability is absent for ASPEX() calls without an App workspace. */
  ax_i32 (*file_open_workspace)(void*, const char*, ax_u32 mode);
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
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, file_open_named) == 104, "ABI 1.3 prefix");
AX_STATIC_ASSERT(__builtin_offsetof(struct ax_api, file_open_workspace) == AX_API_V1_4_BYTES,
                 "ABI 1.4 service table prefix");
AX_STATIC_ASSERT(sizeof(struct ax_api) == 116, "ABI 1.5 service table");
AX_STATIC_ASSERT(sizeof(struct ax_call) == 12 && sizeof(struct ax_result) == 8,
                 "stock call/result");
#undef AX_STATIC_ASSERT
#endif
#endif
