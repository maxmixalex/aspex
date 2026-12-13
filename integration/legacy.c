#include "stock_profile.h"
#include "ax_native_migration.h"
#include "internal.h"
#include "aspex_boot.h"

static ax_u32 count(void* context) {
  ax_u8* manager = context;
  return manager ? *(ax_u32*)(manager + 0x370) : 0;
}
static struct ax_stock_app* at(void* context, ax_u32 index) {
  ax_u8* manager = context;
  struct ax_stock_app** apps = manager ? *(struct ax_stock_app***)(manager + 0x1c) : 0;
  return apps && index < count(context) ? apps[index] : 0;
}
static ax_status typed_open(void* context, ax_u32 kind, const ax_u16* name, ax_i32* handle) {
  (void)context;
  *handle = -1;
  if (((int (*)(ax_u32, const ax_u16*, ax_i32*, int))AX_STOCK(TYPED_FILE_OPEN))(kind, name, handle,
                                                                                0))
    return *handle >= 0 ? AX_OK : AX_E_IO;
  return (ax_u32)*handle == 0xf030500cu ? AX_E_NOT_FOUND : AX_E_IO;
}
static ax_status typed_remove(void* context, ax_u32 kind, const ax_u16* name) {
  (void)context;
  ax_i32 status = ((ax_i32 (*)(ax_u32, const ax_u16*))AX_STOCK(TYPED_FILE_REMOVE))(kind, name);
  return !status ? AX_OK : (ax_u32)status == 0xf030500cu ? AX_E_NOT_FOUND : AX_E_IO;
}
static ax_status program_source(void* context, struct ax_stock_app* app, const void** data,
                                ax_u32* bytes) {
  (void)context;
  const ax_u16* text = ((const ax_u16* (*)(void*))AX_STOCK(PROGRAM_SOURCE))(app->program);
  ax_u32 units = ((ax_u32 (*)(const ax_u16*))AX_STOCK(UTF16_LENGTH))(text);
  if (units > 0x3fffffffu)
    return AX_E_RANGE;
  *data = text;
  *bytes = units * 2u;
  return AX_OK;
}
static ax_status select_platform(void* context) {
  const ax_u16 name[] = {'A', 's', 'p', 'e', 'x', 0};
  struct ax_stock_app* app =
      ((struct ax_stock_app * (*)(void*, const ax_u16*)) AX_STOCK(APP_FIND))(context, name);
  if (!app || app->meta.type != AX_CATALOG_TYPE || !app->meta.body ||
      app->meta.body->app_id != AX_PLATFORM_APP_ID)
    return AX_E_DIRTY;
  /* Change the selected original App without invoking START. Its class is
   * permanent; old selected App pointers are released by the stock path. */
  ((void (*)(void*, struct ax_stock_app*, ax_u32))AX_STOCK(APP_SELECT))(context, app, 0);
  return AX_OK;
}
static void remove_app(void* context, struct ax_stock_app* app) {
  ((void (*)(void*, struct ax_stock_app*))AX_STOCK(APP_REMOVE))(context, app);
}
ax_status ax_stock_environment_prepare_with(struct ax_service_scope* scope,
                                            ax_native_prepare prepare) {
  if (!prepare)
    return AX_E_ARGUMENT;
  void* manager = ax_catalog_stock_manager();
  if (!manager)
    return AX_E_UNAVAILABLE;
  const struct ax_native_legacy_backend backend = {
      manager, count, at, typed_open, program_source, select_platform, remove_app, typed_remove};
  return prepare(scope, &ax_stock_io, &backend);
}
#if !defined(ASPEX_SPLIT_SHELL)
ax_status ax_stock_environment_prepare(struct ax_service_scope* scope) {
  return ax_stock_environment_prepare_with(scope, ax_native_environment_prepare);
}
#endif
