#include "ax_stock_worker_lease.h"
#include "stock_worker_native.h"

static const uint32_t targets[2] = {0x18a34u, 0x1f3f8u};
static int32_t fail(struct ax_stock_worker_lease* s, int32_t status) {
  if (!s->poisoned)
    s->first_status = status;
  s->poisoned = 1;
  s->ready = s->busy = 0;
  return status;
}
static int32_t sample(struct ax_stock_worker_lease* s, uint32_t expected) {
  if (ax_swl_capture(&s->snapshot))
    return AX_REMOVAL_E_IO;
  ++s->sequence;
  if (ax_stock_boot_quiet_assess(&s->snapshot))
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 0; i < s->snapshot.count; ++i) {
    const struct ax_stock_boot_task* task = &s->snapshot.tasks[i];
    uint32_t flag = 0;
    for (uint32_t j = 0; j < 2; ++j)
      if (task->address == targets[j])
        flag = (expected >> j) & 1u;
    if (task->words[14] != flag)
      return AX_REMOVAL_E_CONFLICT;
  }
  return 0;
}
int32_t ax_stock_worker_acquire(struct ax_stock_worker_lease* s) {
  if (!s)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->initialized || s->busy || s->ready || s->poisoned || s->owned || s->attempted ||
      s->sequence)
    return AX_REMOVAL_E_RECOVERY;
  s->initialized = s->busy = 1;
  uint32_t saved;
  if (ax_swl_enter(&saved))
    return fail(s, AX_REMOVAL_E_IO);
  int32_t status = sample(s, 0);
  for (uint32_t i = 0; i < 2 && !status; ++i) {
    s->attempted |= 1u << i;
    int32_t result = ax_swl_suspend(targets[i]);
    if (result) {
      status = AX_REMOVAL_E_IO;
      break;
    }
    /* Publish the positive original result before validating its effect.
     * A failed sample retains this exact task as potentially owned. */
    s->owned |= 1u << i;
    status = sample(s, s->owned);
  }
  ax_swl_leave(saved);
  if (status)
    return fail(s, status);
  s->ready = 1;
  s->busy = 0;
  return 0;
}
static int32_t start(struct ax_stock_worker_lease* s, uint32_t* saved) {
  if (!s)
    return AX_REMOVAL_E_ARGUMENT;
  if (!s->initialized || !s->ready || s->poisoned || s->busy || s->owned != 3)
    return AX_REMOVAL_E_RECOVERY;
  s->busy = 1;
  if (ax_swl_enter(saved))
    return fail(s, AX_REMOVAL_E_IO);
  return 0;
}
int32_t ax_stock_worker_check(struct ax_stock_worker_lease* s) {
  uint32_t saved;
  int32_t status = start(s, &saved);
  if (status)
    return status;
  status = sample(s, 3);
  ax_swl_leave(saved);
  if (status)
    return fail(s, status);
  s->busy = 0;
  return 0;
}
int32_t ax_stock_worker_release(struct ax_stock_worker_lease* s) {
  uint32_t saved;
  int32_t status = start(s, &saved);
  if (status)
    return status;
  status = sample(s, 3);
  for (uint32_t i = 2; i && !status; --i) {
    uint32_t bit = 1u << (i - 1u);
    if (ax_swl_resume(targets[i - 1u]) != 25) {
      status = AX_REMOVAL_E_IO;
      break;
    }
    s->owned &= ~bit;
    status = sample(s, s->owned);
  }
  ax_swl_leave(saved);
  if (status)
    return fail(s, status);
  s->ready = s->busy = 0;
  return 0;
}
