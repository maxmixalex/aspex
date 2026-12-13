/* SPDX-License-Identifier: MIT. This supervisor remains loaded across both phases. */
#include "phase.h"
#include "analyze_identity.h"
#include "report_identity.h"
struct phase_context {
  const struct ax_api* api;
  ax_i32 file;
  struct phase_data* data;
};
static ax_status call_phase(void* context, uintptr_t entry) {
  struct phase_context* call = context;
  /* The checked loader publishes the relocated ARM/Thumb address; this
   * supervisor adapter supplies the exact shared phase function signature. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  return ((phase_entry)entry)(call->api, call->file, call->data);
}
ax_status overlay_pipeline_end(const struct ax_api* api, struct overlay_pipeline* pipeline) {
  return pipeline ? ax_overlay_unload(api, &pipeline->image) : AX_E_ARGUMENT;
}
static ax_status run_phase(const struct ax_api* api, struct overlay_pipeline* pipeline,
                           const char* path, const struct ax_overlay_identity* identity,
                           ax_i32 file) {
  ax_status status = ax_overlay_load(api, path, identity, &pipeline->image);
  if (!status) {
    struct phase_context context = {api, file, &pipeline->data};
    status = ax_overlay_invoke(&pipeline->image, call_phase, &context);
  }
  if (pipeline->image.allocation) {
    ax_status cleaned = overlay_pipeline_end(api, pipeline);
    if (cleaned)
      return cleaned; /* Keep cleanup owner; never start another phase. */
  }
  return status;
}
ax_status overlay_pipeline_run(const struct ax_api* api, const char* input,
                               struct overlay_pipeline* pipeline) {
  if (!api || !api->paths || !api->paths->open || !api->file_close || !input || !pipeline)
    return AX_E_ARGUMENT;
  if (pipeline->image.allocation)
    return AX_E_BUSY;
  pipeline->data.size = sizeof(pipeline->data);
  pipeline->data.abi = PIPELINE_ABI;
  pipeline->data.values = 0;
  for (unsigned i = 0; i < 4; ++i)
    pipeline->data.lines[i][0] = 0;
  ax_i32 file = api->paths->open(api->context, input, AX_PATH_READ);
  if (file < 0)
    return file;
  ax_status status =
      run_phase(api, pipeline, "/Resources/Overlays/analyze.axrt", &analyze_identity, file);
  if (api->file_close(api->context, file) != AX_OK)
    status = AX_E_IO;
  if (status)
    return status;
  return run_phase(api, pipeline, "/Resources/Overlays/report.axrt", &report_identity, -1);
}
