/* Exercise management ordering and activation scope with faulting adapters.
 * Actual App objects and original callbacks are covered by model acceptance. */
#include "internal.h"
#include "aspex_boot.h"
#include "ax_catalog_runtime.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

uintptr_t ax_runtime_dispatch(const struct ax_boot_api*, const struct ax_boot_request*);

static struct fixture_state {
  int enumerating, live, allocations, allocation_failure;
  int enumeration_error, control_error, control_committed, remove_error, sync_one_error;
  int copy_result, find_error;
  int barrier_error;
  uint32_t failing_id, controlled[3], removed[3];
  unsigned controls, removes, syncs, target_syncs, copy_calls, barriers, barrier_fail_at;
  unsigned activation, prepares, selections, runs, cleanups, homes;
  int prepare_error, selection_error;
  struct ax_stock_app* selected_app;
  struct ax_service_scope* scope;
  char order[64];
} state;
static void event(char value) {
  size_t length = strlen(state.order);
  assert(length + 1 < sizeof(state.order));
  state.order[length] = value;
}
int32_t ax_stock_storage_sync(void) {
  assert(!state.enumerating);
  event('b');
  ++state.barriers;
  return !state.barrier_fail_at || state.barriers == state.barrier_fail_at ? state.barrier_error
                                                                           : 0;
}

static ax_status negotiate(ax_u32 major, ax_u32 minor, ax_u32 revision, ax_u32 capabilities) {
  assert(major == AX_ABI_MAJOR && minor == AX_ABI_MINOR && revision == AX_REV19148);
  assert(!capabilities);
  return AX_OK;
}
const struct ax_api ax_services = {.negotiate = negotiate, .capabilities = AX_CAP_WORKSPACE_FILES};

static void* allocate(void* user, uint32_t bytes) {
  assert(!user);
  if (++state.allocations == state.allocation_failure)
    return NULL;
  void* result = malloc(bytes);
  assert(result);
  ++state.live;
  return result;
}
static void release(void* user, void* block) {
  assert(!user && block && state.live > 0 && !state.enumerating);
  --state.live;
  free(block);
}
const struct axl_io ax_stock_io = {.allocate = allocate, .release = release};
int32_t axl_find(const struct axl_io* io, uint32_t id, struct axl_record* record, uint32_t* file) {
  assert(io == &ax_stock_io && id == 10 && record && file);
  return state.find_error;
}

int32_t axl_enumerate(const struct axl_io* io, const struct ax_api* api,
                      axl_catalog_visitor visitor, void* context) {
  assert(io == &ax_stock_io && api == &ax_services);
  state.enumerating = 1;
  int32_t result = 0;
  for (uint32_t index = 0; index < 3 && !result; ++index) {
    struct axl_catalog_entry entry = {0};
    entry.record.app_id = (index + 1) * 10;
    entry.metadata.h.entry_kind = index == 1 ? AXL_ENTRY_LEGACY : AXL_ENTRY_GUI;
    result = visitor(context, &entry);
  }
  state.enumerating = 0;
  return result ? result : state.enumeration_error;
}
int32_t axl_control(const struct axl_io* io, const struct ax_api* api, uint32_t operation,
                    uint32_t id, struct axl_receipt* receipt) {
  assert(io == &ax_stock_io && api == &ax_services && !state.enumerating);
  assert(operation == AXL_REMOVE || operation == AXL_DISABLE);
  assert(state.controls < 3 && id != 20);
  event('c');
  state.controlled[state.controls++] = id;
  *receipt = (struct axl_receipt){0};
  receipt->app_id = id;
  receipt->committed = id == state.failing_id ? state.control_committed : 1;
  return id == state.failing_id ? state.control_error : 0;
}
int32_t ax_catalog_remove(uint32_t id, struct ax_catalog_result* result) {
  assert(!state.enumerating && state.removes < 3);
  event('r');
  state.removed[state.removes++] = id;
  *result = (struct ax_catalog_result){0};
  return state.remove_error;
}
int32_t ax_catalog_remove_copy(struct ax_stock_app* app, uint32_t id,
                               struct ax_catalog_result* result) {
  assert(app && id == 10 && !state.controls && !state.enumerating);
  event('p');
  ++state.copy_calls;
  *result = (struct ax_catalog_result){0};
  return state.copy_result;
}
int32_t ax_catalog_sync_one(const struct axl_io* io, const struct ax_api* api, uint32_t id) {
  assert(io == &ax_stock_io && api == &ax_services && !state.syncs && id == 10);
  event('t');
  ++state.target_syncs;
  return state.sync_one_error;
}
int32_t ax_catalog_sync(const struct axl_io* io, const struct ax_api* api) {
  assert(io == &ax_stock_io && api == &ax_services && !state.enumerating);
  event('s');
  ++state.syncs;
  return 0;
}

