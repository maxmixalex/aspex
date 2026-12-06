#ifndef ASPEX_NATIVE_STOCK_SERVICES_H
#define ASPEX_NATIVE_STOCK_SERVICES_H
#include "aspex.h"

/* Runtime-internal raw helpers. These are never application handles. */
extern const struct ax_api ax_services;
ax_i32 ax_stock_file_open(const ax_u16*, const char*);
ax_i32 ax_stock_file_read(ax_i32, void*, ax_u32);
ax_i32 ax_stock_file_write(ax_i32, const void*, ax_u32);
ax_i32 ax_stock_file_close(ax_i32);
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
};
struct ax_scope_file {
  struct ax_scope_file* next;
  ax_i32 raw, token;
  ax_u32 mode;
  char* workspace_name;
  ax_u8* data;
  ax_u32 length, position, capacity;
  ax_status write_error;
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
};

void ax_resource_scope_begin(struct ax_service_scope*, ax_u32, const struct ax_resource_backend*);
/* begin makes an invocation-local API copy with its own context. */
void ax_services_begin(struct ax_service_scope*, ax_u32, struct ax_api*);
void ax_services_workspace(struct ax_service_scope*, struct ax_api*, void*,
                           const struct ax_workspace_backend*);
/* end is idempotent; a close error is returned after every cleanup is tried. */
ax_status ax_services_end(struct ax_service_scope*);
ax_i32 ax_app_file_open(void*, ax_u32, ax_u32);
ax_i32 ax_app_file_open_named(void*, const char*, ax_u32);
ax_i32 ax_app_file_open_workspace(void*, const char*, ax_u32);
ax_i32 ax_app_file_read(void*, ax_i32, void*, ax_u32);
ax_i32 ax_app_file_write(void*, ax_i32, const void*, ax_u32);
ax_status ax_app_file_close(void*, ax_i32);
void* ax_app_mem_alloc(void*, ax_u32);
void* ax_app_mem_realloc(void*, void*, ax_u32);
ax_status ax_app_mem_free(void*, void*);
void* ax_app_managed_surface(void*);
ax_status ax_app_managed_redraw(void*);
#endif
