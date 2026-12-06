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
#define TOOL_CAPS                                                                                  \
  (AX_CAP_INTEGER | AX_CAP_TIME_KEY | AX_CAP_DIRECT_GRAPHICS | AX_CAP_MEMORY |                     \
   AX_CAP_MANAGED_GRAPHICS | AX_CAP_REALLOC)
enum scenario {
  ORDINARY,
  TOOL_SUCCESS,
  TOOL_CANCEL,
  TOOL_LOAD_FAILURE,
  TOOL_WRONG_ID,
  TOOL_OLD_VERSION,
  TOOL_WRONG_ENTRY,
  TOOL_FILE_CAPABILITY,
  SHELL_CLOSE_FAILURE,
  SHELL_SYNC_FAILURE,
  TOOL_INVOKE_FAILURE,
  TOOL_CLOSE_FAILURE,
  TOOL_SYNC_FAILURE,
  SHELL_CANCEL_PREPARED,
  SHELL_ORPHAN_HANDOFF,
  TOOL_UNLOAD_FAILURE
};
static struct session_fixture {
  struct ax_service_scope *parent, *child;
  const struct ax_shell_ops* operations;
  enum scenario scenario;
  unsigned begins, ends, loaded, unloaded, invoked, shares, syncs, runs, negotiations;
  int load_error, share_error, invoke_error, end_error;
  unsigned live;
} fixture;
static const struct ax_path_api dummy_paths = {0};
static const struct ax_path_backend dummy_backend = {0};
static const struct ax_storage_api dummy_storage = {0};
static ax_i32 dummy_open(void* context, ax_u32 slot, ax_u32 mode) {
  (void)context;
  (void)slot;
  (void)mode;
  assert(0);
  return AX_E_IO;
}
static ax_i32 dummy_named(void* context, const char* path, ax_u32 mode) {
  (void)context;
  (void)path;
  (void)mode;
  assert(0);
  return AX_E_IO;
}
static ax_i32 dummy_read(void* context, ax_i32 handle, void* data, ax_u32 bytes) {
  (void)context;
  (void)handle;
  (void)data;
  (void)bytes;
  assert(0);
  return AX_E_IO;
}
static ax_i32 dummy_write(void* context, ax_i32 handle, const void* data, ax_u32 bytes) {
  (void)context;
  (void)handle;
  (void)data;
  (void)bytes;
  assert(0);
  return AX_E_IO;
}
static ax_i32 dummy_close(void* context, ax_i32 handle) {
  (void)context;
  (void)handle;
  assert(0);
  return AX_E_IO;
}
static ax_i32 dummy_seek(void* context, ax_i32 handle, ax_i32 offset, ax_u32 origin) {
  (void)context;
  (void)handle;
  (void)offset;
  (void)origin;
  assert(0);
  return AX_E_IO;
}
static ax_status negotiate(ax_u32 major, ax_u32 minor, ax_u32 revision, ax_u32 caps) {
  assert(major == AX_ABI_MAJOR && minor == AX_ABI_MINOR && revision == AX_REV19148);
  assert(!(caps & ~TOOL_CAPS));
  ++fixture.negotiations;
  return AX_OK;
}
const struct ax_api ax_services = {.negotiate = negotiate,
                                   .capabilities = TOOL_CAPS | AX_CAP_STORAGE_MANAGEMENT |
                                                   AX_CAP_PATH_FILES | AX_CAP_FILE_READ |
                                                   AX_CAP_APP_FILES | AX_CAP_NAMED_FILES |
                                                   AX_CAP_WORKSPACE_FILES | AX_CAP_FILE_SEEK,
                                   .paths = &dummy_paths,
                                   .storage = &dummy_storage,
                                   .file_open = dummy_open,
                                   .file_open_named = dummy_named,
                                   .file_open_workspace = dummy_named,
                                   .file_read = dummy_read,
                                   .file_write = dummy_write,
                                   .file_close = dummy_close,
                                   .file_seek = dummy_seek,
                                   .file_size = dummy_close};
