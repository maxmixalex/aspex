/* Resident-session orchestration with independent failure injection. Original
 * service implementations, ARM calls and stock UI have separate tests. */
#include "internal.h"
#include "aspex_boot.h"
#include "ax_platform.h"
#include "ax_diagnostic.h"
#include "ax_shell.h"
#include "system_services.h"
#include "ax_module.h"
#include "ax_exchange.h"
#include "ax_migration_host.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

uintptr_t ax_runtime_dispatch(const struct ax_boot_api*, const struct ax_boot_request*);
#define TOOL_CAPS                                                                                  \
  (AX_CAP_INTEGER | AX_CAP_TIME_KEY | AX_CAP_DIRECT_GRAPHICS | AX_CAP_MEMORY |                     \
   AX_CAP_MANAGED_GRAPHICS | AX_CAP_REALLOC | AX_CAP_SYSTEM_SERVICES)
enum scenario {
  ORDINARY,
  DEFERRED,
  DEFERRED_ORPHAN,
  DEFERRED_ABANDON,
  TOOL_SUCCESS,
  TOOL_CANCEL,
  TOOL_LOAD_FAILURE,
  TOOL_INVOKE_FAILURE,
  TOOL_CLOSE_FAILURE,
  TOOL_SYNC_FAILURE,
  TOOL_UNLOAD_FAILURE,
  TOOL_ARCHIVE_ALLOCATION,
  TOOL_ARCHIVE_FINALIZE,
  TOOL_ARCHIVE_BUSY,
  TOOL_SCOPE_BUSY,
  DIAGNOSTIC_ARM,
  DIAGNOSTIC_ARM_FAILURE,
  DIAGNOSTIC_SCOPE_FAILURE,
  DIAGNOSTIC_SYNC_FAILURE,
  DIAGNOSTIC_CANCEL,
  DIAGNOSTIC_CANCEL_FAILURE,
  DIAGNOSTIC_ORPHAN
};
static struct session_fixture {
  struct ax_service_scope *parent, *child;
  const struct ax_shell_ops* operations;
  enum scenario scenario;
  unsigned begins, ends, loaded, unloaded, invoked, shares, syncs, runs, negotiations;
  int load_error, share_error, invoke_error, end_error;
  unsigned live;
  unsigned arms, cancels;
  unsigned archive_begins, archive_ends, archive_waits;
  int archive_owned;
  unsigned queries;
  unsigned maintenance_queries;
  unsigned cleanup_busy_left, parent_busy_left, cleanup_waits;
  unsigned unload_busy_left, unload_waits, deferred_ends, restored;
  struct ax_service_scope* waiting_scope;
  struct axl_image* waiting_image;
  struct ax_display_restore* pending_restore;
  int text_available;
  unsigned handoff_allocations, handoff_releases, handoff_live;
  int handoff_fail, handoff_inline, shell_active;
  unsigned modules_live, modules_loaded, modules_unloaded;
  ax_u32 expected_language;
  int home_mode, home_capability, home_capture_error, home_parent_error, home_sync_error;
  int home_expected_launch;
  unsigned home_captures;
  char home_text[8], home_copy[8];
  const struct ax_boot_cold_context* cold;
} fixture;
static void fill_bytes(void* memory, unsigned char value, size_t bytes) {
  unsigned char* destination = memory;
  for (size_t i = 0; i < bytes; ++i)
    destination[i] = value;
}
#if defined(ASPEX_SPLIT_SHELL)
/* Model the target's code alignment even when x86 -O1 packs host functions. */
static __attribute__((aligned(4))) ax_status
migration_entry(struct ax_service_scope* scope, const struct axl_io* io,
                const struct ax_native_legacy_backend* stock) {
  (void)scope;
  (void)io;
  (void)stock;
  return AX_OK;
}
const struct ax_migration_host ax_core_migration_host = {.size = sizeof(ax_core_migration_host),
                                                         .abi = AX_MIGRATION_HOST_ABI};
static const struct ax_boot_module_source module_source = {.size = sizeof(module_source),
                                                           .abi_version = AXRT_SHELL_MODULE_ABI};
