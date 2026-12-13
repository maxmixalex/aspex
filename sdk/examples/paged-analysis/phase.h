/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_PAGED_ANALYSIS_PHASE_H
#define ASPEX_PAGED_ANALYSIS_PHASE_H
#include "ax_overlay.h"
#include "aspex_paged.h"
#define ANALYSIS_ABI 1u
#define ANALYSIS_MAX_VALUES 65535u
#define ANALYSIS_LOGICAL_BYTES (128u * 1024u)
struct analysis_data {
  ax_u32 size, abi, values;
  ax_i32 minimum, maximum, total;
  ax_u32 above_mean;
  char lines[5][32];
};
/* Only supervisor-owned callbacks/context and plain results cross phases.
 * Records in the store are signed 16-bit little-endian values, never pointers. */
struct analysis_calls {
  ax_u32 size, abi;
  void* context;
  ax_status (*read)(void*, ax_u32, void*, ax_u32);
  ax_status (*write)(void*, ax_u32, const void*, ax_u32);
  ax_status (*poll)(void*);
};
typedef ax_status (*analysis_entry)(const struct analysis_calls*, const struct ax_api*, ax_i32,
                                    struct analysis_data*);
struct paged_analysis {
  struct ax_overlay image;
  struct axp_store* store;
  struct analysis_data data;
  struct axp_stats stats;
};
ax_status paged_analysis_run(const struct ax_api*, const char*, struct paged_analysis*);
ax_status paged_analysis_end(const struct ax_api*, struct paged_analysis*);
#endif
