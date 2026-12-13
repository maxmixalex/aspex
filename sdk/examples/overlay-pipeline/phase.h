/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_OVERLAY_PIPELINE_PHASE_H
#define ASPEX_OVERLAY_PIPELINE_PHASE_H
#include "ax_overlay.h"
#define PIPELINE_ABI 1u
struct phase_data {
  ax_u32 size, abi, values;
  ax_i32 minimum, maximum, total;
  char lines[4][32];
};
/* Only caller-owned data crosses the synchronous phase boundary. */
typedef ax_status (*phase_entry)(const struct ax_api*, ax_i32, struct phase_data*);
struct overlay_pipeline {
  struct ax_overlay image;
  struct phase_data data;
};
ax_status overlay_pipeline_run(const struct ax_api*, const char*, struct overlay_pipeline*);
ax_status overlay_pipeline_end(const struct ax_api*, struct overlay_pipeline*);
#endif
