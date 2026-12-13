#include "ax_removal_owner.h"

static int32_t enter(struct ax_removal_owner* owner, uint32_t closing) {
  if (!owner || !owner->initialized)
    return AX_REMOVAL_E_ARGUMENT;
  if (owner->busy)
    return AX_REMOVAL_E_BUSY;
  if (owner->poisoned && !closing)
    return AX_REMOVAL_E_RECOVERY;
  owner->busy = 1;
  return AX_REMOVAL_OK;
}
static void poison(struct ax_removal_owner* owner, uint32_t stage, int32_t status) {
  if (!owner->poisoned) {
    owner->first_stage = stage;
    owner->first_status = status;
  }
  owner->poisoned = 1;
}
static int32_t open_slot(void* user, uint32_t slot, uint32_t write) {
  struct ax_removal_owner* owner = user;
  if (slot > 1 || write > 1)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(owner, 0);
  if (status)
    return status;
  if (owner->logical_live || owner->physical_live) {
    owner->busy = 0;
    return AX_REMOVAL_E_BUSY;
  }
  status = owner->physical.open(owner->physical.user, slot, write);
  if (status >= 0) {
    owner->physical_handle = status;
    owner->logical_live = owner->physical_live = 1;
    owner->writable = write;
    owner->close_attempted = 0;
    owner->close_status = 0;
  } else if (write || status != AX_REMOVAL_E_ABSENT) {
    owner->unknown_open_owner = 1;
    poison(owner, AX_REMOVAL_OWNER_OPEN, status);
  }
  owner->busy = 0;
  return status;
}
static int32_t active(struct ax_removal_owner* owner, int32_t handle, uint32_t write) {
  if (!owner->logical_live || !owner->physical_live || owner->close_attempted ||
      handle != owner->physical_handle || write != owner->writable)
    return AX_REMOVAL_E_ARGUMENT;
  return AX_REMOVAL_OK;
}
static int32_t read_slot(void* user, int32_t handle, void* output, uint32_t bytes) {
  struct ax_removal_owner* owner = user;
  if ((!output && bytes) || bytes > INT32_MAX)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(owner, 0);
  if (status)
    return status;
  status = active(owner, handle, 0);
  if (!status) {
    status = owner->physical.read(owner->physical.user, handle, output, bytes);
    if (status < 0 || (uint32_t)status > bytes)
      poison(owner, AX_REMOVAL_OWNER_READ, status);
  }
  owner->busy = 0;
  return status;
}
static int32_t write_slot(void* user, int32_t handle, const void* input, uint32_t bytes) {
  struct ax_removal_owner* owner = user;
  if ((!input && bytes) || bytes > INT32_MAX)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(owner, 0);
  if (status)
    return status;
  status = active(owner, handle, 1);
  if (!status) {
    status = owner->physical.write(owner->physical.user, handle, input, bytes);
    if (status < 0 || (uint32_t)status != bytes)
      poison(owner, AX_REMOVAL_OWNER_WRITE, status);
  }
  owner->busy = 0;
  return status;
}
static int32_t close_slot(void* user, int32_t handle) {
  struct ax_removal_owner* owner = user;
  int32_t status = enter(owner, 1);
  if (status)
    return status;
  status = active(owner, handle, owner->writable);
  if (!status) {
    owner->logical_live = 0;
    owner->close_attempted = 1;
    status = owner->physical.close(owner->physical.user, handle);
    owner->close_status = status;
    if (status)
      poison(owner, AX_REMOVAL_OWNER_CLOSE, status);
    else
      owner->physical_live = 0;
  }
  owner->busy = 0;
  return status;
}
static int32_t sync_slots(void* user) {
  struct ax_removal_owner* owner = user;
  int32_t status = enter(owner, 0);
  if (status)
    return status;
  if (owner->logical_live || owner->physical_live) {
    owner->busy = 0;
    return AX_REMOVAL_E_BUSY;
  }
  status = owner->physical.sync(owner->physical.user);
  if (status)
    poison(owner, AX_REMOVAL_OWNER_SYNC, status);
  owner->busy = 0;
  return status;
}
int32_t ax_removal_owner_init(struct ax_removal_owner* owner,
                              const struct ax_removal_backend* physical) {
  if (!owner || !physical || !physical->open || !physical->read || !physical->write ||
      !physical->close || !physical->sync)
    return AX_REMOVAL_E_ARGUMENT;
  if (owner->initialized || owner->busy || owner->poisoned || owner->unknown_open_owner ||
      owner->logical_live || owner->physical_live || owner->close_attempted)
    return AX_REMOVAL_E_RECOVERY;
  owner->physical = *physical;
  owner->physical_handle = -1;
  owner->first_stage = 0;
  owner->first_status = owner->close_status = 0;
  owner->writable = 0;
  owner->initialized = 1;
  return AX_REMOVAL_OK;
}
struct ax_removal_backend ax_removal_owner_backend(struct ax_removal_owner* owner) {
  return (struct ax_removal_backend){.user = owner,
                                     .open = open_slot,
                                     .read = read_slot,
                                     .write = write_slot,
                                     .close = close_slot,
                                     .sync = sync_slots};
}
uint32_t ax_removal_owner_quiescent(const struct ax_removal_owner* owner) {
  return owner && owner->initialized && !owner->busy && !owner->poisoned &&
         !owner->unknown_open_owner && !owner->logical_live && !owner->physical_live;
}