int32_t ax_module_load(const struct axl_io* io, const struct ax_boot_module_source* source,
                       struct ax_module_image* image) {
  assert(io == &ax_stock_io && source == &module_source && !image->allocation &&
         !fixture.modules_live && !fixture.live);
  image->allocation = malloc(8);
  assert(image->allocation);
  image->entry = (uintptr_t)ax_shell_run;
  /* The fixture models an initialized code extent around a tagged entry. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  image->base = (uint8_t*)((uintptr_t)migration_entry & ~(uintptr_t)1u);
  image->bytes = 8u + 7u;
  image->image_bytes = 8u;
  ++fixture.modules_loaded;
  ++fixture.modules_live;
  return AXL_OK;
}
void ax_module_unload(const struct axl_io* io, struct ax_module_image* image) {
  assert(io == &ax_stock_io && image->allocation && fixture.modules_live == 1 &&
         !fixture.shell_active && !fixture.live);
  free(image->allocation);
  *image = (struct ax_module_image){0};
  --fixture.modules_live;
  ++fixture.modules_unloaded;
}
#endif
void* ax_stock_allocate(ax_mem_u32 bytes) {
  assert(bytes && !fixture.live && fixture.shell_active);
  if (fixture.handoff_fail)
    return NULL;
  void* block = malloc(bytes);
  assert(block);
  ++fixture.handoff_allocations;
  ++fixture.handoff_live;
  return block;
}
void ax_stock_release(void* block) {
  if (!block)
    return;
  assert(!fixture.live && !fixture.shell_active && fixture.handoff_live);
  --fixture.handoff_live;
  ++fixture.handoff_releases;
  free(block);
}
static void assert_busy(void);
const struct ax_text_service ax_scoped_text = {.size = sizeof(ax_scoped_text),
                                               .version = AX_TEXT_VERSION};
ax_status ax_system_query(void* context, ax_u32 id, ax_u32 version, struct ax_service* result) {
  assert(context == fixture.parent && !fixture.child && !fixture.live);
  assert(id == AX_SERVICE_TEXT && version == AX_TEXT_VERSION && result->size == sizeof(*result));
  ++fixture.queries;
  if (!fixture.text_available)
    return AX_E_UNAVAILABLE;
  *result = (struct ax_service){sizeof(*result),
                                id,
                                version,
                                AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD,
                                sizeof(ax_scoped_text),
                                &ax_scoped_text,
                                context};
  return AX_OK;
}
ax_status ax_system_query_maintenance(void* context, ax_u32 id, ax_u32 version,
                                      struct ax_service* result) {
  assert(context == fixture.child && fixture.live && fixture.archive_owned);
  assert(!fixture.parent && id == AX_SERVICE_TEXT && version == AX_TEXT_VERSION && result);
  ++fixture.maintenance_queries;
  return AX_E_UNAVAILABLE;
}
ax_status ax_services_stock_language(void* context, ax_u32* raw_id) {
  assert(context == fixture.parent && !fixture.child && !fixture.live && raw_id);
  *raw_id = 2;
  return AX_OK;
}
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
static ax_u32 wait_key(ax_u32 timeout) {
  if (fixture.waiting_image) {
    assert(timeout == 100 && fixture.live && !fixture.child && fixture.pending_restore);
    assert(fixture.waiting_image->allocation && fixture.pending_restore->surface);
    if (fixture.parent)
      assert_busy();
    ++fixture.unload_waits;
    fixture.waiting_image = NULL;
    return AX_KEY_NONE;
  }
  if (fixture.waiting_scope) {
    assert(timeout == 100);
    if (fixture.waiting_scope == fixture.child)
      assert(fixture.child && fixture.live == 1 && fixture.child->app_id);
    else
      assert(fixture.waiting_scope == fixture.parent && fixture.parent && !fixture.child &&
             !fixture.live);
    if (fixture.parent)
      assert_busy();
    ++fixture.cleanup_waits;
    fixture.waiting_scope = NULL;
    return AX_KEY_NONE;
  }
  assert(timeout == 100 && fixture.child && fixture.live && !fixture.ends &&
         fixture.scenario == TOOL_ARCHIVE_BUSY && fixture.archive_ends == 1);
  assert(fixture.archive_owned && !fixture.pending_restore && !fixture.restored);
  fixture.archive_waits++;
  return AX_KEY_NONE;
}
const struct ax_api ax_services = {.negotiate = negotiate,
                                   .key_wait = wait_key,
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
ax_status ax_stock_environment_prepare_with(struct ax_service_scope* scope,
                                            ax_native_prepare prepare) {
  assert(scope == fixture.parent && !fixture.live && prepare);
#if defined(ASPEX_SPLIT_SHELL)
  const struct ax_shell_ops* ops = fixture.operations;
  assert(prepare == migration_entry && ops);
  assert(ops->migrate_phase(ops->context, prepare) == AX_E_BUSY);
  assert(ops->set_ui_language(ops->context, AX_UI_LANGUAGE_ENGLISH) == AX_E_BUSY);
#endif
  return prepare(scope, &ax_stock_io, NULL);
}
static ax_status call_migrate(const struct ax_shell_ops* ops) {
#if defined(ASPEX_SPLIT_SHELL)
  assert(!ops->migrate && ops->migration_host == &ax_core_migration_host && ops->migrate_phase);
  return ops->migrate_phase(ops->context, migration_entry);
#else
  assert(ops->migrate);
  return ops->migrate(ops->context);
#endif
}
ax_status ax_storage_session(void* context, ax_u32 sectors,
                             const struct ax_storage_presenter* presenter) {
  assert(context == fixture.parent && !fixture.live && presenter &&
         presenter->size == sizeof(*presenter) && presenter->draw && !sectors);
  return AX_E_DIRTY;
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
    if (id == AX_DIAGNOSTIC_APP_ID)
      assert(fixture.cold && !fixture.parent && !fixture.begins && !fixture.ends && !fixture.syncs);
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
  assert(!fixture.waiting_scope);
  assert(!fixture.archive_owned); /* Archive/quiet ownership ends before scope retirement. */
  unsigned* busy = scope == fixture.parent ? &fixture.parent_busy_left : &fixture.cleanup_busy_left;
  if (*busy) {
    --*busy;
    fixture.waiting_scope = scope;
    return AX_E_BUSY;
  }
  ++fixture.ends;
  if (scope == fixture.parent) {
    assert(!fixture.child);
    fixture.parent = NULL;
    return fixture.scenario == DIAGNOSTIC_SCOPE_FAILURE || fixture.home_parent_error ? AX_E_IO
                                                                                     : AX_OK;
  }
  assert(scope == fixture.child && fixture.live == 1);
  fixture.child = NULL;
  if (scope->app_id == AX_DIAGNOSTIC_APP_ID) {
    assert(fixture.cold && !fixture.parent && !fixture.syncs);
    return fixture.scenario == TOOL_CLOSE_FAILURE ? AX_E_IO : AX_OK;
  }
  assert(scope->app_id == 7);
  return fixture.end_error;
}
static void restore_original(void* surface) {
  assert(surface == &fixture && !fixture.live && !fixture.child && !fixture.pending_restore);
  assert(!fixture.archive_owned); /* No restore while a USB callback can still own the scope. */
  assert(!fixture.waiting_scope && !fixture.waiting_image);
  if (fixture.parent)
    assert_busy(); /* Launch stays closed until original reconstruction returns. */
  ++fixture.restored;
}
ax_status ax_services_end_deferred(struct ax_service_scope* scope,
                                   struct ax_display_restore* restore) {
  assert(scope == fixture.child && restore && !restore->surface && !restore->redraw);
  ax_status status = ax_services_end(scope);
  if (status != AX_E_BUSY) {
    assert(!fixture.pending_restore);
    *restore = (struct ax_display_restore){&fixture, restore_original};
    fixture.pending_restore = restore;
    ++fixture.deferred_ends;
  }
  return status;
}
void ax_services_restore_display(struct ax_display_restore* restore) {
  assert(restore);
  if (!restore->surface) {
    assert(!restore->redraw);
    return;
  }
  assert(restore == fixture.pending_restore && restore->redraw == restore_original);
  void* surface = restore->surface;
  void (*callback)(void*) = restore->redraw;
  *restore = (struct ax_display_restore){0};
  fixture.pending_restore = NULL;
  callback(surface);
}
int32_t ax_stock_storage_sync(void) {
  assert(!fixture.parent && !fixture.child);
  ++fixture.syncs;
  return fixture.scenario == DIAGNOSTIC_SYNC_FAILURE || fixture.scenario == TOOL_SYNC_FAILURE ||
                 fixture.home_sync_error
             ? -1
             : 0;
}
int32_t ax_platform_load(void* context, const char* path, const struct ax_api* api,
                         struct axl_image* image) {
  assert(context == fixture.parent && fixture.parent && api == &ax_services);
  assert(!image->allocation && !fixture.live);
  if (fixture.scenario == DEFERRED)
    assert(!fixture.shell_active && !fixture.modules_live &&
           fixture.handoff_live == (fixture.handoff_inline ? 0u : 1u));
  int ordinary = !strcmp(path, "/Apps/Hello.axf");
  int diagnostic = !strcmp(path, "/Apps/Diagnostics.axf");
  assert(ordinary || diagnostic || !strcmp(path, "/Apps/Maintenance.axf"));
  if (fixture.load_error)
    return fixture.load_error;
  image->allocation = malloc(64);
  assert(image->allocation);
  image->h.app_id = ordinary ? 7 : diagnostic ? AX_DIAGNOSTIC_APP_ID : AX_MAINTENANCE_APP_ID;
  image->h.version = 0x30000u;
  image->h.entry_kind = AXL_ENTRY_GUI;
  image->h.caps = AX_CAP_MEMORY;
  ++fixture.live;
  ++fixture.loaded;
  /* A loader may own a partial image when a subsequent read fails. */
  return fixture.scenario == TOOL_LOAD_FAILURE ? AXL_E_IO : AXL_OK;
}
ax_status ax_platform_preview(void* context, const char* path, struct ax_package_info* package) {
  assert(context == fixture.parent && !fixture.child && !fixture.live);
  assert(!strcmp(path, "/Apps/Hello.axf") && package->size == sizeof(*package));
  package->icon_width = 7;
  return AX_OK;
}
ax_status ax_platform_arm_diagnostic(void* context, const char* path,
                                     const struct ax_boot_api* boot) {
  assert(context == fixture.parent && !fixture.child && !fixture.live && boot);
  assert(!strcmp(path, "/Apps/Diagnostics.axf"));
  ++fixture.arms;
  return fixture.scenario == DIAGNOSTIC_ARM_FAILURE ? AX_E_IO : AX_OK;
}
static int32_t cancelled(void) {
  assert(!fixture.parent && !fixture.child && fixture.syncs == 1 && fixture.arms == 1);
  ++fixture.cancels;
  return fixture.scenario == DIAGNOSTIC_CANCEL_FAILURE ? AX_BOOT_E_IO : AX_BOOT_OK;
}
int32_t ax_platform_load_diagnostic(const struct ax_boot_cold_context* cold,
                                    const struct ax_api* api, struct axl_image* image) {
  assert(cold == fixture.cold && api == &ax_services && !fixture.parent && !fixture.child &&
         !fixture.runs && !fixture.live && !image->allocation);
  image->allocation = malloc(64);
  assert(image->allocation);
  image->h.app_id = AX_DIAGNOSTIC_APP_ID;
  image->h.version = cold->helper_version;
  ++fixture.live;
  ++fixture.loaded;
  return fixture.scenario == TOOL_LOAD_FAILURE ? AXL_E_IO : AXL_OK;
}
ax_status ax_platform_archive_context(struct ax_service_scope* scope,
                                      const struct ax_boot_cold_context* cold,
                                      struct ax_diagnostic_context* output) {
  assert(scope == fixture.child && cold == fixture.cold && !fixture.archive_begins);
  ++fixture.archive_begins;
  if (fixture.scenario == TOOL_ARCHIVE_ALLOCATION)
    return AX_E_RESOURCE;
  fixture.archive_owned = 1;
  *output = (struct ax_diagnostic_context){.magic = AX_DIAGNOSTIC_CONTEXT_MAGIC,
                                           .bytes = AX_DIAGNOSTIC_CONTEXT_V1_BYTES,
                                           .format = 1,
                                           .startup = cold,
                                           .context = &fixture};
  return AX_OK;
}
ax_status ax_platform_archive_end(struct ax_diagnostic_context* context) {
  assert(context->startup == fixture.cold && context->context == &fixture && fixture.child &&
         fixture.archive_begins == 1 && !fixture.ends && fixture.archive_owned && fixture.live);
  assert(!fixture.pending_restore && !fixture.restored);
  ++fixture.archive_ends;
  if (fixture.scenario == TOOL_ARCHIVE_BUSY && fixture.archive_ends == 1)
    return AX_E_BUSY;
  fixture.archive_owned = 0;
  *context = (struct ax_diagnostic_context){0};
  return fixture.scenario == TOOL_ARCHIVE_FINALIZE ? AX_E_IO : AX_OK;
}
static void assert_busy(void) {
  const struct ax_shell_ops* ops = fixture.operations;
  ax_i32 result = 0;
  assert(ops->launch(ops->context, "/Apps/Hello.axf", &result) == AX_E_BUSY);
  assert(ops->arm_diagnostic(ops->context, "/Apps/Diagnostics.axf") == AX_E_BUSY);
  assert(call_migrate(ops) == AX_E_BUSY);
  assert(ops->set_ui_language(ops->context, AX_UI_LANGUAGE_ENGLISH) == AX_E_BUSY);
  struct ax_package_info package = {.size = sizeof(package)};
  assert(ops->preview(ops->context, "/Apps/Hello.axf", &package) == AX_E_BUSY);
  const unsigned snapshot = 1;
  assert(ops->defer_launch(ops->context, "/Apps/Hello.axf", &snapshot, sizeof(snapshot)) ==
         AX_E_BUSY);
}
int32_t axl_invoke(struct axl_image* image, const struct ax_api* api, const struct ax_call* call,
                   struct ax_result* result, struct axl_trace* trace) {
  assert(image->allocation && fixture.live == 1 && !call->argc && !call->argv);
  assert(api->context == fixture.child && !api->storage &&
         !(api->capabilities & AX_CAP_STORAGE_MANAGEMENT));
  ++fixture.invoked;
  *result = (struct ax_result){AX_RESULT_U32, {.number = 42}};
  if (fixture.home_mode) {
    assert(!!(api->capabilities & AX_CAP_HOME_INPUT) == fixture.home_capability);
    fixture.home_text[0] = '1';
    fixture.home_text[1] = '/';
    fixture.home_text[2] = '2';
    fixture.home_text[3] = 0;
    *result = (struct ax_result){AX_RESULT_HOME_INPUT, {.input = fixture.home_text}};
  }
  if (image->h.app_id == AX_DIAGNOSTIC_APP_ID) {
    assert(fixture.cold && !fixture.parent && !fixture.ends && !fixture.syncs);
    const struct ax_diagnostic_context* diagnostic = call->context;
    assert(diagnostic && diagnostic->magic == AX_DIAGNOSTIC_CONTEXT_MAGIC &&
           diagnostic->startup == fixture.cold && diagnostic->context == &fixture);
    assert(fixture.child->paths == &dummy_backend && !api->paths && api->capabilities == TOOL_CAPS);
    assert(!api->file_open && !api->file_open_named && !api->file_open_workspace &&
           !api->file_read && !api->file_write && !api->file_close && !api->file_seek &&
           !api->file_size);
    assert(api->query_service == ax_system_query_maintenance);
    struct ax_service service = {.size = sizeof(service)};
    assert(api->query_service(api->context, AX_SERVICE_TEXT, AX_TEXT_VERSION, &service) ==
           AX_E_UNAVAILABLE);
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
  assert(fixture.child->ui_language == fixture.expected_language);
  assert_busy();
  assert(fixture.child->ui_language == fixture.expected_language); /* Immutable during launch. */
  trace->app_status = fixture.invoke_error ? -123 : 0;
  return fixture.invoke_error;
}
int32_t axl_unload(const struct axl_io* io, struct axl_image* image) {
  assert(io == &ax_stock_io);
  assert(!fixture.archive_owned);
  if (image->allocation) {
    assert(fixture.live == 1 && !fixture.child);
    if (fixture.unload_busy_left) {
      --fixture.unload_busy_left;
      fixture.waiting_image = image;
      return AXL_E_BUSY;
    }
    --fixture.live;
    ++fixture.unloaded;
    fixture.home_text[0] = 'X'; /* Returned application memory is no longer usable. */
    free(image->allocation);
  }
  *image = (struct axl_image){0};
  return fixture.scenario == TOOL_UNLOAD_FAILURE ? AXL_E_IO : AXL_OK;
}
static ax_status ordinary_calls(const struct ax_api* api, const struct ax_shell_ops* ops) {
  /* Check the externally observable mapping, including unknown values from
   * an incompatible loader. Failed loads must not create an app scope. */
  static const struct {
    int32_t loader;
    ax_status public;
  } failures[] = {
      {AXL_E_NOFILE, AX_E_NOT_FOUND},
      {AXL_E_NOTFOUND, AX_E_NOT_FOUND},
      {AXL_E_ABI, AX_E_ABI},
      {AXL_E_PLATFORM, AX_E_ABI},
      {AXL_E_REVISION, AX_E_ABI},
      {AXL_E_CAP, AX_E_ABI},
      {AXL_E_RESOURCE, AX_E_RESOURCE},
      {AXL_E_EXHAUSTED, AX_E_RESOURCE},
      {AXL_E_IO, AX_E_IO},
      {AXL_E_BUSY, AX_E_BUSY},
      {AXL_E_FORMAT, AX_E_TYPE},
      {AXL_E_CRC, AX_E_TYPE},
      {AXL_E_RELOC, AX_E_TYPE},
      {AXL_E_ENTRY, AX_E_TYPE},
      {AXL_E_EXISTS, AX_E_TYPE},
      {AXL_E_VERSION, AX_E_TYPE},
      {AXL_E_APP, AX_E_TYPE},
      {AXL_E_RETURN, AX_E_TYPE},
      {AXL_E_DISABLED, AX_E_TYPE},
      {AXL_E_STATE, AX_E_TYPE},
      {AXL_E_CONFLICT, AX_E_TYPE},
      {AXL_E_ARGUMENT, AX_E_TYPE},
      {-19, AX_E_TYPE},
      {-20, AX_E_TYPE},
      {-25, AX_E_TYPE},
      {1, AX_E_TYPE},
      {INT32_MIN, AX_E_TYPE},
      {INT32_MAX, AX_E_TYPE},
  };
  unsigned before_begins = fixture.begins, before_loaded = fixture.loaded;
  for (unsigned index = 0; index < sizeof(failures) / sizeof(failures[0]); ++index) {
    fixture.load_error = failures[index].loader;
    ax_i32 result = 0;
    assert(ops->launch(ops->context, "/Apps/Hello.axf", &result) == failures[index].public);
    assert(!fixture.live && fixture.parent == api->context && !fixture.child);
    assert(fixture.begins == before_begins && fixture.loaded == before_loaded);
  }
  for (unsigned index = 0; index < 200; ++index) {
    fixture.expected_language = index & 1u ? AX_UI_LANGUAGE_ENGLISH : AX_UI_LANGUAGE_CHINESE;
    assert(ops->set_ui_language(ops->context, fixture.expected_language) == AX_OK);
    fixture.load_error = index % 11 == 0 ? AXL_E_RESOURCE : 0;
    fixture.share_error = index % 13 == 0 ? AX_E_IO : 0;
    fixture.invoke_error = index % 17 == 0 ? AXL_E_APP : 0;
    fixture.end_error = index % 19 == 0 ? AX_E_IO : 0;
    fixture.cleanup_busy_left = !fixture.load_error && index % 7 == 0 ? 3 : 0;
    fixture.unload_busy_left = !fixture.load_error && index % 5 == 0 ? 2 : 0;
    unsigned expected_waits = fixture.cleanup_waits + fixture.cleanup_busy_left;
    unsigned expected_unload_waits = fixture.unload_waits + fixture.unload_busy_left;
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
    assert(fixture.cleanup_waits == expected_waits && !fixture.waiting_scope);
    assert(fixture.unload_waits == expected_unload_waits && !fixture.waiting_image);
    assert(fixture.restored == fixture.deferred_ends && !fixture.pending_restore);
  }
  fixture.load_error = fixture.share_error = fixture.invoke_error = fixture.end_error = 0;
  ax_i32 result = 0;
  unsigned invoked = fixture.invoked, begins = fixture.begins;
  /* A maintenance image cannot bypass the dedicated handoff through launch. */
  assert(ops->launch(ops->context, "/Apps/Maintenance.axf", &result) == AX_E_CAPABILITY);
  assert(ops->launch(ops->context, "/Apps/Diagnostics.axf", &result) == AX_E_CAPABILITY);
  assert(fixture.invoked == invoked && fixture.begins == begins && !fixture.live);
  return AX_OK;
}
ax_status ax_exchange_scope_volume(struct ax_service_scope* scope, struct ax_exchange** out) {
  assert(scope == fixture.parent);
  *out = (struct ax_exchange*)scope;
  return AX_OK;
}
ax_status ax_exchange_stock_usage(struct ax_exchange* volume, struct ax_exchange_stock_usage* out) {
  assert(volume == (struct ax_exchange*)fixture.parent);
  *out = (struct ax_exchange_stock_usage){100, 50, 10, 20, 10, 20, 5};
  return AX_OK;
}
ax_status ax_exchange_stock_plan(struct ax_exchange* volume, ax_u32 sectors, int grow,
                                 struct ax_exchange_stock_plan* out) {
  assert(volume == (grow ? (struct ax_exchange*)fixture.parent : NULL));
  assert(sectors == 65536);
  *out = (struct ax_exchange_stock_plan){64, 32, 16, 4};
  return AX_OK;
}
ax_status ax_shell_run(const struct ax_api* api, const struct ax_shell_ops* ops) {
#if defined(ASPEX_SPLIT_SHELL)
  assert(fixture.modules_live == 1);
#endif
  assert(api->context == fixture.parent && ops->size == sizeof(*ops));
  assert(fixture.queries == 1);
  assert(ops->text == (fixture.text_available ? &ax_scoped_text : NULL));
  assert(ops->text_context == (fixture.text_available ? fixture.parent : NULL));
  ax_u32 language = 0;
  assert(ops->stock_language && ops->stock_language(NULL, &language) == AX_E_ARGUMENT);
  assert(ops->stock_language(ops->context, &language) == AX_OK && language == 2);
  assert(ops->set_ui_language &&
         ops->set_ui_language(NULL, AX_UI_LANGUAGE_ENGLISH) == AX_E_ARGUMENT);
  assert(ops->set_ui_language(ops->context, 0) == AX_E_ARGUMENT);
  assert(ops->set_ui_language(ops->context, 7) == AX_E_ARGUMENT);
  fixture.expected_language = fixture.runs & 1u ? AX_UI_LANGUAGE_ENGLISH : AX_UI_LANGUAGE_CHINESE;
  assert(ops->set_ui_language(ops->context, fixture.expected_language) == AX_OK);
  fixture.operations = ops;
  assert(ops->arm_diagnostic && call_migrate(ops) == AX_OK);
#if defined(ASPEX_SPLIT_SHELL)
  assert(ops->migrate_phase(NULL, migration_entry) == AX_E_ARGUMENT);
  assert(ops->migrate_phase(ops->context, NULL) == AX_E_ARGUMENT);
  /* Deliberately invalid entry must be rejected before any indirect call. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  assert(ops->migrate_phase(ops->context, (ax_shell_migration_entry)(uintptr_t)1u) == AX_E_HANDLE);
#endif
  struct ax_package_info preview = {.size = sizeof(preview)};
  assert(ops->preview && ops->preview(NULL, "/Apps/Hello.axf", &preview) == AX_E_ARGUMENT);
  assert(ops->preview(ops->context, "/Apps/Hello.axf", &preview) == AX_OK);
  assert(preview.icon_width == 7);
  struct ax_shell_storage_usage usage = {.size = sizeof(usage)};
  assert(ops->storage_usage && ops->storage_usage(NULL, &usage) == AX_E_ARGUMENT);
  assert(ops->storage_usage(ops->context, &usage) == AX_OK);
  assert(usage.known == 15 && usage.active_bytes == 20 && usage.backup_bytes == 10 &&
         usage.other_bytes == 20 && usage.reserve_bytes == 5);
  struct ax_shell_storage_plan plan = {.size = sizeof(plan)};
  assert(ops->storage_plan && ops->storage_plan(NULL, 65536, 1, &plan) == AX_E_ARGUMENT);
  assert(ops->storage_plan(ops->context, 65536, 1, &plan) == AX_OK);
  assert(plan.known == 15 && plan.requested_sectors == 65536 && plan.allocated_bytes == 64 &&
         plan.additional_bytes == 32 && plan.original_free_after == 16 && plan.reserve_bytes == 4);
  fixture.operations = ops;
  ++fixture.runs;
  if (fixture.home_mode) {
    assert(!fixture.live && !fixture.modules_live == !fixture.modules_loaded);
    if (fixture.runs == 1) {
      unsigned snapshot = 42;
      fixture.shell_active = 1;
      assert(ops->defer_launch(ops->context, "/Apps/Hello.axf", &snapshot, sizeof(snapshot)) ==
             AX_OK);
      fixture.shell_active = 0;
      return AX_SHELL_LAUNCH;
    }
    assert(fixture.runs == 2 && ops->resume_bytes == sizeof(unsigned));
    assert(ops->launch_status == fixture.home_expected_launch);
    return AX_OK;
  }
  if (fixture.scenario == DEFERRED || fixture.scenario == DEFERRED_ORPHAN ||
      fixture.scenario == DEFERRED_ABANDON) {
    fixture.shell_active = 1;
    assert(ops->defer_launch && !fixture.live);
    if (fixture.runs == 1) {
      assert(!ops->resume && !ops->resume_bytes && !fixture.handoff_live);
      if (fixture.scenario == DEFERRED_ORPHAN) {
        fixture.shell_active = 0;
        return AX_SHELL_LAUNCH;
      }
      char path[] = "/Apps/Hello.axf";
      unsigned char snapshot[256];
      for (unsigned i = 0; i < sizeof(snapshot); ++i)
        snapshot[i] = (unsigned char)(i * 7u + 3u);
      /* Exactly 128 combined bytes exercises the inline boundary; the same
       * scenario also retains the unbounded existing dynamic fallback. */
      unsigned bytes = fixture.handoff_inline ? 112u : sizeof(snapshot);
      assert(ops->defer_launch(NULL, path, snapshot, sizeof(snapshot)) == AX_E_ARGUMENT);
      assert(ops->defer_launch(ops->context, path, snapshot, 0) == AX_E_ARGUMENT);
      assert(ops->defer_launch(ops->context, path, snapshot, UINT32_MAX) == AX_E_ARGUMENT);
      fixture.handoff_fail = 1;
      assert(ops->defer_launch(ops->context, path, snapshot, sizeof(snapshot)) == AX_E_RESOURCE);
      assert(!fixture.handoff_live);
      fixture.handoff_fail = 0;
      fixture.handoff_fail = fixture.handoff_inline; /* Small state needs no heap. */
      assert(ops->defer_launch(ops->context, path, snapshot, bytes) == AX_OK);
      assert(ops->defer_launch(ops->context, path, snapshot, bytes) == AX_E_BUSY);
      fixture.handoff_fail = 0;
      /* Destroy bounded source arrays to prove the handoff owns copies. */
      fill_bytes(path, 'X', sizeof(path));
      fill_bytes(snapshot, 0, sizeof(snapshot));
    } else if (fixture.runs == 2) {
      unsigned char expected[256];
      for (unsigned i = 0; i < sizeof(expected); ++i)
        expected[i] = (unsigned char)(i * 7u + 3u);
      unsigned bytes = fixture.handoff_inline ? 112u : sizeof(expected);
      assert(ops->resume_bytes == bytes &&
             fixture.handoff_live == (fixture.handoff_inline ? 0u : 1u));
      assert(!memcmp(ops->resume, expected, bytes));
      assert(ops->launch_status == AX_OK && ops->launch_result == 42);
      unsigned char snapshot[256];
      fill_bytes(snapshot, 0x43, sizeof(snapshot));
      bytes = fixture.handoff_inline ? 111u : sizeof(snapshot);
      assert(ops->defer_launch(ops->context, "/Apps/Hello.axf", snapshot, bytes) == AX_OK);
      assert(fixture.handoff_live == (fixture.handoff_inline ? 0u : 2u));
      /* Preparing the next inline owner cannot overwrite the current borrow. */
      assert(!memcmp(ops->resume, expected, ops->resume_bytes));
      fill_bytes(snapshot, 0, sizeof(snapshot));
      fixture.load_error = AXL_E_RESOURCE;
    } else {
      unsigned char expected[256];
      fill_bytes(expected, 0x43, sizeof(expected));
      unsigned bytes = fixture.handoff_inline ? 111u : sizeof(expected);
      assert(fixture.runs == 3 && fixture.handoff_live == (fixture.handoff_inline ? 0u : 1u));
      assert(ops->resume_bytes == bytes && !memcmp(ops->resume, expected, bytes));
      assert(ops->launch_status == AX_E_RESOURCE && ops->launch_result == 0);
      fixture.shell_active = 0;
      return AX_OK;
    }
    fixture.shell_active = 0;
    return fixture.scenario == DEFERRED_ABANDON ? AX_E_IO : AX_SHELL_LAUNCH;
  }
  if (fixture.scenario >= DIAGNOSTIC_ARM) {
    if (fixture.scenario == DIAGNOSTIC_ORPHAN)
      return AX_SHELL_RESTART;
    assert(ops->arm_diagnostic(NULL, "/Apps/Diagnostics.axf") == AX_E_ARGUMENT);
    assert(ops->arm_diagnostic(ops->context, NULL) == AX_E_ARGUMENT);
    ax_status status = ops->arm_diagnostic(ops->context, "/Apps/Diagnostics.axf");
    if (fixture.scenario == DIAGNOSTIC_ARM_FAILURE) {
      assert(status == AX_E_IO && !fixture.live && !fixture.invoked);
      return AX_OK;
    }
    assert(status == AX_OK && !fixture.live && !fixture.invoked);
    assert_busy();
    return fixture.scenario == DIAGNOSTIC_CANCEL || fixture.scenario == DIAGNOSTIC_CANCEL_FAILURE
               ? AX_OK
               : AX_SHELL_RESTART;
  }
  assert(fixture.scenario == ORDINARY);
  return ordinary_calls(api, ops);
}
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
static int32_t capture_home(void* context, const char* text) {
  assert(context == &fixture && text == fixture.home_text && fixture.live && fixture.child);
  assert(!fixture.shell_active && !fixture.modules_live && !fixture.unloaded);
  ++fixture.home_captures;
  if (fixture.home_capture_error)
    return fixture.home_capture_error;
  for (unsigned i = 0; i < sizeof(fixture.home_copy); ++i) {
    fixture.home_copy[i] = text[i];
    if (!text[i])
      break;
  }
  return AX_OK;
}
#endif
int main(void) {
  struct ax_boot_api boot = {.magic = AX_BOOT_MAGIC,
                             .abi_version = AX_BOOT_ABI,
                             .bytes = offsetof(struct ax_boot_api, home_input),
                             .firmware_revision = AX_REV19148,
                             .capabilities = AX_BOOT_CAP_ENVIRONMENT | AX_BOOT_CAP_RUNTIME_UPDATE};
  struct ax_boot_request request = {.op = AX_BOOT_SHELL};
#if defined(ASPEX_SPLIT_SHELL)
  boot.capabilities |= AX_BOOT_CAP_SHELL_MODULE;
  boot.shell_module = &module_source;
#endif
  fixture.parent_busy_left = 2;
  assert(ax_runtime_dispatch(&boot, &request) == 0);
  assert(fixture.cleanup_waits > 2 && !fixture.parent_busy_left && !fixture.waiting_scope);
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
  /* The old 32-byte ARM prefix remains sufficient for an ordinary Shell.
   * Host pointer width changes offsetof but not this bounded-read contract. */
  fixture = (struct session_fixture){0};
  fixture.text_available = 1;
  boot.bytes = offsetof(struct ax_boot_api, maintenance_arm);
  boot.abi_version = 0x10003u;
#if defined(ASPEX_SPLIT_SHELL)
  assert((int32_t)ax_runtime_dispatch(&boot, &request) == AX_E_ABI && !fixture.runs);
#else
  assert(ax_runtime_dispatch(&boot, &request) == 0 && fixture.runs == 1);
#endif
  boot.bytes = sizeof(boot);
  boot.abi_version = AX_BOOT_ABI;
  for (unsigned variant = 0; variant < 6; ++variant) {
    unsigned scenario = DEFERRED + variant % 3u;
    fixture = (struct session_fixture){.scenario = (enum scenario)scenario,
                                       .handoff_inline = variant >= 3};
    ax_status expected = scenario == DEFERRED_ORPHAN    ? AX_E_ARGUMENT
                         : scenario == DEFERRED_ABANDON ? AX_E_IO
                                                        : AX_OK;
    assert((int32_t)ax_runtime_dispatch(&boot, &request) == expected);
    assert(fixture.runs == (scenario == DEFERRED ? 3u : 1u));
    assert(!fixture.handoff_live && fixture.handoff_allocations == fixture.handoff_releases);
    if (fixture.handoff_inline)
      assert(!fixture.handoff_allocations && !fixture.handoff_releases);
    assert(!fixture.live && fixture.loaded == fixture.unloaded);
    assert(fixture.invoked == (scenario == DEFERRED ? 1u : 0u));
    assert(fixture.begins == fixture.ends && fixture.syncs == 1);
    assert(!fixture.modules_live && fixture.modules_loaded == fixture.modules_unloaded);
#if defined(ASPEX_SPLIT_SHELL)
    assert(fixture.modules_loaded == fixture.runs);
#endif
  }
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
  for (unsigned index = 0; index < 11; ++index) {
    struct ax_boot_home_input home = {sizeof(home), &fixture, capture_home};
    boot.abi_version = AX_BOOT_HOME_INPUT_ABI;
    boot.bytes = sizeof(boot);
    boot.capabilities |= AX_BOOT_CAP_HOME_INPUT;
    boot.home_input = &home;
    fixture = (struct session_fixture){.home_mode = 1,
                                       .home_capability = index < 5,
                                       .cleanup_busy_left = 3,
                                       .parent_busy_left = 2,
                                       .unload_busy_left = 2};
    if (index == 1)
      fixture.home_capture_error = AX_E_BUSY;
    if (index == 2)
      fixture.end_error = AX_E_IO;
    if (index == 3)
      fixture.home_parent_error = 1;
    if (index == 4)
      fixture.home_sync_error = 1;
    if (index == 5)
      boot.abi_version = AX_BOOT_ABI;
    if (index == 6)
      boot.bytes = offsetof(struct ax_boot_api, home_input);
    if (index == 7)
      boot.capabilities &= ~AX_BOOT_CAP_HOME_INPUT;
    if (index == 8)
      boot.home_input = NULL;
    if (index == 9)
      home.bytes = sizeof(home) - 1;
    if (index == 10)
      home.capture = NULL;
    fixture.home_expected_launch = index == 1 ? AX_E_BUSY : index == 2 ? AX_E_IO : AX_E_UNAVAILABLE;
    int32_t expected = index == 0                 ? (int32_t)AX_BOOT_HOME_INPUT_READY
                       : index == 3 || index == 4 ? AX_E_IO
                                                  : AX_OK;
    assert((int32_t)ax_runtime_dispatch(&boot, &request) == expected);
    assert(fixture.home_captures == (index < 5));
    if (index < 5 && index != 1)
      assert(!strcmp(fixture.home_copy, "1/2") && fixture.home_text[0] == 'X');
    assert(fixture.runs == (index == 0 || index == 3 || index == 4 ? 1u : 2u));
    assert(fixture.cleanup_waits == 5 && fixture.unload_waits == 2);
    assert(!fixture.parent && !fixture.child && !fixture.live && !fixture.modules_live);
    assert(!fixture.handoff_live && fixture.handoff_allocations == fixture.handoff_releases);
    assert(fixture.begins == fixture.ends && fixture.syncs == 1);
  }
  boot.home_input = NULL;
  boot.capabilities &= ~AX_BOOT_CAP_HOME_INPUT;
  boot.abi_version = AX_BOOT_ABI;
  boot.bytes = sizeof(boot);
#endif
  boot.maintenance_cancel = cancelled;
  static const struct {
    enum scenario scenario;
    ax_status status;
    unsigned cancelled;
  } stages[] = {{DIAGNOSTIC_ARM, AX_OK, 0},
                {DIAGNOSTIC_ARM_FAILURE, AX_OK, 0},
                {DIAGNOSTIC_SCOPE_FAILURE, AX_E_IO, 1},
                {DIAGNOSTIC_SYNC_FAILURE, AX_E_IO, 1},
                {DIAGNOSTIC_CANCEL, AX_OK, 1},
                {DIAGNOSTIC_CANCEL_FAILURE, AX_E_IO, 1},
                {DIAGNOSTIC_ORPHAN, AX_E_ARGUMENT, 0}};
  for (unsigned index = 0; index < sizeof(stages) / sizeof(stages[0]); ++index) {
    fixture = (struct session_fixture){.scenario = stages[index].scenario};
    assert((int32_t)ax_runtime_dispatch(&boot, &request) == stages[index].status);
    assert(fixture.runs == 1 && !fixture.loaded && !fixture.invoked && !fixture.live);
    assert(fixture.begins == 1 && fixture.ends == 1 && fixture.syncs == 1);
    assert(fixture.cancels == stages[index].cancelled);
  }
  struct ax_boot_cold_context cold = {.magic = AX_BOOT_COLD_CONTEXT_MAGIC,
                                      .bytes = sizeof(cold),
                                      .format = 1,
                                      .origin = AX_BOOT_ORIGIN_PRIMARY_RESTORE,
                                      .mode = AX_BOOT_MAINTENANCE_ARCHIVE_ONLY,
                                      .sequence = 9,
                                      .helper_bytes = 512,
                                      .helper_version = 0x30000u,
                                      .intent_phase = AX_BOOT_MAINTENANCE_ENTERED};
  request = (struct ax_boot_request){.op = AX_BOOT_MAINTENANCE,
                                     .kind = AX_BOOT_MAINTENANCE_ARCHIVE_ONLY,
                                     .appid = AX_BOOT_MAINTENANCE_APP_ID,
                                     .self = &cold};
  fixture = (struct session_fixture){.cold = &cold};
  assert((int32_t)ax_runtime_dispatch(&boot, &request) == AX_E_ABI);
  boot.capabilities |= AX_BOOT_CAP_COLD_MAINTENANCE;
  cold.intent_phase = AX_BOOT_MAINTENANCE_ARMED;
  assert((int32_t)ax_runtime_dispatch(&boot, &request) == AX_E_ARGUMENT);
  cold.intent_phase = AX_BOOT_MAINTENANCE_ENTERED;
  cold.mode = 2;
  assert((int32_t)ax_runtime_dispatch(&boot, &request) == AX_E_ARGUMENT);
  cold.mode = AX_BOOT_MAINTENANCE_ARCHIVE_ONLY;
  assert(!fixture.loaded && !fixture.runs && !fixture.begins);
  static const struct {
    enum scenario scenario;
    ax_status status;
  } cold_cases[] = {{TOOL_SUCCESS, AX_OK},
                    {TOOL_CANCEL, AX_OK},
                    {TOOL_LOAD_FAILURE, AX_E_IO},
                    {TOOL_INVOKE_FAILURE, AX_E_TYPE},
                    {TOOL_CLOSE_FAILURE, AX_E_IO},
                    {TOOL_SYNC_FAILURE, AX_E_IO},
                    {TOOL_UNLOAD_FAILURE, AX_E_IO},
                    {TOOL_ARCHIVE_ALLOCATION, AX_E_RESOURCE},
                    {TOOL_ARCHIVE_FINALIZE, AX_E_IO},
                    {TOOL_ARCHIVE_BUSY, AX_OK},
                    {TOOL_SCOPE_BUSY, AX_OK}};
  for (unsigned index = 0; index < sizeof(cold_cases) / sizeof(cold_cases[0]); ++index) {
    fixture = (struct session_fixture){
        .scenario = cold_cases[index].scenario,
        .cold = &cold,
        .cleanup_busy_left = cold_cases[index].scenario == TOOL_SCOPE_BUSY ? 2u : 0u,
        .unload_busy_left = cold_cases[index].scenario == TOOL_SCOPE_BUSY ? 3u : 0u};
    assert((int32_t)ax_runtime_dispatch(&boot, &request) == cold_cases[index].status);
    unsigned scoped = cold_cases[index].scenario != TOOL_LOAD_FAILURE;
    unsigned invoked = scoped && cold_cases[index].scenario != TOOL_ARCHIVE_ALLOCATION;
    assert(!fixture.runs && !fixture.shares && !fixture.arms && !fixture.cancels);
    assert(fixture.begins == scoped && fixture.ends == scoped && fixture.syncs == scoped);
    unsigned waited = cold_cases[index].scenario == TOOL_ARCHIVE_BUSY;
    assert(fixture.archive_begins == scoped && fixture.archive_ends == invoked + waited);
    assert(fixture.archive_waits == waited);
    assert(fixture.cleanup_waits == (cold_cases[index].scenario == TOOL_SCOPE_BUSY ? 2u : 0u));
    assert(fixture.unload_waits == (cold_cases[index].scenario == TOOL_SCOPE_BUSY ? 3u : 0u));
    assert(fixture.restored == scoped && fixture.deferred_ends == scoped &&
           !fixture.pending_restore);
    assert(fixture.invoked == invoked && fixture.maintenance_queries == invoked && !fixture.live &&
           fixture.loaded == fixture.unloaded);
  }
  return 0;
}