const struct axl_io ax_stock_io = {0};
ax_status ax_stock_environment_prepare(struct ax_service_scope* scope) {
  assert(scope == fixture.parent && !fixture.live);
  return AX_OK;
}
void ax_services_begin(struct ax_service_scope* scope, ax_u32 id, struct ax_api* api) {
  *scope = (struct ax_service_scope){.app_id = id, .paths = &dummy_backend};
  *api = ax_services;
  api->context = scope;
  if (id == AX_PLATFORM_APP_ID) {
    assert(!fixture.parent && !fixture.child && !fixture.begins);
    fixture.parent = scope;
  } else {
    assert(!fixture.child && fixture.live == 1);
    if (id == AX_MAINTENANCE_APP_ID)
      /* The prepared image survives; the Shell scope and its FAT owner do not. */
      assert(!fixture.parent && fixture.ends == 1 && fixture.syncs == 1 && !fixture.shares);
    else
      assert(id == 7 && fixture.parent);
    fixture.child = scope;
  }
  ++fixture.begins;
}
ax_status ax_services_share_volume(struct ax_service_scope* child,
                                   struct ax_service_scope* parent) {
  assert(parent == fixture.parent && child == fixture.child && fixture.live == 1);
  assert(child->app_id == 7);
  ++fixture.shares;
  return fixture.share_error;
}
ax_status ax_services_end(struct ax_service_scope* scope) {
  ++fixture.ends;
  if (scope == fixture.parent) {
    assert(!fixture.child);
    fixture.parent = NULL;
    return fixture.scenario == SHELL_CLOSE_FAILURE ? AX_E_IO : AX_OK;
  }
  assert(scope == fixture.child && fixture.live == 1);
  fixture.child = NULL;
  if (scope->app_id == AX_MAINTENANCE_APP_ID) {
    assert(!fixture.parent && fixture.syncs == 1);
    return fixture.scenario == TOOL_CLOSE_FAILURE ? AX_E_IO : AX_OK;
  }
  assert(scope->app_id == 7);
  return fixture.end_error;
}
int32_t ax_stock_storage_sync(void) {
  assert(!fixture.parent && !fixture.child);
  ++fixture.syncs;
  return (fixture.scenario == SHELL_SYNC_FAILURE && fixture.syncs == 1) ||
                 (fixture.scenario == TOOL_SYNC_FAILURE && fixture.syncs == 2)
             ? -1
             : 0;
}
int32_t ax_platform_load(void* context, const char* path, const struct ax_api* api,
                         struct axl_image* image) {
  assert(context == fixture.parent && fixture.parent && api == &ax_services);
  assert(!image->allocation && !fixture.live);
  int ordinary = !strcmp(path, "/Apps/Hello.axf");
  assert(ordinary || !strcmp(path, "/Apps/Maintenance.axf"));
  if (fixture.load_error)
    return fixture.load_error;
  image->allocation = malloc(64);
  assert(image->allocation);
  image->h.app_id = ordinary || fixture.scenario == TOOL_WRONG_ID ? 7 : AX_MAINTENANCE_APP_ID;
  image->h.version = fixture.scenario == TOOL_OLD_VERSION ? 0x200ffu : 0x30000u;
  image->h.entry_kind = fixture.scenario == TOOL_WRONG_ENTRY ? AXL_ENTRY_LEGACY : AXL_ENTRY_GUI;
  image->h.caps = fixture.scenario == TOOL_FILE_CAPABILITY ? AX_CAP_PATH_FILES : AX_CAP_MEMORY;
  ++fixture.live;
  ++fixture.loaded;
  /* A loader may own a partial image when a subsequent read fails. */
  return fixture.scenario == TOOL_LOAD_FAILURE ? AXL_E_IO : AXL_OK;
}
static void assert_busy(void) {
  const struct ax_shell_ops* ops = fixture.operations;
  ax_i32 result = 0;
  assert(ops->launch(ops->context, "/Apps/Hello.axf", &result) == AX_E_BUSY);
  assert(ops->prepare_maintenance(ops->context, "/Apps/Maintenance.axf") == AX_E_BUSY);
  assert(ops->migrate(ops->context) == AX_E_BUSY);
}
int32_t axl_invoke(struct axl_image* image, const struct ax_api* api, const struct ax_call* call,
                   struct ax_result* result, struct axl_trace* trace) {
  assert(image->allocation && fixture.live == 1 && !call->argc && !call->argv);
  assert(api->context == fixture.child && !api->storage &&
         !(api->capabilities & AX_CAP_STORAGE_MANAGEMENT));
  ++fixture.invoked;
  *result = (struct ax_result){AX_RESULT_U32, {.number = 42}};
  if (image->h.app_id == AX_MAINTENANCE_APP_ID) {
    assert(!fixture.parent && fixture.ends == 1 && fixture.syncs == 1);
    assert(!fixture.child->paths && !api->paths && api->capabilities == TOOL_CAPS);
    assert(!api->file_open && !api->file_open_named && !api->file_open_workspace &&
           !api->file_read && !api->file_write && !api->file_close && !api->file_seek &&
           !api->file_size);
    unsigned calls = fixture.negotiations;
    assert(api->negotiate(AX_ABI_MAJOR, AX_ABI_MINOR, AX_REV19148, AX_CAP_PATH_FILES) ==
           AX_E_CAPABILITY);
    assert(api->negotiate(AX_ABI_MAJOR, AX_ABI_MINOR, AX_REV19148, AX_CAP_STORAGE_MANAGEMENT) ==
           AX_E_CAPABILITY);
    assert(fixture.negotiations == calls);
    assert(api->negotiate(AX_ABI_MAJOR, AX_ABI_MINOR, AX_REV19148, AX_CAP_MEMORY) == AX_OK);
    assert(fixture.negotiations == calls + 1);
    trace->app_status = fixture.scenario == TOOL_CANCEL ? AX_E_CANCELLED : 0;
    return fixture.scenario == TOOL_INVOKE_FAILURE || fixture.scenario == TOOL_CANCEL ? AXL_E_APP
                                                                                      : AXL_OK;
  }
  assert(fixture.parent && api->paths == &dummy_paths);
  assert_busy();
  trace->app_status = fixture.invoke_error ? -123 : 0;
  return fixture.invoke_error;
}
int32_t axl_unload(const struct axl_io* io, struct axl_image* image) {
  assert(io == &ax_stock_io);
  if (image->allocation) {
    assert(fixture.live == 1 && !fixture.child);
    --fixture.live;
    ++fixture.unloaded;
    free(image->allocation);
  }
  *image = (struct axl_image){0};
  return fixture.scenario == TOOL_UNLOAD_FAILURE ? AXL_E_IO : AXL_OK;
}
static ax_status ordinary_calls(const struct ax_api* api, const struct ax_shell_ops* ops) {
  for (unsigned index = 0; index < 200; ++index) {
    fixture.load_error = index % 11 == 0 ? AXL_E_RESOURCE : 0;
    fixture.share_error = index % 13 == 0 ? AX_E_IO : 0;
    fixture.invoke_error = index % 17 == 0 ? AXL_E_APP : 0;
    fixture.end_error = index % 19 == 0 ? AX_E_IO : 0;
    ax_i32 result = 0;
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
  fixture.load_error = fixture.share_error = fixture.invoke_error = fixture.end_error = 0;
  ax_i32 result = 0;
  unsigned invoked = fixture.invoked, begins = fixture.begins;
  /* A maintenance image cannot bypass the dedicated handoff through launch. */
  assert(ops->launch(ops->context, "/Apps/Maintenance.axf", &result) == AX_E_CAPABILITY);
  assert(fixture.invoked == invoked && fixture.begins == begins && !fixture.live);
  return AX_OK;
}
ax_status ax_shell_run(const struct ax_api* api, const struct ax_shell_ops* ops) {
  assert(api->context == fixture.parent && ops->size == sizeof(*ops));
  assert(ops->migrate && ops->prepare_maintenance && ops->migrate(ops->context) == AX_OK);
  fixture.operations = ops;
  ++fixture.runs;
  if (fixture.scenario == ORDINARY)
    return ordinary_calls(api, ops);
  if (fixture.scenario == SHELL_ORPHAN_HANDOFF)
    return AX_SHELL_MAINTENANCE;
  assert(ops->prepare_maintenance(NULL, "/Apps/Maintenance.axf") == AX_E_ARGUMENT);
  assert(ops->prepare_maintenance(ops->context, NULL) == AX_E_ARGUMENT);
  ax_status status = ops->prepare_maintenance(ops->context, "/Apps/Maintenance.axf");
  if (fixture.scenario >= TOOL_LOAD_FAILURE && fixture.scenario <= TOOL_FILE_CAPABILITY) {
    assert(status == (fixture.scenario == TOOL_LOAD_FAILURE ? AX_E_IO : AX_E_CAPABILITY));
    assert(!fixture.live && fixture.loaded == fixture.unloaded);
    assert(ops->migrate(ops->context) == AX_OK);
    return AX_OK;
  }
  assert(status == AX_OK && fixture.live == 1 && fixture.begins == 1 && !fixture.invoked);
  assert_busy();
  return fixture.scenario == SHELL_CANCEL_PREPARED ? AX_OK : AX_SHELL_MAINTENANCE;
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
  ax_u32 capabilities = boot.capabilities;
  boot.capabilities = 0;
  assert((int32_t)ax_runtime_dispatch(&boot, &request) == AX_E_ABI);
  boot.capabilities = capabilities;
  static const struct {
    enum scenario scenario;
    ax_status status;
    unsigned invoked;
  } cases[] = {{TOOL_SUCCESS, AX_OK, 1},          {TOOL_CANCEL, AX_OK, 1},
               {TOOL_LOAD_FAILURE, AX_OK, 0},     {TOOL_WRONG_ID, AX_OK, 0},
               {TOOL_OLD_VERSION, AX_OK, 0},      {TOOL_WRONG_ENTRY, AX_OK, 0},
               {TOOL_FILE_CAPABILITY, AX_OK, 0},  {SHELL_CLOSE_FAILURE, AX_E_IO, 0},
               {SHELL_SYNC_FAILURE, AX_E_IO, 0},  {TOOL_INVOKE_FAILURE, AX_E_TYPE, 1},
               {TOOL_CLOSE_FAILURE, AX_E_IO, 1},  {TOOL_SYNC_FAILURE, AX_E_IO, 1},
               {SHELL_CANCEL_PREPARED, AX_OK, 0}, {SHELL_ORPHAN_HANDOFF, AX_E_ARGUMENT, 0},
               {TOOL_UNLOAD_FAILURE, AX_E_IO, 1}};
  for (unsigned index = 0; index < sizeof(cases) / sizeof(cases[0]); ++index) {
    fixture = (struct session_fixture){.scenario = cases[index].scenario};
    assert((int32_t)ax_runtime_dispatch(&boot, &request) == cases[index].status);
    assert(fixture.runs == 1 && fixture.invoked == cases[index].invoked);
    assert(fixture.begins == fixture.ends && fixture.begins == 1 + fixture.invoked);
    assert(fixture.syncs == 1 + fixture.invoked && !fixture.shares);
    assert(fixture.loaded == fixture.unloaded && !fixture.live && !fixture.parent &&
           !fixture.child);
  }
  return 0;
}
