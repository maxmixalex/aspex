#include "ax_archive_fs_owner_native.h"

static int32_t fail(struct ax_archive_fs_owner* s, int32_t status, uint32_t uncertain) {
  if (!s->first_status)
    s->first_status = status;
  s->uncertain |= uncertain;
  s->busy = 0;
  return status;
}
static int32_t sample(struct ax_archive_fs_owner* s, uint32_t depth) {
  ++s->sequence;
  if (ax_archive_fs_native_state(&s->snapshot))
    return AX_ARCHIVE_FS_E_NATIVE;
  const struct ax_archive_fs_state* n = &s->snapshot;
  if (n->thread != 0xa3c4u || n->thread_magic != 0x54485244u ||
      (s->take_attempted && n->thread != s->thread) || n->fs_pointer != 0x1f84cu ||
      n->fs_magic != 0x4d555445u || n->fs_count != depth || (depth && n->fs_owner != n->thread) ||
      n->nand_magic != 0x4d555445u || n->nand_count)
    return AX_ARCHIVE_FS_E_OWNER;
  return 0;
}
int32_t ax_archive_fs_acquire(struct ax_archive_fs_owner* s) {
  if (!s)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (s->initialized || s->busy || s->take_attempted || s->owned || s->give_attempted ||
      s->released || s->uncertain || s->thread || s->sequence || s->first_status ||
      s->capture_status)
    return AX_ARCHIVE_FS_E_OWNER;
  s->initialized = s->busy = 1;
  int32_t status = sample(s, 0);
  if (status)
    return fail(s, status, 0);
  s->thread = s->snapshot.thread;
  /* Publish possible ownership before a call which can trap or fail to return.
   * Only a confirmed give and confirmed depth zero discharge this obligation. */
  s->take_attempted = s->owned = 1;
  if (ax_archive_fs_native_take())
    return fail(s, AX_ARCHIVE_FS_E_NATIVE, 1);
  status = sample(s, 1);
  if (status)
    return fail(s, status, 1);
  s->busy = 0;
  return 0;
}
static int32_t begin_owned(struct ax_archive_fs_owner* s) {
  if (!s)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (s->busy)
    return AX_ARCHIVE_FS_E_BUSY;
  if (!s->initialized || !s->take_attempted || !s->owned || s->give_attempted || s->released ||
      s->uncertain)
    return AX_ARCHIVE_FS_E_OWNER;
  s->busy = 1;
  int32_t status = sample(s, 1);
  return status ? fail(s, status, 1) : 0;
}
int32_t ax_archive_fs_capture(struct ax_archive_fs_owner* s, int32_t directory, uint32_t slot,
                              int32_t descriptor, struct ax_archive_binding_snapshot* output) {
  if (!output || slot > AX_ARCHIVE_V2_MAX_SLOT)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  int32_t status = begin_owned(s);
  if (status)
    return status;
  struct ax_archive_binding_snapshot candidate = {0};
  int32_t captured = ax_archive_binding_capture_locked(directory, slot, descriptor, &candidate);
  s->capture_status = captured;
  if (captured > 0)
    return fail(s, AX_ARCHIVE_FS_E_NATIVE, 1);
  if (captured && !s->first_status)
    s->first_status = captured;
  /* Identity rejection alone is not a reason to abandon a healthy FS owner.
   * An ownership mismatch at either boundary is a distinct fail-stop state. */
  status = sample(s, 1);
  if (status)
    return fail(s, status, 1);
  if (!captured)
    *output = candidate;
  s->busy = 0;
  return captured;
}
int32_t ax_archive_fs_release(struct ax_archive_fs_owner* s) {
  int32_t status = begin_owned(s);
  if (status)
    return status;
  s->give_attempted = 1;
  if (ax_archive_fs_native_give())
    return fail(s, AX_ARCHIVE_FS_E_NATIVE, 1);
  status = sample(s, 0);
  if (status)
    return fail(s, status, 1);
  s->owned = 0;
  s->released = 1;
  s->busy = 0;
  return 0;
}
uint32_t ax_archive_fs_uncertain(const struct ax_archive_fs_owner* s) {
  return !s || s->uncertain || s->busy;
}
