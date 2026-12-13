#include "ax_fence.h"
#include <assert.h>
#include <stdio.h>

static uint32_t position, actual_size, requested_total, records, read_calls;
static int32_t fault;
static uint32_t short_limit;
static struct ax_fence_content* active;
static int32_t read_original(int32_t handle, void* data, uint32_t requested) {
  assert(handle == 3 && requested && requested <= AX_FENCE_CONTENT_BYTES);
  ++read_calls;
  requested_total += requested;
  if (fault)
    return fault;
  uint32_t size = actual_size - position;
  if (size > requested)
    size = requested;
  if (short_limit && size > short_limit)
    size = short_limit;
  uint8_t* output = data;
  for (uint32_t i = 0; i < size; ++i)
    output[i] = (uint8_t)(position + i);
  position += size;
  return (int32_t)size;
}
static void record(const struct ax_fence_content* state, const uint8_t* data) {
  assert(state == active && state->pass == 2 && state->ordinal == 17);
  ++records;
  if (!state->status && state->result > 0)
    for (uint32_t i = 0; i < (uint32_t)state->result; ++i)
      assert(data[i] == (uint8_t)(state->offset + i));
  if (state->eof)
    assert(!state->status && !state->result && state->offset == state->size &&
           state->requested == 1);
}
static const struct ax_fence_content_ops ops = {read_original, record};
static void reset(struct ax_fence_content* state, uint32_t bytes) {
  *state = (struct ax_fence_content){.pass = 2, .ordinal = 17};
  active = state;
  position = requested_total = records = read_calls = short_limit = 0;
  fault = 0;
  actual_size = bytes;
}
int main(void) {
  struct ax_fence_content state;
  uint8_t buffer[AX_FENCE_CONTENT_BYTES];
  for (uint32_t size = 0; size < 10000; size += 997) {
    reset(&state, size);
    assert(!ax_fence_read_file(&state, &ops, 3, size, buffer));
    assert(state.eof && state.offset == size && position == size && records == read_calls);
    assert(requested_total == size + 1);
  }
  reset(&state, 8193);
  short_limit = 29;
  assert(!ax_fence_read_file(&state, &ops, 3, actual_size, buffer));
  assert(state.eof && position == 8193 && records > 280);
  reset(&state, 10);
  assert(ax_fence_read_file(&state, &ops, 3, 11, buffer) == AX_FENCE_E_STATE);
  assert(!state.eof && state.offset == 10 && records == 2 && !state.result);
  reset(&state, 11);
  assert(ax_fence_read_file(&state, &ops, 3, 10, buffer) == AX_FENCE_E_STATE);
  assert(!state.eof && state.offset == 10 && records == 2 && state.result == 1);
  reset(&state, 10);
  fault = -37;
  assert(ax_fence_read_file(&state, &ops, 3, 10, buffer) == -37);
  assert(records == 1 && state.offset == 0 && !state.eof);
  reset(&state, 10);
  fault = (int32_t)AX_FENCE_CONTENT_BYTES + 1;
  assert(ax_fence_read_file(&state, &ops, 3, 10, buffer) == AX_FENCE_E_STATE);
  assert(records == 1 && state.offset == 0 && !state.eof);
  reset(&state, 10);
  assert(ax_fence_read_file(&state, &ops, -1, 10, buffer) == AX_FENCE_E_STATE);
  assert(!read_calls && !records);
  assert(ax_fence_read_file(&state, &ops, 3, UINT32_MAX, buffer) == AX_FENCE_E_STATE);
  assert(!read_calls && !records);
  puts("bounded original read: partial progress, exact EOF, preserved errors and no implicit close "
       "passed");
  return 0;
}
