/* Resident-session orchestration with independent failure injection. Original
 * service implementations, ARM calls and stock UI have separate tests. */
#include "internal.h"
#include "aspex_boot.h"
#include "ax_platform.h"
#include "ax_shell.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

uintptr_t ax_runtime_dispatch(const struct ax_boot_api*, const struct ax_boot_request*);
static struct {
  struct ax_service_scope* parent;
  unsigned begins, ends, loaded, unloaded, invoked, shares, syncs, runs;
  int load_error, share_error, invoke_error, end_error;
  unsigned live;
} fixture;
static ax_status negotiate(ax_u32 major, ax_u32 minor, ax_u32 revision, ax_u32 caps) {
  assert(major == AX_ABI_MAJOR && minor == AX_ABI_MINOR && revision == AX_REV19148 && !caps);
  return AX_OK;
}
const struct ax_api ax_services = {.negotiate = negotiate,
                                   .capabilities = AX_CAP_STORAGE_MANAGEMENT | AX_CAP_PATH_FILES};
const struct axl_io ax_stock_io = {0};
ax_status ax_stock_environment_prepare(struct ax_service_scope* scope) {
  assert(scope == fixture.parent && !fixture.live);
  return AX_OK;
}
void ax_services_begin(struct ax_service_scope* scope, ax_u32 id, struct ax_api* api) {
  *scope = (struct ax_service_scope){0};
  scope->app_id = id;
  *api = ax_services;
  api->context = scope;
  if (!fixture.parent) {
    assert(id == AX_PLATFORM_APP_ID);
    fixture.parent = scope;
  } else
    assert(id == 7);
  ++fixture.begins;
}
ax_status ax_services_share_volume(struct ax_service_scope* child,
                                   struct ax_service_scope* parent) {
  assert(parent == fixture.parent && child != parent && fixture.live == 1);
  ++fixture.shares;
  return fixture.share_error;
}
ax_status ax_services_end(struct ax_service_scope* scope) {
  ++fixture.ends;
  if (scope == fixture.parent) {
    assert(!fixture.live);
    fixture.parent = NULL;
    return AX_OK;
  }
  assert(fixture.live == 1 && scope->app_id == 7);
  return fixture.end_error;
}
int32_t ax_stock_storage_sync(void) {
  assert(!fixture.parent && !fixture.live);
  ++fixture.syncs;
  return 0;
}
int32_t ax_platform_load(void* context, const char* path, const struct ax_api* api,
                         struct axl_image* image) {
  assert(context == fixture.parent && api == &ax_services && !strcmp(path, "/Apps/Hello.axf"));
  assert(!image->allocation && !fixture.live);
  if (fixture.load_error)
    return fixture.load_error;
  image->allocation = malloc(64);
  assert(image->allocation);
  image->h.app_id = 7;
  ++fixture.live;
  ++fixture.loaded;
  return AXL_OK;
}
int32_t axl_invoke(struct axl_image* image, const struct ax_api* api, const struct ax_call* call,
                   struct ax_result* result, struct axl_trace* trace) {
  assert(image->allocation && fixture.live == 1 && !call->argc && !call->argv);
  assert(api->context != fixture.parent && !api->storage &&
         !(api->capabilities & AX_CAP_STORAGE_MANAGEMENT));
  ++fixture.invoked;
  trace->app_status = fixture.invoke_error ? -123 : 0;
  *result = (struct ax_result){AX_RESULT_U32, {.number = 42}};
  return fixture.invoke_error;
}
int32_t axl_unload(const struct axl_io* io, struct axl_image* image) {
  assert(io == &ax_stock_io);
  if (image->allocation) {
    assert(fixture.live == 1);
    --fixture.live;
    ++fixture.unloaded;
    free(image->allocation);
  }
  *image = (struct axl_image){0};
  return AXL_OK;
}
ax_status ax_shell_run(const struct ax_api* api, const struct ax_shell_ops* ops) {
  assert(api->context == fixture.parent && ops->size == sizeof(*ops));
  assert(ops->migrate && ops->migrate(ops->context) == AX_OK);
  ++fixture.runs;
  for (unsigned index = 0; index < 200; ++index) {
    fixture.load_error = index % 11 == 0 ? AXL_E_RESOURCE : 0;
    fixture.share_error = index % 13 == 0 ? AX_E_IO : 0;
    fixture.invoke_error = index % 17 == 0 ? AXL_E_APP : 0;
    fixture.end_error = index % 19 == 0 ? AX_E_IO : 0;
    ax_i32 result;
    ax_status status = ops->launch(ops->context, "/Apps/Hello.axf", &result);
    if (fixture.load_error)
      assert(status == AX_E_RESOURCE);
    else if (fixture.share_error)
      assert(status == AX_E_IO);
    else if (fixture.invoke_error)
      assert(status == AX_E_TYPE && result == -123);
    else if (fixture.end_error)
      assert(status == AX_E_IO);
    else
      assert(status == AX_OK && result == 42);
    assert(!fixture.live && fixture.parent == api->context);
    assert(fixture.loaded == fixture.unloaded);
  }
  return AX_OK;
}
int main(void) {
  struct ax_boot_api boot = {.magic = AX_BOOT_MAGIC,
                             .abi_version = AX_BOOT_ABI,
                             .bytes = sizeof(boot),
                             .firmware_revision = AX_REV19148,
                             .capabilities = AX_BOOT_CAP_ENVIRONMENT | AX_BOOT_CAP_RUNTIME_UPDATE};
  struct ax_boot_request request = {.op = AX_BOOT_SHELL};
  assert(ax_runtime_dispatch(&boot, &request) == 0);
  assert(fixture.runs == 1 && fixture.begins == fixture.ends && fixture.syncs == 1);
  request.op = AX_BOOT_COMMAND;
  assert((int32_t)ax_runtime_dispatch(&boot, &request) == AX_E_ARGUMENT && fixture.runs == 1);
  request.op = AX_BOOT_SHELL;
  request.argc = 1;
  assert((int32_t)ax_runtime_dispatch(&boot, &request) == AX_E_ARGUMENT);
  request.argc = 0;
  boot.capabilities = 0;
  assert((int32_t)ax_runtime_dispatch(&boot, &request) == AX_E_ABI);
  return 0;
}