int32_t ax_catalog_prepare_launch(const struct axl_io* io, const struct ax_api* api,
                                  struct ax_stock_app* app) {
  assert(state.activation && io == &ax_stock_io && app == state.selected_app);
  assert(!state.scope->workspace && !state.selections && !state.runs);
  event('v');
  ++state.prepares;
  /* Model a valid pending package requiring workspace files. The dispatch
   * must validate it using platform capabilities, before invocation binding. */
  if (!(api->capabilities & AX_CAP_WORKSPACE_FILES))
    return AXL_E_CAP;
  assert(api == &ax_services && !api->context);
  return state.prepare_error;
}
int32_t ax_catalog_export_message(const struct axl_io* io, const struct ax_api* api,
                                  struct ax_stock_app* app, void** output, uint32_t* bytes) {
  (void)io;
  (void)api;
  (void)app;
  (void)output;
  (void)bytes;
  abort();
}
int32_t ax_catalog_receive_distribution(const struct axl_io* io, const struct ax_api* api,
                                        struct ax_stock_app* app, const void* body,
                                        uint32_t bytes) {
  (void)io;
  (void)api;
  (void)app;
  (void)body;
  (void)bytes;
  abort();
}
void* aspex_dispatch(ax_u32 kind, void** argv, ax_u32 count, int32_t (*runtime_seal)(uint32_t*)) {
  (void)kind;
  (void)argv;
  (void)count;
  (void)runtime_seal;
  abort();
}
void ax_services_begin(struct ax_service_scope* scope, ax_u32 id, struct ax_api* api) {
  assert(state.activation && !state.scope && api != &ax_services);
  event('i');
  *scope = (struct ax_service_scope){.app_id = id};
  *api = ax_services;
  api->context = scope;
  api->capabilities &= ~AX_CAP_WORKSPACE_FILES;
  state.scope = scope;
}
ax_status ax_services_end(struct ax_service_scope* scope) {
  assert(state.activation && state.scope == scope && !state.cleanups);
  event('e');
  ++state.cleanups;
  state.scope = NULL;
  return AX_OK;
}
int32_t axl_run(const struct axl_io* io, const struct ax_api* api, uint32_t id,
                const struct ax_call* call, struct ax_result* result, struct axl_trace* trace) {
  assert(state.activation && io == &ax_stock_io && api != &ax_services);
  assert(api->context == state.scope && state.scope->workspace == state.selected_app);
  assert(id == 10 && id == state.scope->app_id && state.selections == 1);
  assert((api->capabilities & AX_CAP_WORKSPACE_FILES) && call && result && trace);
  event('x');
  ++state.runs;
  return AXL_OK;
}
void ax_catalog_return_home(void) {
  assert(state.activation && state.cleanups == 1);
  event('h');
  ++state.homes;
}
ax_status ax_catalog_select_workspace(struct ax_stock_app* app, struct ax_service_scope* scope,
                                      struct ax_api* api) {
  assert(state.activation && state.prepares == 1 && !state.runs);
  assert(scope == state.scope && api->context == scope && app == state.selected_app);
  assert(!(api->capabilities & AX_CAP_WORKSPACE_FILES) && !scope->workspace);
  event('w');
  ++state.selections;
  if (state.selection_error)
    return state.selection_error;
  if (!app || scope->app_id != 10)
    return AX_E_HANDLE;
  scope->workspace = app;
  api->capabilities |= AX_CAP_WORKSPACE_FILES;
  return AX_OK;
}

static int32_t activate(uint32_t id, struct ax_stock_app* app) {
  const struct ax_boot_api boot = {.magic = AX_BOOT_MAGIC,
                                   .abi_version = AX_BOOT_ABI,
                                   .bytes = sizeof(boot),
                                   .firmware_revision = AX_REV19148,
                                   .capabilities =
                                       AX_BOOT_CAP_WORKSPACE | AX_BOOT_CAP_DISTRIBUTION};
  const struct ax_boot_request request = {.op = AX_BOOT_APP_ACTIVATE, .appid = id, .app = app};
  state.activation = 1;
  state.selected_app = app;
  return (int32_t)ax_runtime_dispatch(&boot, &request);
}

