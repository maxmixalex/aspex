/* SPDX-License-Identifier: MIT. Supervisor owns the store across retired phases. */
#include "phase.h"
#include "import_identity.h"
#include "analyze_identity.h"
struct phase_context {
  const struct ax_api* api;
  struct paged_analysis* owner;
  ax_i32 file;
  ax_u32 chunks;
};
static ax_status read_records(void* context, ax_u32 offset, void* bytes, ax_u32 count) {
  struct phase_context* call = context;
  ax_u32 completed = 0;
  ax_status status = axp_read(call->owner->store, offset, bytes, count, &completed);
  return status ? status : completed == count ? AX_OK : AX_E_IO;
}
static ax_status write_records(void* context, ax_u32 offset, const void* bytes, ax_u32 count) {
  struct phase_context* call = context;
  ax_u32 completed = 0;
  ax_status status = axp_write(call->owner->store, offset, bytes, count, &completed);
  return status ? status : completed == count ? AX_OK : AX_E_IO;
}
static ax_status poll(void* context) {
  struct phase_context* call = context;
  /* The importer reads at most 1 KiB per call and checks every chunk.
   * The analyzer checks before the first and then every eight 512-byte chunks.
   * Short reads only make cancellation checks more frequent. */
  if (call->chunks++ & (call->file >= 0 ? 0u : 7u))
    return AX_OK;
  ax_u32 key = call->api->key_wait(0);
  return key == AX_KEY_F6 || key == AX_KEY_ON_C ? AX_E_CANCELLED : AX_OK;
}
static ax_status call_phase(void* context, uintptr_t entry) {
  struct phase_context* call = context;
  const struct analysis_calls calls = {sizeof(calls), ANALYSIS_ABI,  call,
                                       read_records,  write_records, poll};
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  return ((analysis_entry)entry)(&calls, call->api, call->file, &call->owner->data);
}
ax_status paged_analysis_end(const struct ax_api* api, struct paged_analysis* owner) {
  if (!owner)
    return AX_E_ARGUMENT;
  ax_status status = ax_overlay_unload(api, &owner->image);
  return status ? status : owner->store ? axp_destroy(&owner->store) : AX_OK;
}
static ax_status run_phase(const struct ax_api* api, struct paged_analysis* owner, const char* path,
                           const struct ax_overlay_identity* identity, ax_i32 file) {
  ax_status status = ax_overlay_load(api, path, identity, &owner->image);
  if (!status) {
    struct phase_context context = {api, owner, file, 0};
    status = ax_overlay_invoke(&owner->image, call_phase, &context);
  }
  ax_status cleaned = ax_overlay_unload(api, &owner->image);
  return cleaned ? cleaned : status;
}
ax_status paged_analysis_run(const struct ax_api* api, const char* input,
                             struct paged_analysis* owner) {
  if (!api || !api->paths || !api->paths->open || !api->file_close || !api->key_wait || !input ||
      !owner)
    return AX_E_ARGUMENT;
  if (owner->image.allocation || owner->store)
    return AX_E_BUSY;
  owner->data = (struct analysis_data){.size = sizeof(owner->data), .abi = ANALYSIS_ABI};
  owner->stats = (struct axp_stats){.size = sizeof(owner->stats)};
  const struct axp_config config = {sizeof(config), ANALYSIS_LOGICAL_BYTES, 512u, 2u, 4096u};
  ax_status status = axp_create(api, &config, &owner->store);
  if (status)
    return status; /* Any nonnull closing-only store remains owned for end(). */
  ax_i32 file = api->paths->open(api->context, input, AX_PATH_READ);
  if (file < 0)
    return file;
  status = run_phase(api, owner, "/Resources/PagedAnalysis/import.axrt", &import_identity, file);
  if (api->file_close(api->context, file) != AX_OK)
    status = AX_E_IO;
  if (!status)
    status = run_phase(api, owner, "/Resources/PagedAnalysis/analyze.axrt", &analyze_identity, -1);
  ax_status stats = axp_get_stats(owner->store, &owner->stats);
  return status ? status : stats;
}
