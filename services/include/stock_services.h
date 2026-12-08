#ifndef ASPEX_NATIVE_STOCK_SERVICES_H
#define ASPEX_NATIVE_STOCK_SERVICES_H
#include "aspex.h"
#include <stdint.h>

/* Runtime-internal raw helpers. These are never application handles. */
extern const struct ax_api ax_services;
ax_i32 ax_stock_file_open(const ax_u16*, const char*);
ax_i32 ax_stock_file_read(ax_i32, void*, ax_u32);
ax_i32 ax_stock_file_write(ax_i32, const void*, ax_u32);
ax_i32 ax_stock_file_close(ax_i32);
/* Stock seek returns a status and clamps to the existing file length. */
ax_i32 ax_stock_file_seek(ax_i32, ax_i32, ax_u32);
ax_i32 ax_stock_file_size(ax_i32);
struct ax_stock_directory_entry {
  ax_u8 attributes, reserved0[3];
  ax_u32 bytes, reserved1, next_index;
  char short_name[16];
  ax_u32 location[2];
};
ax_i32 ax_stock_file_find_first(struct ax_stock_directory_entry*, const char*);
ax_i32 ax_stock_file_find_next(ax_i32, struct ax_stock_directory_entry*);
ax_i32 ax_stock_file_long_name(ax_i32, ax_i32, ax_u16*);
ax_value* ax_stock_result_u32(ax_u32);

/* All writable service state belongs to a gateway invocation. The Core
 * image stays immutable; no fixed RAM address or writable global is used. */
struct ax_resource_backend {
  void* (*allocate)(ax_u32);
  void (*release)(void*);
  ax_i32 (*open)(const ax_u16*, const char*);
  ax_i32 (*read)(ax_i32, void*, ax_u32);
  ax_i32 (*write)(ax_i32, const void*, ax_u32);
  ax_i32 (*close)(ax_i32);
  void* (*surface)(void);
  void (*redraw)(void*);
  /* Optional internal durability barrier, called after writable closes.
   * It is not part of the public application ABI. Nonzero means I/O error. */
  ax_i32 (*sync)(void);
  ax_i32 (*seek)(ax_i32, ax_i32, ax_u32);
  ax_i32 (*size)(ax_i32);
};
struct ax_scope_file {
  struct ax_scope_file* next;
  ax_i32 raw, token;
  ax_u32 mode;
  char* workspace_name;
  ax_u8* data;
  ax_u32 length, position, capacity;
  ax_status write_error;
  void* external;
};
struct ax_scope_directory {
  struct ax_scope_directory* next;
  void* external;
  ax_i32 token;
};
/* The storage adapter owns the mounted volume; resources.c owns every token
 * and closes streams before releasing that volume. No FatFs type is public. */
struct ax_path_backend {
  ax_status (*open)(void*, const char*, ax_u32, void**);
  ax_i32 (*read)(void*, void*, ax_u32);
  ax_i32 (*write)(void*, const void*, ax_u32);
  ax_i32 (*seek)(void*, ax_i32, ax_u32);
  ax_i32 (*size)(void*);
  ax_status (*close)(void*);
  ax_status (*stat)(void*, const char*, struct ax_path_info*);
  ax_status (*dir_open)(void*, const char*, void**);
  ax_i32 (*dir_read)(void*, struct ax_directory_entry*);
  ax_status (*dir_close)(void*);
  ax_status (*mkdir)(void*, const char*);
  ax_status (*unlink)(void*, const char*);
  ax_status (*rename)(void*, const char*, const char*);
  ax_status (*end)(void*);
};
/* Borrowed App identity and synchronous callbacks; never stored in an App.
 * read returns a borrowed slice that the caller copies before returning. */