static int32_t manage_selected(uint32_t operation, uint32_t id, struct ax_stock_app* app) {
  const struct ax_boot_api boot = {.magic = AX_BOOT_MAGIC,
                                   .abi_version = AX_BOOT_ABI,
                                   .bytes = sizeof(boot),
                                   .firmware_revision = AX_REV19148,
                                   .capabilities =
                                       AX_BOOT_CAP_WORKSPACE | AX_BOOT_CAP_DISTRIBUTION};
  const struct ax_boot_request request = {
      .op = AX_BOOT_APP_MANAGE, .kind = operation, .appid = id, .app = app};
  int32_t result = (int32_t)ax_runtime_dispatch(&boot, &request);
  assert(!state.live && !state.enumerating);
  return result;
}
static int32_t manage(uint32_t operation, uint32_t id) {
  return manage_selected(operation, id, NULL);
}
static void reset(void) {
  assert(!state.live);
  state = (struct fixture_state){0};
}
int main(void) {
  /* Older Bootstrap revisions cannot preserve incoming distribution records.
   * Reject them before any management or user-data mutation. */
  struct ax_boot_api incompatible = {.magic = AX_BOOT_MAGIC,
                                     .abi_version = 0x00010001u,
                                     .bytes = sizeof(incompatible),
                                     .firmware_revision = AX_REV19148,
                                     .capabilities =
                                         AX_BOOT_CAP_WORKSPACE | AX_BOOT_CAP_DISTRIBUTION};
  const struct ax_boot_request request = {.op = AX_BOOT_APP_MANAGE, .kind = AX_BOOT_REMOVE_ALL_GUI};
  assert((int32_t)ax_runtime_dispatch(&incompatible, &request) == AX_E_ABI);
  incompatible.abi_version = AX_BOOT_ABI;
  incompatible.capabilities = AX_BOOT_CAP_WORKSPACE;
  assert((int32_t)ax_runtime_dispatch(&incompatible, &request) == AX_E_ABI);
  assert(!state.controls && !state.removes && !state.syncs && !state.barriers);
  reset();
  assert(manage(AX_BOOT_REMOVE_ALL_GUI, 0) == AXL_OK);
  assert(state.controls == 2 && state.controlled[0] == 10 && state.controlled[1] == 30);
  assert(state.removes == 2 && state.removed[0] == 10 && state.removed[1] == 30);
  assert(state.syncs == 1);
  assert(state.barriers == 3 && !strcmp(state.order, "crbcrbsb"));

  reset();
  state.allocation_failure = 2;
  assert(manage(AX_BOOT_REMOVE_ALL_GUI, 0) == AXL_E_RESOURCE);
  assert(!state.controls && !state.removes && !state.syncs);
  assert(!state.barriers);

  reset();
  state.enumeration_error = AXL_E_CRC;
  assert(manage(AX_BOOT_REMOVE_ALL_GUI, 0) == AXL_E_CRC);
  assert(!state.controls && !state.removes && !state.syncs);
  assert(!state.barriers);

  reset();
  state.failing_id = 30;
  state.control_error = AXL_E_IO;
  state.control_committed = 1;
  assert(manage(AX_BOOT_REMOVE_ALL_GUI, 0) == AXL_E_IO);
  assert(state.controls == 2 && state.removes == 2 && !state.syncs);
  assert(state.barriers == 2 && !strcmp(state.order, "crbcrb"));

  reset();
  state.failing_id = 10;
  state.control_error = AXL_E_IO;
  assert(manage(AX_BOOT_REMOVE_ALL_GUI, 0) == AXL_E_IO);
  assert(state.controls == 1 && !state.removes && !state.syncs);
  assert(!state.barriers);

  reset();
  state.remove_error = AX_CATALOG_IO;
  assert(manage(AX_BOOT_REMOVE_ALL_GUI, 0) == AXL_E_IO);
  assert(state.controls == 1 && state.removes == 1 && !state.syncs);
  assert(state.barriers == 1 && !strcmp(state.order, "crb"));

  reset();
  assert(manage(AXL_DISABLE, 10) == AXL_OK);
  assert(state.target_syncs == 1 && state.syncs == 1);
  assert(state.barriers == 1 && !strcmp(state.order, "ctsb"));

  reset();
  state.failing_id = 10;
  state.control_error = AXL_E_IO;
  state.control_committed = 1;
  assert(manage(AXL_DISABLE, 10) == AXL_E_IO);
  assert(state.target_syncs == 1 && state.syncs == 1);
  assert(state.barriers == 1 && !strcmp(state.order, "ctsb"));

  reset();
  state.sync_one_error = AX_CATALOG_IO;
  assert(manage(AXL_DISABLE, 10) == AXL_E_IO);
  assert(state.target_syncs == 1 && !state.syncs);
  assert(state.barriers == 1 && !strcmp(state.order, "ctb"));

  struct ax_stock_app selected = {0};
  reset();
  assert(manage_selected(AXL_REMOVE, 10, &selected) == AXL_OK);
  assert(state.copy_calls == 1 && !state.controls && !state.syncs && !state.target_syncs);
  assert(state.barriers == 1 && !strcmp(state.order, "pb"));

  reset();
  state.copy_result = AX_CATALOG_LAST_COPY;
  assert(manage_selected(AXL_REMOVE, 10, &selected) == AXL_OK);
  assert(state.copy_calls == 1 && state.controls == 1);
  assert(state.target_syncs == 1 && state.syncs == 1);
  assert(state.barriers == 1 && !strcmp(state.order, "pctsb"));

  reset();
  state.copy_result = AX_CATALOG_LAST_COPY;
  state.find_error = AXL_E_NOTFOUND;
  assert(manage_selected(AXL_REMOVE, 10, &selected) == AXL_OK);
  assert(!state.controls && state.removes == 1 && state.barriers == 1);
  assert(!strcmp(state.order, "prb"));

  reset();
  state.copy_result = AX_CATALOG_LAST_COPY;
  state.find_error = AXL_E_CRC;
  assert(manage_selected(AXL_REMOVE, 10, &selected) == AXL_E_CRC);
  assert(!state.controls && !state.removes && !state.barriers);

  reset();
  state.copy_result = AX_CATALOG_IO;
  assert(manage_selected(AXL_REMOVE, 10, &selected) == AX_CATALOG_IO);
  assert(state.copy_calls == 1 && !state.controls && !state.syncs);
  assert(state.barriers == 1 && !strcmp(state.order, "pb"));

  reset();
  assert(manage(AXL_REMOVE, 10) == AXL_OK);
  assert(!state.copy_calls && state.controls == 1 && state.target_syncs == 1 && state.syncs == 1);
  assert(state.barriers == 1 && !strcmp(state.order, "ctsb"));

  reset();
  state.barrier_error = -777;
  assert(manage(AXL_DISABLE, 10) == AXL_E_IO);
  assert(state.barriers == 1 && !strcmp(state.order, "ctsb"));

  reset();
  state.barrier_error = -777;
  state.barrier_fail_at = 1;
  assert(manage(AX_BOOT_REMOVE_ALL_GUI, 0) == AXL_E_IO);
  assert(state.controls == 1 && state.removes == 1 && state.barriers == 1);
  assert(!strcmp(state.order, "crb"));

  reset();
  state.barrier_error = -777;
  assert(manage_selected(AXL_REMOVE, 10, &selected) == AXL_E_IO);
  assert(!state.controls && state.barriers == 1 && !strcmp(state.order, "pb"));

  reset();
  state.failing_id = 10;
  state.control_error = AXL_E_CRC;
  state.control_committed = 1;
  state.barrier_error = -777;
  assert(manage(AXL_DISABLE, 10) == AXL_E_CRC);
  assert(state.barriers == 1 && !strcmp(state.order, "ctsb"));

  reset();
  assert(activate(10, &selected) == AXL_OK);
  assert(state.prepares == 1 && state.selections == 1 && state.runs == 1);
  assert(state.cleanups == 1 && state.homes == 1 && !strcmp(state.order, "ivwxeh"));

  reset();
  state.prepare_error = AXL_E_IO;
  assert(activate(10, &selected) == AXL_E_IO);
  assert(state.prepares == 1 && !state.selections && !state.runs);
  assert(state.cleanups == 1 && state.homes == 1 && !strcmp(state.order, "iveh"));

  reset();
  state.selection_error = AX_E_HANDLE;
  assert(activate(10, &selected) == AX_E_HANDLE);
  assert(state.prepares == 1 && state.selections == 1 && !state.runs);
  assert(state.cleanups == 1 && state.homes == 1 && !strcmp(state.order, "ivweh"));

  reset();
  assert(activate(11, &selected) == AX_E_HANDLE);
  assert(state.selections == 1 && !state.runs && state.cleanups == 1 && state.homes == 1);

  reset();
  assert(activate(10, NULL) == AX_E_HANDLE);
  assert(state.selections == 1 && !state.runs && state.cleanups == 1 && state.homes == 1);
  return 0;
}
