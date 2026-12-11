#include "ax_archive_directory.h"
#include "ax_archive_directory_native.h"
#include "ax_archive_binding.h"
#include "stock_profile.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static struct ax_archive_directory_state state;
static unsigned mode, calls, slots, cwd_calls, first_calls, close_calls;
#define OWNED_FD 6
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
  state.handles[0][2] = 0x13;
  state.handles[3][0] = 1; /* An unrelated live descriptor is retained exactly. */
  mode = calls = slots = cwd_calls = first_calls = close_calls = 0;
}
int32_t ax_archive_directory_native_state(struct ax_archive_directory_state* out) {
  calls++;
  if (mode == 6 && calls == 3)
    state.fs.fs_count = 2;
  if (mode == 26 && calls == 11)
    put32(state.handles[0] + 4, 112);
  if ((mode == 27 || mode == 28) && calls == 3)
    return -19;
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
int32_t ax_archive_directory_native_first(void* entry) {
  assert(entry);
  first_calls++;
  if (mode == 10 || mode == 28)
    return (int32_t)0xf030501fu; /* Empty directory: native has already closed it. */
  if (mode == 12)
    return 1;
  if (mode == 13)
    return 8;
  for (unsigned i = 0; i < 44; i++)
    state.handles[OWNED_FD][i] = state.handles[0][i];
  state.handles[OWNED_FD][2] = 0x11;
  if (mode == 11)
    return -18; /* Unknown native outcome retains a possibly live fd. */
  if (mode == 15)
    put32(state.handles[OWNED_FD] + 4, 112);
  if (mode == 16)
    state.handles[OWNED_FD][2] = 0x13;
  if (mode == 17)
    state.handles[4][9]++;
  if (mode == 18)
    state.fs.fs_owner++;
  if (mode == 19)
    state.handles[1][0] = 1;
  return OWNED_FD;
}
int32_t ax_archive_directory_native_close(int32_t descriptor) {
  assert(descriptor == OWNED_FD && state.handles[descriptor][0]);
  close_calls++;
  if (mode == 22)
    return -21;
  if (mode != 23)
    state.handles[descriptor][0] = 0;
  if (mode == 24)
    state.handles[4][8]++;
  if (mode == 25)
    state.fs.fs_count++;
  return mode == 29 ? -22 : 0;
}
int32_t ax_archive_directory_native_slot(int32_t descriptor, uint32_t index,
                                         struct ax_archive_v2_slot* out) {
  assert(descriptor == OWNED_FD && state.handles[descriptor][0]);
  state.handles[descriptor][8]++;
  state.handles[descriptor][24]++;
  state.handles[descriptor][36]++;
  state.handles[descriptor][39]++;
  if (mode == 20)
    state.handles[4][8]++;
  if (mode == 21)
    state.handles[descriptor][25]++;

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
  if (mode == 30 && index)
    out->token_high = 0;
  if (mode == 31)
    out->role = 2;
  return 0;
}
int main(void) {
  struct ax_archive_directory_snapshot out;
  reset();
  assert(!ax_archive_directory_capture_locked("A:/RECYCLER", 111, 0, &out));
  assert(out.phase == 4 && slots == 4 && cwd_calls == 1 && first_calls == 1 && close_calls == 1 &&
         calls == 11);
  assert(!ax_archive_directory_capture_locked("A:/", 0, 0, &out));
  assert(out.phase == 4 && first_calls == 1 && close_calls == 1);
  /* A released original mutex retains the last owner pointer. Only depth
   * determines ownership; the native R5 sample had count0 and owner0x1cf78. */
  reset();
  state.fs.nand_owner = 0x1cf78u;
  assert(!ax_archive_directory_capture_locked("A:/RECYCLER", 111, 0, &out));
  assert(out.phase == 4 && cwd_calls == 1);
  reset();
  state.fs.nand_owner = 0x1cf78u;
  state.fs.nand_count = 1;
  assert(ax_archive_directory_capture_locked("A:/RECYCLER", 111, 0, &out));
  assert(!out.phase && !cwd_calls);
  const char* invalid[] = {"",        "A:",      "B:/RECYCLER",  "RECYCLER",  "A:/..",
                           "A:/BAD/", "A:/A//B", "A:/RECYCLERX", "A:/A.LONG", "A:/A?",
                           "A:/A:B",  "A:/A+B",  "A:/A\\B"};
  for (unsigned i = 0; i < sizeof invalid / sizeof invalid[0]; i++) {
    reset();
    assert(ax_archive_directory_capture_locked(invalid[i], 111, 0, &out));
    assert(!cwd_calls && !out.phase);
  }
  for (unsigned i = 1; i <= 9; i++) {
    reset();
    mode = i;
    assert(ax_archive_directory_capture_locked("A:/RECYCLER", 111, 0, &out));
    assert(out.phase && out.phase < 4 && cwd_calls == 1);
  }
  for (unsigned i = 10; i <= 31; i++) {
    reset();
    mode = i;
    if (i == 14)
      state.handles[OWNED_FD][0] = 1;
    assert(ax_archive_directory_capture_locked("A:/RECYCLER", 111, 0, &out));
    assert(out.phase >= 2 && out.phase < 4 && first_calls == 1 && cwd_calls == 1);
    assert(close_calls == ((i >= 22 && i <= 26) || i == 29 ? 1u : 0u));
    if (i == 10 || i == 11 || i == 12 || i == 13 || i == 28)
      assert(calls == 3 && slots == 0);
    assert(state.fs.fs_count); /* The primitive never releases the outer lease. */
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
    assert(ax_archive_directory_capture_locked("A:/RECYCLER", 111, 0, &out));
    assert(!out.phase && !cwd_calls);
  }
  puts(
      "directory capture: lease, parent, complementary reads, unknown owner and root restore PASS");
  return 0;
}
