#include "ax_archive_fs_owner_native.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static struct ax_archive_fs_state current;
static struct ax_archive_fs_owner owner;
static uint32_t samples, takes, gives, captures, fail_sample, bad_take, bad_give, lose_capture;
static int32_t capture_result;

static void setup(void) {
  owner = (struct ax_archive_fs_owner){0};
  current = (struct ax_archive_fs_state){.thread = 0xa3c4u,
                                         .thread_magic = 0x54485244u,
                                         .fs_pointer = 0x1f84cu,
                                         .fs_magic = 0x4d555445u,
                                         .fs_owner = 0xa3c4u,
                                         .nand_magic = 0x4d555445u};
  samples = takes = gives = captures = fail_sample = bad_take = bad_give = lose_capture = 0;
  capture_result = 0;
}
int32_t ax_archive_fs_native_state(struct ax_archive_fs_state* out) {
  ++samples;
  *out = current;
  return samples == fail_sample ? -1 : 0;
}
int32_t ax_archive_fs_native_take(void) {
  assert(owner.busy && owner.take_attempted && owner.owned && !owner.give_attempted);
  ++takes;
  current.fs_count = 1;
  return bad_take ? -1 : 0;
}
int32_t ax_archive_fs_native_give(void) {
  assert(owner.busy && owner.take_attempted && owner.owned && owner.give_attempted);
  ++gives;
  current.fs_count = 0;
  return bad_give ? -1 : 0;
}
int32_t ax_archive_binding_capture_locked(int32_t directory, uint32_t slot, int32_t descriptor,
                                          struct ax_archive_binding_snapshot* out) {
  assert(owner.busy && owner.owned && current.fs_count == 1 && directory == 2 && slot == 4 &&
         descriptor == 3);
  ++captures;
  *out = (struct ax_archive_binding_snapshot){.thread = current.thread};
  if (lose_capture)
    current.fs_count = 2;
  return capture_result;
}
static void blocked(void) {
  assert(ax_archive_fs_uncertain(&owner) && owner.owned && !owner.released);
  uint32_t before = samples + takes + gives + captures;
  struct ax_archive_binding_snapshot snapshot = {0};
  assert(ax_archive_fs_acquire(&owner) < 0);
  assert(ax_archive_fs_capture(&owner, 2, 4, 3, &snapshot) < 0);
  assert(ax_archive_fs_release(&owner) < 0);
  assert(before == samples + takes + gives + captures);
}
int main(void) {
  struct ax_archive_binding_snapshot output = {0};
  setup();
  assert(!ax_archive_fs_acquire(&owner));
  assert(!ax_archive_fs_uncertain(&owner) && owner.owned && takes == 1 && !gives);
  assert(!ax_archive_fs_capture(&owner, 2, 4, 3, &output));
  assert(output.thread == current.thread && captures == 1);
  assert(!ax_archive_fs_release(&owner));
  assert(owner.released && !owner.owned && !ax_archive_fs_uncertain(&owner) && gives == 1);
  assert(current.fs_owner == 0xa3c4u); /* A released mutex keeps its historical owner. */
  assert(ax_archive_fs_release(&owner) < 0 && gives == 1);
  setup();
  assert(!ax_archive_fs_acquire(&owner));
  capture_result = AX_ARCHIVE_V2_E_BINDING;
  output.thread = 0x12345678u;
  assert(ax_archive_fs_capture(&owner, 2, 4, 3, &output) == capture_result);
  assert(!ax_archive_fs_uncertain(&owner) && output.thread == 0x12345678u);
  assert(!ax_archive_fs_release(&owner) && owner.released && owner.first_status == capture_result);
  setup();
  assert(!ax_archive_fs_acquire(&owner));
  lose_capture = 1;
  struct ax_archive_binding_snapshot before = output;
  assert(ax_archive_fs_capture(&owner, 2, 4, 3, &output) == AX_ARCHIVE_FS_E_OWNER);
  assert(!memcmp(&before, &output, sizeof output) && !gives);
  blocked();
  for (uint32_t i = 0; i < 8; ++i) {
    setup();
    if (i == 0)
      current.thread ^= 4;
    else if (i == 1)
      current.thread_magic = 0;
    else if (i == 2)
      current.fs_pointer ^= 4;
    else if (i == 3)
      current.fs_magic = 0;
    else if (i == 4)
      current.fs_count = 1;
    else if (i == 5)
      current.nand_magic = 0;
    else if (i == 6)
      current.nand_count = 1;
    else
      fail_sample = 1;
    assert(ax_archive_fs_acquire(&owner) < 0);
    assert(!takes && !gives && !owner.take_attempted && !owner.owned && !owner.uncertain);
  }
  for (uint32_t i = 2; i <= 6; ++i) {
    setup();
    fail_sample = i;
    int32_t result = ax_archive_fs_acquire(&owner);
    if (!result)
      result = ax_archive_fs_capture(&owner, 2, 4, 3, &output);
    if (!result)
      result = ax_archive_fs_release(&owner);
    assert(result == AX_ARCHIVE_FS_E_NATIVE);
    assert(takes == 1 && gives == (i == 6 ? 1u : 0u));
    blocked();
  }
  setup();
  bad_take = 1;
  assert(ax_archive_fs_acquire(&owner) == AX_ARCHIVE_FS_E_NATIVE && !gives);
  blocked();
  setup();
  assert(!ax_archive_fs_acquire(&owner));
  bad_give = 1;
  assert(ax_archive_fs_release(&owner) == AX_ARCHIVE_FS_E_NATIVE && gives == 1);
  assert(current.fs_count == 0 && owner.owned && owner.give_attempted);
  blocked();
  setup();
  assert(!ax_archive_fs_acquire(&owner));
  current.fs_owner = 0x18a34u;
  assert(ax_archive_fs_release(&owner) == AX_ARCHIVE_FS_E_OWNER && !gives);
  blocked();
  puts("Archive FS owner preserves uncertain take/give and releases healthy binding rejection");
  return 0;
}
