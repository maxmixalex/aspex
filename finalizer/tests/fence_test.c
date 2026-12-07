#include "ax_fence.h"
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

struct fixture {
  int32_t cwd_status, surface_status, display_status, keyboard_status, reason_status;
  uint32_t keyboard_flags, reason, key;
  uint32_t cwd_calls, surface_calls, display_calls, keyboard_calls, reason_calls, waits, paints;
  struct ax_fence_state painted;
};
static int32_t cwd(void* context) {
  struct fixture* f = context;
  ++f->cwd_calls;
  return f->cwd_status;
}
static int32_t surface(void* context) {
  struct fixture* f = context;
  ++f->surface_calls;
  return f->surface_status;
}
static int32_t display(void* context) {
  struct fixture* f = context;
  assert(f->surface_calls == 1 && !f->surface_status);
  ++f->display_calls;
  return f->display_status;
}
static int32_t keyboard(void* context, uint32_t* flags) {
  struct fixture* f = context;
  assert(*flags == 0);
  ++f->keyboard_calls;
  *flags = f->keyboard_flags;
  return f->keyboard_status;
}
static int32_t reason(void* context, uint32_t* value) {
  struct fixture* f = context;
  assert(*value == 0);
  ++f->reason_calls;
  *value = f->reason;
  return f->reason_status;
}
static uint32_t key_wait(void* context, uint32_t timeout) {
  struct fixture* f = context;
  assert(timeout == AX_FENCE_WAIT);
  ++f->waits;
  return f->key;
}
static void paint(void* context, const struct ax_fence_state* state) {
  struct fixture* f = context;
  assert(state->magic == AX_FENCE_MAGIC && state->phase == AX_FENCE_READY);
  assert(state->flags & AX_FENCE_SURFACE_READY);
  f->painted = *state;
  ++f->paints;
}
static struct ax_fence_ops make_ops(struct fixture* f) {
  return (struct ax_fence_ops){
      sizeof(struct ax_fence_ops), f, cwd, surface, display, keyboard, reason, key_wait, paint};
}
static void readiness_matrix(void) {
  for (uint32_t failures = 0; failures < 64; ++failures) {
    struct fixture f = {.cwd_status = failures & 2 ? -21 : 0,
                        .surface_status = failures & 4 ? -22 : 0,
                        .display_status = failures & 8 ? -23 : 0,
                        .keyboard_status = failures & 16 ? -24 : 0,
                        .reason_status = failures & 32 ? -25 : 0,
                        .keyboard_flags = failures & 16 ? 0 : 7,
                        .reason = 77,
                        .key = AX_FENCE_KEY_NONE};
    struct ax_fence_ops ops = make_ops(&f);
    struct ax_fence_state state;
    for (uint32_t byte = 0; byte < sizeof(state); ++byte)
      ((unsigned char*)&state)[byte] = 0xa5;
    assert(ax_fence_prepare(&state, &ops, failures & 1 ? -20 : 0, 0x10004, 0x1235) == 0);
    assert(state.incoming_sp == 0x10004 && state.incoming_lr == 0x1235);
    assert(state.fs_status == (failures & 1 ? -20 : 0));
    assert(f.cwd_calls == !(failures & 1));
    assert(state.cwd_status == (failures & 1 ? AX_FENCE_E_UNAVAILABLE : f.cwd_status));
    assert(f.surface_calls == 1 && f.keyboard_calls == 1 && f.reason_calls == 1);
    assert(f.display_calls == !(failures & 4));
    assert(f.paints == !(failures & 4));
    assert(state.reason_status == f.reason_status && state.reason == 77);
    assert(state.key_count == 0 && state.last_key == AX_FENCE_KEY_NONE);
    uint32_t expected = (failures & 1 ? 0 : AX_FENCE_FS_READY) |
                        (failures & 3 ? 0 : AX_FENCE_CWD_READY) |
                        (failures & 4 ? 0 : AX_FENCE_SURFACE_READY) |
                        (failures & 12 ? 0 : AX_FENCE_DISPLAY_REQUESTED);
    assert(state.flags == expected);
    assert(ax_fence_poll(&state, &ops) == (failures & 16 ? AX_FENCE_E_UNAVAILABLE : AX_FENCE_OK));
    assert(f.waits == !(failures & 16));
    assert(state.key_count == 0);
  }
}
static void keys_never_leave_fence(void) {
  struct fixture f = {.keyboard_flags = AX_FENCE_QUEUE_READY,
                      .keyboard_status = AX_FENCE_E_UNAVAILABLE};
  struct ax_fence_ops ops = make_ops(&f);
  struct ax_fence_state state;
  assert(ax_fence_prepare(&state, &ops, 0, 0, 0) == 0);
  /* A valid queue can wait even if timer allocation failed. Exit/reset key
   * codes remain diagnostic data; there is no ordinary dispatcher callback. */
  for (uint32_t key = 0; key < 65536; ++key) {
    f.key = key;
    assert(ax_fence_poll(&state, &ops) == 0);
    assert(state.last_key == key && state.key_count == key + 1);
    assert(state.phase == AX_FENCE_READY);
  }
  state.key_count = UINT32_MAX;
  f.key = UINT32_MAX - 1;
  assert(ax_fence_poll(&state, &ops) == 0 && state.key_count == UINT32_MAX);
  assert(f.painted.last_key == UINT32_MAX - 1);
  f.key = AX_FENCE_KEY_NONE;
  uint32_t paints = f.paints;
  assert(ax_fence_poll(&state, &ops) == 0 && f.paints == paints);
}
static void invalid_contracts(void) {
  struct fixture f = {0};
  struct ax_fence_ops valid = make_ops(&f), ops;
  struct ax_fence_state state = {0};
  assert(ax_fence_prepare(NULL, &valid, 0, 0, 0) == AX_FENCE_E_ARGUMENT);
  assert(ax_fence_prepare(&state, NULL, 0, 0, 0) == AX_FENCE_E_ARGUMENT);
  for (uint32_t bytes = 0; bytes < sizeof(ops); ++bytes) {
    ops = valid;
    ops.size = bytes;
    assert(ax_fence_prepare(&state, &ops, 0, 0, 0) == AX_FENCE_E_ARGUMENT);
  }
  ops = valid;
  ops.size++;
  assert(ax_fence_prepare(&state, &ops, 0, 0, 0) == AX_FENCE_E_ARGUMENT);
  ops = valid;
  ops.paint = NULL;
  assert(ax_fence_prepare(&state, &ops, 0, 0, 0) == AX_FENCE_E_ARGUMENT);
  assert(ax_fence_poll(&state, &valid) == AX_FENCE_E_STATE);
  assert(ax_fence_prepare(&state, &valid, 0, 0, 0) == 0);
  state.phase = 0;
  assert(ax_fence_poll(&state, &valid) == AX_FENCE_E_STATE);
  state.phase = AX_FENCE_READY;
  state.magic ^= 1;
  assert(ax_fence_poll(&state, &valid) == AX_FENCE_E_STATE);
  assert(f.waits == 0);
}
int main(void) {
  readiness_matrix();
  keys_never_leave_fence();
  invalid_contracts();
  puts("finalizer fence: 64 readiness combinations and 65536 diagnostic keys passed");
  return 0;
}
