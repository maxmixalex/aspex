/* SPDX-License-Identifier: MIT. Optional memory-only dynamic-newlib jobs. */
#ifndef ASPEX_C_WORKERS_H
#define ASPEX_C_WORKERS_H
#include "aspex.h"
#ifdef __cplusplus
extern "C" {
#endif
/* Defined by the application's verified build configuration. All regions are
 * allocated on the foreground before main; no worker requests Runtime heap. */
struct aspex_c_worker_config {
  ax_u32 size, foreground_bytes, worker_bytes, workers;
};
extern const struct aspex_c_worker_config aspex_c_worker_config;
struct aspex_c_worker_result {
  ax_status status;
  ax_i32 value, error;
  ax_u32 arena_bytes, peak_charged_bytes, failed_requests, last_failed_request;
};
struct aspex_c_worker_memory {
  ax_u32 arena_bytes, live_blocks, live_requested_bytes, live_charged_bytes, peak_charged_bytes;
};
typedef ax_i32 (*aspex_c_work)(void*);
/* Foreground only. The chosen slot must be joined and have no live user
 * allocations from its previous successful job. A failed create pins its
 * slot until whole-invocation retirement; a failed join never consumes it.
 * Callback/argument storage and SDK code remain alive until successful join.
 * Native stack_bytes must satisfy ID6, independent of these heap regions. */
ax_status aspex_c_worker_start(ax_u32 slot, aspex_c_work, void* argument, ax_u32 stack_bytes,
                               ax_i32* handle);
ax_status aspex_c_worker_join(ax_i32 handle, ax_u32 wait_ticks, struct aspex_c_worker_result*);
/* A successful join can report a failed job. Only publish result buffers or
 * pointers after result.status==AX_OK. Failure discards that job's arena after
 * real retirement; it does not roll back writes to external caller buffers.
 * Successful-job allocations remain valid until free (including a different
 * worker's free), and prevent that slot being restarted while any remain.
 * Files, UI, global locale/environment mutation and process-exit APIs remain
 * foreground-only. This profile is neither pthreads nor C++ language TLS. */
ax_status aspex_c_worker_memory(ax_u32 slot, struct aspex_c_worker_memory*);
/* Worker or foreground; includes Runtime's cooperative stop request. */
int aspex_c_worker_stop_requested(void);
#ifdef __cplusplus
}
#endif
#endif
