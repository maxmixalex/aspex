/* Exercise management ordering with faulting adapters. Actual App objects and
 * original-OS callbacks are covered by the separate model acceptance run. */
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
  int copy_result;
  int barrier_error;
  uint32_t failing_id, controlled[3], removed[3];
  unsigned controls, removes, syncs, target_syncs, copy_calls, barriers, barrier_fail_at;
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
const struct ax_api ax_services = {.negotiate = negotiate};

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

/* These paths must remain unused in a management-only invocation. */
void* aspex_dispatch(ax_u32 kind, void** argv, ax_u32 count) {
  (void)kind;
  (void)argv;
  (void)count;
  abort();
}
void ax_services_begin(struct ax_service_scope* scope, ax_u32 id, struct ax_api* api) {
  (void)scope;
  (void)id;
  (void)api;
  abort();
}
ax_status ax_services_end(struct ax_service_scope* scope) {
  (void)scope;
  abort();
}
int32_t axl_run(const struct axl_io* io, const struct ax_api* api, uint32_t id,
                const struct ax_call* call, struct ax_result* result, struct axl_trace* trace) {
  (void)io;
  (void)api;
  (void)id;
  (void)call;
  (void)result;
  (void)trace;
  abort();
}
void ax_catalog_return_home(void) {
  abort();
}
ax_status ax_catalog_select_workspace(struct ax_stock_app* app, struct ax_service_scope* scope,
                                      struct ax_api* api) {
  (void)app;
  (void)scope;
  (void)api;
  abort();
}

static int32_t manage_selected(uint32_t operation, uint32_t id, struct ax_stock_app* app) {
  const struct ax_boot_api boot = {.magic = AX_BOOT_MAGIC,
                                   .abi_version = AX_BOOT_ABI,
                                   .bytes = sizeof(boot),
                                   .firmware_revision = AX_REV19148,
                                   .capabilities = AX_BOOT_CAP_WORKSPACE};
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
  /* Bootstrap 1.0 cannot preserve workspace records when loading older
   * Runtime builds. Reject it before any management or user-data mutation. */
  struct ax_boot_api incompatible = {.magic = AX_BOOT_MAGIC,
                                     .abi_version = 0x00010000u,
                                     .bytes = sizeof(incompatible),
                                     .firmware_revision = AX_REV19148,
                                     .capabilities = AX_BOOT_CAP_WORKSPACE};
  const struct ax_boot_request request = {.op = AX_BOOT_APP_MANAGE, .kind = AX_BOOT_REMOVE_ALL_GUI};
  assert((int32_t)ax_runtime_dispatch(&incompatible, &request) == AX_E_ABI);
  incompatible.abi_version = AX_BOOT_ABI;
  incompatible.capabilities = 0;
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
  return 0;
}
