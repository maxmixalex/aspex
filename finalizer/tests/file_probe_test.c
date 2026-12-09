#include "ax_fence.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static uint32_t opens, closes, records;
static uint32_t captures;
static int32_t open_result = 7, close_result;
static const char* expected = "A&B_~1.BIN";
static struct ax_fence_file_probe* active;
static int32_t open_readonly(const uint16_t* name, const char* mode) {
  assert(!strcmp(mode, "r"));
  uint32_t i = 0;
  for (; expected[i]; ++i)
    assert(name[i] == (uint8_t)expected[i]);
  assert(!name[i]);
  ++opens;
  return open_result;
}
static int32_t close_file(int32_t handle) {
  assert(handle == open_result && handle >= 0);
  assert(active->owns_handle && active->opened == opens);
  ++closes;
  return close_result;
}
static void record(const struct ax_fence_file_probe* state,
                   const struct ax_fence_directory_entry* entry) {
  assert(state == active && entry);
  ++records;
}
static const struct ax_fence_file_ops ops = {open_readonly, close_file, record, 0};
static int32_t failed_capture(int32_t handle, const struct ax_fence_directory_entry* entry) {
  assert(handle == open_result && entry && active->owns_handle);
  ++captures;
  return -37;
}
static void copy_alias(uint8_t* output, const char* value) {
  uint32_t count = (uint32_t)strlen(value);
  assert(count < 16);
  for (uint32_t i = 0; i <= count; ++i)
    output[i] = (uint8_t)value[i];
}
static void run(struct ax_fence_file_probe* state, struct ax_fence_directory_entry* entry) {
  active = state;
  ax_fence_check_file(state, &ops, entry);
}
static void reset(struct ax_fence_file_probe* state, struct ax_fence_directory_entry* entry) {
  *state = (struct ax_fence_file_probe){0};
  *entry = (struct ax_fence_directory_entry){.attributes = 0x20};
  copy_alias(entry->alias, expected);
  opens = closes = records = captures = 0;
  open_result = 7;
  close_result = 0;
}
int main(void) {
  struct ax_fence_file_probe state;
  struct ax_fence_directory_entry entry;
  reset(&state, &entry);
  run(&state, &entry);
  assert(opens == 1 && closes == 1 && records == 2 && !state.status && !state.owns_handle);
  assert(state.attempted == 1 && state.opened == 1 && state.closed == 1);
  run(&state, &entry);
  assert(opens == 2 && closes == 2 && state.attempted == 2);
  reset(&state, &entry);
  open_result = -9;
  run(&state, &entry);
  run(&state, &entry);
  assert(opens == 1 && !closes && records == 1 && state.status == -9 && !state.owns_handle);
  reset(&state, &entry);
  close_result = -31;
  run(&state, &entry);
  run(&state, &entry);
  assert(opens == 1 && closes == 1 && records == 2 && state.status == -31 && state.owns_handle);
  assert(state.handle == 7 && state.opened == 1 && !state.closed);
  reset(&state, &entry);
  active = &state;
  struct ax_fence_file_ops capture_ops = ops;
  capture_ops.capture = failed_capture;
  ax_fence_check_file(&state, &capture_ops, &entry);
  assert(captures == 1 && closes == 1 && !state.owns_handle && state.status == -37);
  reset(&state, &entry);
  close_result = -31;
  ax_fence_check_file(&state, &capture_ops, &entry);
  assert(captures == 1 && closes == 1 && state.owns_handle && state.status == -37 &&
         state.close_status == -31);
  const char* invalid[] = {"",       ".",     "..",   ".BIN", "A.", "A..B", "123456789.B",
                           "A.ABCD", "A/B",   "A\\B", "A:B",  "*",  "?",    " A",
                           "A B",    "A\x7f", "A\x80"};
  for (uint32_t i = 0; i < sizeof(invalid) / sizeof(*invalid); ++i) {
    reset(&state, &entry);
    entry = (struct ax_fence_directory_entry){.attributes = 0x20};
    copy_alias(entry.alias, invalid[i]);
    run(&state, &entry);
    assert(!opens && !closes && records == 1 && state.status == AX_FENCE_E_STATE);
  }
  for (uint32_t attr = 0; attr < 256; ++attr) {
    reset(&state, &entry);
    entry.attributes = (uint8_t)attr;
    run(&state, &entry);
    assert(opens == !(attr & ~0x27u));
  }
  reset(&state, &entry);
  entry.alias[15] = 'X';
  run(&state, &entry);
  assert(!opens && state.status == AX_FENCE_E_STATE);
  reset(&state, &entry);
  state.attempted = UINT32_MAX;
  run(&state, &entry);
  assert(!opens && state.attempted == UINT32_MAX && state.status == AX_FENCE_E_STATE);
  puts("strict read-only SFN: exact component, no repair, one close and retained uncertainty "
       "passed");
  return 0;
}
