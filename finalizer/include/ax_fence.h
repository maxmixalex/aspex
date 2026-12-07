#ifndef ASPEX_FINALIZER_FENCE_H
#define ASPEX_FINALIZER_FENCE_H

#include <stdint.h>

/* Internal immutable diagnostic target, not an application SDK ABI. */
#define AX_FENCE_MAGIC UINT32_C(0x314e4641)
#define AX_FENCE_READY UINT32_C(1)
#define AX_FENCE_KEY_NONE UINT32_MAX
#define AX_FENCE_WAIT UINT32_C(20)
#define AX_FENCE_OK INT32_C(0)
#define AX_FENCE_E_ARGUMENT (-INT32_C(1))
#define AX_FENCE_E_STATE (-INT32_C(2))
#define AX_FENCE_E_UNAVAILABLE (-INT32_C(6))
#define AX_FENCE_FS_READY UINT32_C(1)
#define AX_FENCE_CWD_READY UINT32_C(2)
#define AX_FENCE_SURFACE_READY UINT32_C(4)
#define AX_FENCE_DISPLAY_REQUESTED UINT32_C(8)
#define AX_FENCE_QUEUE_READY UINT32_C(1)
#define AX_FENCE_TIMER_READY UINT32_C(2)
#define AX_FENCE_SCANNER_REQUESTED UINT32_C(4)

struct ax_fence_state {
  uint32_t magic;
  uint32_t phase;
  uint32_t flags;
  int32_t fs_status;
  int32_t cwd_status;
  int32_t surface_status;
  int32_t display_status;
  int32_t keyboard_status;
  uint32_t keyboard_flags;
  int32_t reason_status;
  uint32_t reason;
  uint32_t last_key;
  uint32_t key_count;
  uint32_t incoming_sp;
  uint32_t incoming_lr;
};

struct ax_fence_ops {
  uint32_t size;
  void* context;
  int32_t (*cwd)(void* context);
  int32_t (*surface)(void* context);
  int32_t (*display)(void* context);
  int32_t (*keyboard)(void* context, uint32_t* flags);
  int32_t (*reason)(void* context, uint32_t* value);
  uint32_t (*key_wait)(void* context, uint32_t timeout);
  void (*paint)(void* context, const struct ax_fence_state* state);
};

/* Readiness errors remain inside diagnostics. No operation grants filesystem
 * mutation, ordinary object restoration, or return to the original OS. */
int32_t ax_fence_prepare(struct ax_fence_state* state, const struct ax_fence_ops* ops,
                         int32_t fs_status, uint32_t incoming_sp, uint32_t incoming_lr);
int32_t ax_fence_poll(struct ax_fence_state* state, const struct ax_fence_ops* ops);
void ax_fence_run(int32_t fs_status, uint32_t incoming_sp, uint32_t incoming_lr);

_Static_assert(sizeof(struct ax_fence_state) == 60, "fence diagnostic layout");
#endif
