#include "ax_archive_directory.h"
#include "ax_archive_directory_native.h"
#include "ax_archive_binding.h"
#include "stock_profile.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static struct ax_archive_directory_state state;
static unsigned mode, calls, slots, cwd_calls;
static void put32(uint8_t* p, uint32_t v) {
  for (unsigned i = 0; i < 4; i++)
    p[i] = (uint8_t)(v >> (8 * i));
}
static void fill(void* p, unsigned value, unsigned bytes) {
  uint8_t* q = p;
  for (unsigned i = 0; i < bytes; i++)
    q[i] = (uint8_t)value;
}
static void reset(void) {
  state = (struct ax_archive_directory_state){0};
  state.fs.thread = AX_STOCK(MAIN_THREAD);
  state.fs.thread_magic = 0x54485244;
  state.fs.fs_pointer = AX_STOCK(FS_MUTEX);
  state.fs.fs_magic = 0x4d555445;
  state.fs.fs_count = 1;
  state.fs.fs_owner = state.fs.thread;
  state.fs.nand_magic = 0x4d555445;
  state.table = AX_ARCHIVE_BINDING_TABLE;
  state.count = 8;
  state.handles[0][0] = 1;
  state.handles[0][2] = 1;
  mode = calls = slots = cwd_calls = 0;
}
int32_t ax_archive_directory_native_state(struct ax_archive_directory_state* out) {
  calls++;
  if (mode == 6 && calls == 3)
    state.fs.fs_count = 2;
  *out = state;
  return 0;
}
int32_t ax_archive_directory_native_cwd(const char* path) {
  cwd_calls++;
  if (mode == 1)
    return -9;
  put32(state.handles[0] + 4, strlen(path) == 3 ? 0 : 111);
  if (mode == 2)
    state.handles[3][10] ^= 1;
  if (mode == 3)
    state.handles[1][0] = 1;
  if (mode == 4)
    put32(state.handles[0] + 4, 112);
  return 0;
}
int32_t ax_archive_directory_native_slot(int32_t directory, uint32_t index,
                                         struct ax_archive_v2_slot* out) {
  assert(directory == 3);
  slots++;
  if (mode == 5)
    return -10;
  if (mode == 7)
    return 0; /* Silent short read must fail complementary prefill. */
  *out = (struct ax_archive_v2_slot){
      .index = index, .role = 1, .token_low = 80, .token_high = index * 32};
  fill(out->raw, ' ', 11);
  out->raw[0] = '.';
  if (index)
    out->raw[1] = '.';
  out->raw[11] = 16;
  out->raw[26] = index ? 0 : 111;
  if (mode == 8 && index)
    out->raw[26] = 112;
  if (mode == 9 && slots == 2)
    out->token_low++;
  return 0;
}
static int32_t capture(const char* path, uint32_t first, uint32_t parent,
                       struct ax_archive_directory_snapshot* out) {
  int32_t status = ax_archive_directory_enter_locked(path, first, parent, out);
  if (status || !first)
    return status;
  state.handles[3][0] = 1;
  state.handles[3][2] = 0x11;
  put32(state.handles[3] + 4, first);
  return ax_archive_directory_capture_locked(3, out);
}
int main(void) {
  struct ax_archive_directory_snapshot out;
  reset();
  assert(!capture("A:/RECYCLER", 111, 0, &out));
  assert(out.phase == 4 && slots == 4 && cwd_calls == 1 && calls == 4);
  assert(!capture("A:/", 0, 0, &out));
  assert(out.phase == 4);
  /* The native give operation retains the previous owner at depth zero. */
  reset();
  state.fs.nand_owner = AX_STOCK(MAIN_THREAD);
  assert(!capture("A:/RECYCLER", 111, 0, &out));
  assert(out.phase == 4 && state.fs.nand_owner == AX_STOCK(MAIN_THREAD));
  state.fs.nand_count = 1;
  assert(capture("A:/RECYCLER", 111, 0, &out));
  assert(!out.phase);
  reset();
  assert(!ax_archive_directory_enter_locked("A:/RECYCLER", 111, 0, &out));
  assert(out.phase == 2 && !slots);
  assert(ax_archive_directory_capture_locked(0, &out));
  assert(ax_archive_directory_capture_locked(1, &out));
  assert(ax_archive_directory_capture_locked(3, &out));
  assert(!slots);
  const char* invalid[] = {"",        "A:",      "B:/RECYCLER",  "RECYCLER",  "A:/..",
                           "A:/BAD/", "A:/A//B", "A:/RECYCLERX", "A:/A.LONG", "A:/A?",
                           "A:/A:B",  "A:/A+B",  "A:/A\\B"};
  for (unsigned i = 0; i < sizeof invalid / sizeof invalid[0]; i++) {
    reset();
    assert(capture(invalid[i], 111, 0, &out));
    assert(!cwd_calls && !out.phase);
  }
  for (unsigned i = 1; i <= 9; i++) {
    reset();
    mode = i;
    assert(capture("A:/RECYCLER", 111, 0, &out));
    assert(out.phase && out.phase < 4 && cwd_calls == 1);
  }
  for (unsigned i = 0; i < 5; i++) {
    reset();
    if (i == 0)
      state.fs.fs_count = 0;
    if (i == 1)
      state.fs.fs_owner++;
    if (i == 2)
      state.handles[1][0] = 1;
    if (i == 3)
      state.fs.nand_count = 1;
    if (i == 4)
      state.table++;
    assert(capture("A:/RECYCLER", 111, 0, &out));
    assert(!out.phase && !cwd_calls);
  }
  puts(
      "directory capture: lease, parent, complementary reads, unknown owner and root restore PASS");
  return 0;
}
