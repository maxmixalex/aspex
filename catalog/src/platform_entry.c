#include "stock_profile.h"
#include "ax_catalog.h"
#include "aspex_boot.h"
#include "stock_storage.h"

static const uint16_t platform_name[] = {'A', 's', 'p', 'e', 'x', 0};
static const struct {
  uint32_t head[7];
  struct ax_catalog_body body;
} platform_file = {{AX_CATALOG_TYPE, AX_CATALOG_SCHEMA, 0, 0, 4, 0, sizeof(struct ax_catalog_body)},
                   {AX_CATALOG_MAGIC, AX_CATALOG_SCHEMA, sizeof(struct ax_catalog_body),
                    AX_PLATFORM_APP_ID, 0x00030000u, AX_CATALOG_ENABLED, AX_CATALOG_GUI, 0}};

static int typed_open(uint32_t kind, int32_t* handle, int write) {
  return ((int (*)(uint32_t, const uint16_t*, int32_t*, int))AX_STOCK(TYPED_FILE_OPEN))(
      kind, platform_name, handle, write);
}
static int close_file(int32_t handle) {
  return ((int (*)(int32_t))AX_STOCK(FILE_CLOSE))(handle);
}
static int equal(const uint8_t* left, const uint8_t* right, uint32_t bytes) {
  while (bytes--)
    if (*left++ != *right++)
      return 0;
  return 1;
}
static int32_t verify_file(void) {
  int32_t handle = -1;
  if (!typed_open(2, &handle, 0))
    return AX_BOOT_E_IO;
  uint8_t bytes[sizeof(platform_file)], tail;
  int32_t count =
      ((int32_t (*)(int32_t, void*, uint32_t))AX_STOCK(FILE_READ))(handle, bytes, sizeof(bytes));
  int32_t end = count == sizeof(bytes)
                    ? ((int32_t (*)(int32_t, void*, uint32_t))AX_STOCK(FILE_READ))(handle, &tail, 1)
                    : -1;
  int32_t closed = close_file(handle);
  return count == sizeof(bytes) && !end && !closed &&
                 equal(bytes, (const uint8_t*)&platform_file, sizeof(bytes))
             ? AX_BOOT_OK
             : AX_BOOT_E_STATE;
}
int32_t ax_platform_entry_ensure(void) {
  void* manager = ax_catalog_stock_manager();
  if (!manager)
    return AX_BOOT_E_STATE;
  struct ax_stock_app* app = ((struct ax_stock_app * (*)(void*, const uint16_t*))
                                  AX_STOCK(APP_FIND))(manager, platform_name);
  if (app) {
    struct ax_catalog_body* body = ax_catalog_load_body(app);
    return body && body->app_id == AX_PLATFORM_APP_ID ? AX_BOOT_OK : AX_BOOT_E_STATE;
  }
  int32_t handle = -1;
  if (typed_open(2, &handle, 0)) {
    if (close_file(handle) || verify_file())
      return AX_BOOT_E_STATE;
  } else {
    if ((uint32_t)handle != 0xF030500Cu)
      return AX_BOOT_E_IO;
    /* Orphaned Notes or Programs are still user data. A missing Catalog row
     * does not permit replacing another object's companions. */
    for (uint32_t kind = 7; kind <= 8; ++kind) {
      handle = -1;
      if (typed_open(kind, &handle, 0)) {
        close_file(handle);
        return AX_BOOT_E_STATE;
      }
      if ((uint32_t)handle != 0xF030500Cu)
        return AX_BOOT_E_IO;
    }
    handle = -1;
    if (!typed_open(2, &handle, 1))
      return AX_BOOT_E_IO;
    int32_t written = ((int32_t (*)(int32_t, const void*, uint32_t))AX_STOCK(FILE_WRITE))(
        handle, &platform_file, sizeof(platform_file));
    int32_t closed = close_file(handle);
    if (written != sizeof(platform_file) || closed || ax_stock_storage_sync() || verify_file())
      return AX_BOOT_E_IO;
  }
  ((int (*)(const uint16_t*))AX_STOCK(APP_RELOAD))(platform_name);
  app = ((struct ax_stock_app * (*)(void*, const uint16_t*)) AX_STOCK(APP_FIND))(manager,
                                                                                 platform_name);
  struct ax_catalog_body* body = app ? ax_catalog_load_body(app) : 0;
  return body && body->app_id == AX_PLATFORM_APP_ID ? AX_BOOT_OK : AX_BOOT_E_STATE;
}