struct ax_workspace_backend {
  ax_status (*read)(void*, const char*, const void**, ax_u32*);
  ax_status (*replace)(void*, const char*, const void*, ax_u32);
};
struct ax_scope_block {
  struct ax_scope_block* next;
  ax_u32 bytes;
  unsigned long long alignment;
  ax_u8 data[];
};
struct ax_service_scope {
  ax_u32 magic, app_id, bytes, next_token;
  const struct ax_resource_backend* backend;
  struct ax_scope_file* files;
  struct ax_scope_block* blocks;
  void* surface;
  void* workspace;
  const struct ax_workspace_backend* workspace_backend;
  const struct ax_path_backend* paths;
  void* path_volume;
  /* A child borrows the session mount and monotonic token sequence. */
  struct ax_service_scope* path_parent;
  ax_u32* session_tokens;
  ax_u32 child_scopes;
  struct ax_scope_directory* directories;
  int32_t (*runtime_seal)(uint32_t*);
  /* A consumed file/directory error survives later volume-drain retries. */
  ax_status cleanup_error;
  /* Trusted Runtime snapshot at app entry; zero means no UI preference. */
  ax_u32 ui_language;
#ifdef ASPEX_EXPERIMENTAL_THREADS
  const struct ax_thread_backend* thread_backend;
  void* foreground_thread;
  struct ax_scope_thread* threads;
  struct ax_scope_mutex* mutexes;
  ax_u32 threads_closing;
#endif
};

void ax_resource_scope_begin(struct ax_service_scope*, ax_u32, const struct ax_resource_backend*);
struct ax_service_scope* ax_resource_scope(void*);
/* Internal lifecycle validation; only the threads provider may accept a
 * background caller. Ordinary resource entry points use ax_resource_scope. */
struct ax_service_scope* ax_resource_scope_any(void*);
/* begin makes an invocation-local API copy with its own context. */
void ax_services_begin(struct ax_service_scope*, ax_u32, struct ax_api*);
ax_status ax_services_share_volume(struct ax_service_scope*, struct ax_service_scope*);
/* Read-only first-volume gate. Only exact absence of both containers and all
 * migration/retirement records permits creation; existing bytes require
 * recovery. Raw original-file errors never count as absence. */
ax_status ax_services_volume_creation_check(struct ax_service_scope*);
void ax_services_workspace(struct ax_service_scope*, struct ax_api*, void*,
                           const struct ax_workspace_backend*);
/* end is idempotent; a close error is returned after every cleanup is tried,
 * including when a later volume-end BUSY requires multiple calls.
 * BUSY retains the scope and display. Restore the original UI only after
 * files, directories, the volume owner and application blocks are released. */
ax_status ax_services_end(struct ax_service_scope*);
/* Internal ownership transfer for a child whose AXF still occupies memory.
 * The caller's native frame owns this ticket until the image is unloaded and
 * restoration completes. Both values belong to the original OS / Runtime;
 * neither may refer to app code, app data, its scope or its switched stack. */
struct ax_display_restore {
  void* surface;
  void (*redraw)(void*);
};
ax_status ax_services_end_deferred(struct ax_service_scope*, struct ax_display_restore*);
/* Consume before calling stock UI, once, while the Runtime remains loaded. */
void ax_services_restore_display(struct ax_display_restore*);
ax_i32 ax_app_file_open(void*, ax_u32, ax_u32);
ax_i32 ax_app_file_open_named(void*, const char*, ax_u32);
ax_i32 ax_app_file_open_workspace(void*, const char*, ax_u32);
ax_i32 ax_app_file_read(void*, ax_i32, void*, ax_u32);
ax_i32 ax_app_file_write(void*, ax_i32, const void*, ax_u32);
ax_status ax_app_file_close(void*, ax_i32);
ax_i32 ax_app_transient_open(void*);
ax_i32 ax_app_file_seek(void*, ax_i32, ax_i32, ax_u32);
ax_i32 ax_app_file_size(void*, ax_i32);
extern const struct ax_path_api ax_path_services;
extern const struct ax_path_backend ax_exchange_resources;
struct ax_exchange;
ax_status ax_exchange_scope_volume(struct ax_service_scope*, struct ax_exchange**);
extern const struct ax_storage_api ax_storage_services;
void* ax_app_mem_alloc(void*, ax_u32);
void* ax_app_mem_realloc(void*, void*, ax_u32);
ax_status ax_app_mem_free(void*, void*);
/* Validate a nonempty subspan of this foreground invocation's live managed
 * allocation before a provider publishes executable bytes. No dereference of
 * the candidate pointer and no address-space isolation claim. */
ax_status ax_resource_owned_memory(void*, const void*, ax_u32);
void* ax_app_managed_surface(void*);
ax_status ax_app_managed_redraw(void*);
#endif
