#include "stock_services.h"
#include "stock_memory.h"
#include "stock_storage.h"
#include "stock_profile.h"
#include "lcd19148.h"
#include "system_services.h"
#define CAPS                                                                                       \
  (AX_CAP_INTEGER | AX_CAP_TIME_KEY | AX_CAP_NUMERIC_ADD | AX_CAP_DIRECT_GRAPHICS |                \
   AX_CAP_MEMORY | AX_CAP_APP_FILES | AX_CAP_MANAGED_GRAPHICS | AX_CAP_NAMED_FILES |               \
   AX_CAP_REALLOC | AX_CAP_WORKSPACE_FILES | AX_CAP_FILE_SEEK | AX_CAP_PATH_FILES |                \
   AX_CAP_STORAGE_MANAGEMENT | AX_CAP_SYSTEM_SERVICES)

static ax_status negotiate(ax_u32 major, ax_u32 minor, ax_u32 revision, ax_u32 caps) {
  if (major != AX_ABI_MAJOR || minor > AX_ABI_MINOR)
    return AX_E_ABI;
  if (revision != AX_TARGET_REVISION)
    return AX_E_FIRMWARE;
  if (caps & ~CAPS)
    return AX_E_CAPABILITY;
  /* Immutable ABI anchors; complete input identity is pinned by the image
   * builder. The pixel entry is halfword-aligned, not word-aligned. */
  // NOLINTBEGIN(clang-analyzer-core.FixedAddressDereference)
  if (*(const volatile ax_u32*)AX_STOCK(RESULT_U32_ANCHOR) != AX_STOCK(RESULT_U32_WORD) ||
      *(const volatile ax_u32*)AX_STOCK(NUMERIC_ADD_ANCHOR) != AX_STOCK(NUMERIC_ADD_WORD) ||
      *(const volatile ax_u16*)AX_STOCK(PIXEL_ANCHOR) != AX_STOCK(PIXEL_HALFWORD))
    return AX_E_FIRMWARE;
  // NOLINTEND(clang-analyzer-core.FixedAddressDereference)
  return AX_OK;
}
static ax_u32 type(const ax_value* v) {
  return *(const ax_u8*)v;
}
static ax_status read_u31(const ax_value* v, ax_u32* out) {
  _Alignas(8) ax_u32 pair[2] = {0, 0};
  if (!((int (*)(const void*, ax_u32*, ax_u32))AX_STOCK(READ_U31))(v, pair, 0) || pair[1] ||
      pair[0] > 0x7FFFFFFFu)
    return AX_E_ARGUMENT;
  *out = pair[0];
  return AX_OK;
}
static ax_u32 time_now(void) {
  return ((ax_u32 (*)(void))AX_STOCK(TIME_NOW))();
}
static ax_u32 key_wait(ax_u32 timeout) {
  return timeout <= 30000u ? ((ax_u32 (*)(ax_u32))AX_STOCK(KEY_WAIT))(timeout) : AX_KEY_NONE;
}
static ax_status numeric_add(const struct ax_call* call, struct ax_result* out) {
  if (call->argc != 2)
    return AX_E_ARGUMENT;
  if (type(call->argv[0]) > AX_VALUE_INTEGER || type(call->argv[1]) > AX_VALUE_INTEGER)
    return AX_E_TYPE;
  const void* argv[] = {call->argv[0], call->argv[1], call->context};
  out->kind = AX_RESULT_OBJECT;
  out->value.object = ((ax_value * (*)(const void*, const void**, ax_u32)) AX_STOCK(NUMERIC_ADD))(
      (const void*)AX_STOCK(NUMERIC_ADD_DESCRIPTOR), argv, 2);
  /* Once a stock result exists, hand it off; there is no failure branch. */
  return AX_OK;
}
ax_value* ax_stock_result_u32(ax_u32 value) {
  return ((ax_value * (*)(ax_u32, ax_u32)) AX_STOCK(RESULT_U32))(value, 0);
}
ax_i32 ax_stock_file_open(const ax_u16* name, const char* mode) {
  return ((ax_i32 (*)(const ax_u16*, const char*))AX_STOCK(FILE_OPEN))(name, mode);
}
ax_i32 ax_stock_file_read(ax_i32 handle, void* buffer, ax_u32 count) {
  return ((ax_i32 (*)(ax_i32, void*, ax_u32))AX_STOCK(FILE_READ))(handle, buffer, count);
}
ax_i32 ax_stock_file_write(ax_i32 handle, const void* buffer, ax_u32 count) {
  return ((ax_i32 (*)(ax_i32, const void*, ax_u32))AX_STOCK(FILE_WRITE))(handle, buffer, count);
}
ax_i32 ax_stock_file_close(ax_i32 handle) {
  return ((ax_i32 (*)(ax_i32))AX_STOCK(FILE_CLOSE))(handle);
}
ax_i32 ax_stock_file_seek(ax_i32 handle, ax_i32 offset, ax_u32 origin) {
  return ((ax_i32 (*)(ax_i32, ax_i32, ax_u32))AX_STOCK(FILE_SEEK))(handle, offset, origin);
}
ax_i32 ax_stock_file_size(ax_i32 handle) {
  return ((ax_i32 (*)(ax_i32))AX_STOCK(FILE_SIZE))(handle);
}
ax_i32 ax_stock_file_find_first(struct ax_stock_directory_entry* entry, const char* pattern) {
  return ((ax_i32 (*)(struct ax_stock_directory_entry*, const char*))AX_STOCK(FILE_FIND_FIRST))(
      entry, pattern);
}
ax_i32 ax_stock_file_find_next(ax_i32 handle, struct ax_stock_directory_entry* entry) {
  return ((ax_i32 (*)(ax_i32, struct ax_stock_directory_entry*))AX_STOCK(FILE_FIND_NEXT))(handle,
                                                                                          entry);
}
ax_i32 ax_stock_file_long_name(ax_i32 handle, ax_i32 index, ax_u16* name) {
  return ((ax_i32 (*)(ax_i32, ax_i32, ax_u16*))AX_STOCK(FILE_LONG_NAME))(handle, index, name);
}
_Static_assert(sizeof(struct ax_stock_directory_entry) == 40, "original directory entry layout");
static void* graphics_surface(void) {
  /* Borrow the original G0 slot in the checked Rev 19148 address space. */
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
  ax_u32* surface = *(ax_u32* volatile*)AX_STOCK(G0_POINTER);
  if (!surface || surface[2] != AX_STOCK(G0_WIDTH) || surface[3] != AX_STOCK(G0_HEIGHT) ||
      !surface[4] || surface[9] != AX_STOCK(G0_STRIDE) || surface[11] != AX_STOCK(G0_VTABLE))
    return (void*)0;
  return surface;
}
static void graphics_pixel(void* surface, ax_i32 x, ax_i32 y, ax_u32 color) {
  if (color > 7u)
    return;
  ax_u32 *words = surface, saved = words[6];
  /* Match the original PIXON caller's synchronous borrowed child scope. */
  words[6] = 0;
  ((void (*)(void*, ax_i32, ax_i32, ax_u32))AX_STOCK(PIXEL))(surface, x, y,
                                                             ax_lcd19148_shade(color));
  words[6] = saved;
}
static void graphics_line(void* surface, ax_i32 x1, ax_i32 y1, ax_i32 x2, ax_i32 y2, ax_u32 color) {
  if (color > 7u)
    return;
  ax_u32 *words = surface, saved = words[6];
  words[6] = 0;
  ((void (*)(void*, ax_i32, ax_i32, ax_i32, ax_i32, ax_u32))AX_STOCK(LINE))(
      surface, x1, y1, x2, y2, ax_lcd19148_shade(color));
  words[6] = saved;
}
static void graphics_redraw(void* surface) {
  ((void (*)(void*, ax_u32))AX_STOCK(REDRAW))(surface, 0);
}
ax_status ax_services_display_present(void* context) {
  const struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  if (scope->child_scopes)
    return AX_E_BUSY;
  ax_u32* surface = graphics_surface();
  if (!surface || scope->surface != surface || surface[4] != AX_STOCK(G0_PIXELS))
    return AX_E_UNAVAILABLE;
  /* The original request cancels the old display timer, selects this same
   * backing, transfers it, and schedules the original interval again. Reject
   * disabled/suspended/alternate configurations; never invent a refresh rate.
   * This is a foreground original-service call, not an interrupt callback. */
  // NOLINTBEGIN(clang-analyzer-core.FixedAddressDereference)
  ax_i32 interval = *(const volatile ax_i32*)AX_STOCK(DISPLAY_PERIOD);
  ax_u32 pixels = *(const volatile ax_u32*)AX_STOCK(DISPLAY_PIXELS);
  // NOLINTEND(clang-analyzer-core.FixedAddressDereference)
  if (interval <= 0 || (ax_u32)interval > 65535u || pixels != AX_STOCK(G0_PIXELS))
    return AX_E_UNAVAILABLE;
  ((void (*)(ax_u32, ax_u32))AX_STOCK(DISPLAY_REQUEST))(pixels, (ax_u32)interval);
  return AX_OK;
}
ax_status ax_services_stock_language(void* context, ax_u32* output) {
  if (!output)
    return AX_E_ARGUMENT;
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  if (scope->child_scopes)
    return AX_E_BUSY;
#ifdef ASPEX_EXPERIMENTAL_SERVICES
  /* Exact 19148 original UI manager lifetime and complete image identity are
   * prerequisites. The original getter and UI setters use a 32-bit field. */
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
  const volatile ax_u8* manager = *(const volatile ax_u8* volatile*)AX_STOCK(MANAGER_POINTER);
  if (!manager)
    return AX_E_UNAVAILABLE;
  ax_u32 language = *(const volatile ax_u32*)(manager + AX_STOCK(LANGUAGE_OFFSET));
  if (language < 1u || language > 7u)
    return AX_E_UNAVAILABLE;
  *output = language;
  return AX_OK;
#else
  return AX_E_UNAVAILABLE;
#endif
}
const struct ax_api ax_services = {AX_API_MAGIC,
                                   AX_ABI_MAJOR,
                                   AX_ABI_MINOR,
                                   sizeof(struct ax_api),
                                   AX_TARGET_REVISION,
                                   CAPS,
                                   negotiate,
                                   type,
                                   read_u31,
                                   time_now,
                                   key_wait,
                                   numeric_add,
                                   0,
                                   0,
                                   graphics_surface,
                                   graphics_pixel,
                                   graphics_line,
                                   graphics_redraw,
                                   0,
                                   ax_app_file_open,
                                   ax_app_file_read,
                                   ax_app_file_write,
                                   ax_app_file_close,
                                   ax_app_mem_alloc,
                                   ax_app_mem_free,
                                   ax_app_managed_surface,
                                   ax_app_managed_redraw,
                                   ax_app_file_open_named,
                                   ax_app_mem_realloc,
                                   ax_app_file_open_workspace,
                                   ax_app_file_seek,
                                   ax_app_file_size,
                                   &ax_path_services,
                                   &ax_storage_services,
                                   ax_system_query};
static ax_i32 storage_sync(void) {
  return (ax_i32)ax_stock_storage_sync();
}
static const struct ax_resource_backend stock_backend = {
    ax_stock_allocate,   ax_stock_release,    ax_stock_file_open, ax_stock_file_read,
    ax_stock_file_write, ax_stock_file_close, graphics_surface,   graphics_redraw,
    storage_sync,        ax_stock_file_seek,  ax_stock_file_size};
void ax_services_begin(struct ax_service_scope* scope, ax_u32 app_id, struct ax_api* api) {
  ax_resource_scope_begin(scope, app_id, &stock_backend);
  scope->paths = &ax_exchange_resources;
  *api = ax_services;
  api->context = scope;
}
