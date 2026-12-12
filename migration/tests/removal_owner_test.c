#include "ax_removal_owner.h"
#include "private.h"
#include <assert.h>
#include <stdio.h>

struct device {
  struct ax_removal_backend wrapped;
  uint8_t data[2][512];
  uint32_t present[2], length[2], position, slot, live, writable;
  uint32_t opens, reads, writes, closes, syncs, reentry, force_write_result;
  int32_t open_error, read_error, close_error, sync_error, write_result;
};
static void nested(struct device* d) {
  if (d->reentry) {
    uint8_t byte = 0;
    const struct ax_removal_backend* w = &d->wrapped;
    assert(w->open(w->user, 0, 0) == AX_REMOVAL_E_BUSY);
    assert(w->read(w->user, 0, &byte, 1) == AX_REMOVAL_E_BUSY);
    assert(w->write(w->user, 0, &byte, 1) == AX_REMOVAL_E_BUSY);
    assert(w->close(w->user, 0) == AX_REMOVAL_E_BUSY);
    assert(w->sync(w->user) == AX_REMOVAL_E_BUSY);
  }
}
static int32_t open_slot(void* user, uint32_t slot, uint32_t write) {
  struct device* d = user;
  ++d->opens;
  nested(d);
  assert(!d->live && slot < 2 && write <= 1);
  if (d->open_error) {
    /* Simulate the dangerous original negative-open path that already owns
     * an internal descriptor. It returns no handle to the journal. */
    d->live = 1;
    return d->open_error;
  }
  if (!write && !d->present[slot])
    return AX_REMOVAL_E_ABSENT;
  d->live = 1;
  d->slot = slot;
  d->writable = write;
  d->position = 0;
  if (write) {
    d->present[slot] = 1;
    d->length[slot] = 0;
  }
  return 0; /* Handle zero is valid. */
}
static int32_t read_slot(void* user, int32_t handle, void* output, uint32_t bytes) {
  struct device* d = user;
  ++d->reads;
  nested(d);
  assert(handle == 0 && d->live && !d->writable);
  if (d->read_error)
    return d->read_error;
  assert(d->position <= d->length[d->slot] && d->length[d->slot] <= 512);
  uint32_t available = d->length[d->slot] - d->position;
  uint32_t count = bytes < available ? bytes : available;
  axl_copy(output, d->data[d->slot] + d->position, count);
  d->position += count;
  return (int32_t)count;
}
static int32_t write_slot(void* user, int32_t handle, const void* input, uint32_t bytes) {
  struct device* d = user;
  ++d->writes;
  nested(d);
  assert(handle == 0 && d->live && d->writable && bytes <= 512);
  int32_t result = d->force_write_result ? d->write_result : (int32_t)bytes;
  if (result >= 0 && (uint32_t)result <= bytes) {
    axl_copy(d->data[d->slot], input, (uint32_t)result);
    d->length[d->slot] = (uint32_t)result;
  }
  return result;
}
static int32_t close_slot(void* user, int32_t handle) {
  struct device* d = user;
  ++d->closes;
  nested(d);
  assert(handle == 0 && d->live);
  if (!d->close_error)
    d->live = 0;
  return d->close_error;
}
static int32_t sync_slots(void* user) {
  struct device* d = user;
  ++d->syncs;
  nested(d);
  assert(!d->live);
  return d->sync_error;
}
static struct ax_removal_backend start(struct device* d, struct ax_removal_owner* owner) {
  struct ax_removal_backend physical = {.user = d,
                                        .open = open_slot,
                                        .read = read_slot,
                                        .write = write_slot,
                                        .close = close_slot,
                                        .sync = sync_slots};
  assert(ax_removal_owner_init(owner, &physical) == 0);
  assert(ax_removal_owner_init(owner, &physical) == AX_REMOVAL_E_RECOVERY);
  d->wrapped = ax_removal_owner_backend(owner);
  return d->wrapped;
}
static void denied_after_poison(struct device* d, struct ax_removal_owner* owner) {
  struct ax_removal_backend io = d->wrapped;
  uint32_t opens = d->opens, reads = d->reads, writes = d->writes, syncs = d->syncs;
  uint8_t byte = 0;
  assert(io.open(io.user, 0, 0) == AX_REMOVAL_E_RECOVERY);
  assert(io.read(io.user, 0, &byte, 1) == AX_REMOVAL_E_RECOVERY);
  assert(io.write(io.user, 0, &byte, 1) == AX_REMOVAL_E_RECOVERY);
  assert(io.sync(io.user) == AX_REMOVAL_E_RECOVERY);
  assert(opens == d->opens && reads == d->reads && writes == d->writes && syncs == d->syncs);
  assert(!ax_removal_owner_quiescent(owner));
}
static void absence_and_unknown_owner(void) {
  struct device d = {0};
  struct ax_removal_owner owner = {0};
  struct ax_removal_journal journal = {.backend = start(&d, &owner)};
  struct ax_removal_snapshot pair = {0};
  assert(ax_removal_inspect(&journal, &pair) == 0);
  assert(pair.state == AX_REMOVAL_PAIR_EMPTY && d.opens == 4 && d.syncs == 1);
  assert(ax_removal_owner_quiescent(&owner));
  d.open_error = -71;
  pair.state = 0xdead;
  assert(ax_removal_inspect(&journal, &pair) == AX_REMOVAL_E_IO);
  assert(pair.state == 0xdead && owner.unknown_open_owner && d.live);
  assert(!owner.logical_live && !owner.physical_live && owner.first_status == -71);
  denied_after_poison(&d, &owner);
  assert(journal.backend.close(&owner, 0) == AX_REMOVAL_E_ARGUMENT && d.closes == 0);

  struct device absent_write = {.open_error = AX_REMOVAL_E_ABSENT};
  struct ax_removal_owner other = {0};
  struct ax_removal_backend io = start(&absent_write, &other);
  assert(io.open(io.user, 0, 1) == AX_REMOVAL_E_ABSENT);
  assert(other.poisoned && other.unknown_open_owner);
}
static void close_failure(void) {
  struct device d = {.present = {1, 0}, .close_error = -72};
  struct ax_removal_owner owner = {0};
  struct ax_removal_journal journal = {.backend = start(&d, &owner)};
  struct ax_removal_snapshot pair = {0};
  assert(ax_removal_inspect(&journal, &pair) == AX_REMOVAL_E_IO);
  assert(d.opens == 1 && d.closes == 1 && d.syncs == 0 && d.live);
  assert(!owner.logical_live && owner.physical_live && owner.close_attempted);
  assert(owner.physical_handle == 0 && owner.close_status == -72);
  denied_after_poison(&d, &owner);
  assert(journal.backend.close(&owner, 0) == AX_REMOVAL_E_ARGUMENT && d.closes == 1);
}
static void io_failure_still_closes_once(void) {
  for (uint32_t close_fails = 0; close_fails < 2; ++close_fails) {
    struct device d = {.present = {1, 0}, .read_error = -73, .close_error = close_fails ? -74 : 0};
    struct ax_removal_owner owner = {0};
    struct ax_removal_journal journal = {.backend = start(&d, &owner)};
    struct ax_removal_snapshot pair = {0};
    assert(ax_removal_inspect(&journal, &pair) == AX_REMOVAL_E_IO);
    assert(d.reads == 1 && d.closes == 1 && owner.first_status == -73);
    assert(owner.first_stage == AX_REMOVAL_OWNER_READ);
    assert(owner.physical_live == close_fails && owner.close_status == d.close_error);
    denied_after_poison(&d, &owner);
  }
}
static void bounds_mode_and_reentry(void) {
  struct device d = {.present = {1, 0}, .reentry = 1};
  struct ax_removal_owner owner = {0};
  struct ax_removal_backend io = start(&d, &owner);
  uint8_t byte = 0;
  assert(io.open(io.user, 2, 0) == AX_REMOVAL_E_ARGUMENT && d.opens == 0);
  assert(io.open(io.user, 0, 2) == AX_REMOVAL_E_ARGUMENT && d.opens == 0);
  assert(io.open(io.user, 0, 0) == 0);
  assert(io.open(io.user, 1, 0) == AX_REMOVAL_E_BUSY && d.opens == 1);
  assert(io.sync(io.user) == AX_REMOVAL_E_BUSY && d.syncs == 0);
  assert(io.close(io.user, 1) == AX_REMOVAL_E_ARGUMENT && d.closes == 0);
  assert(io.read(io.user, 1, &byte, 1) == AX_REMOVAL_E_ARGUMENT && d.reads == 0);
  assert(io.write(io.user, 0, &byte, 1) == AX_REMOVAL_E_ARGUMENT && d.writes == 0);
  assert(io.read(io.user, 0, 0, 1) == AX_REMOVAL_E_ARGUMENT && d.reads == 0);
  assert(io.read(io.user, 0, &byte, UINT32_MAX) == AX_REMOVAL_E_ARGUMENT);
  assert(io.read(io.user, 0, &byte, 1) == 0); /* Normal EOF is not poison. */
  assert(io.close(io.user, 0) == 0 && ax_removal_owner_quiescent(&owner));
  assert(io.close(io.user, 0) == AX_REMOVAL_E_ARGUMENT && d.closes == 1);
  assert(io.open(io.user, 1, 1) == 0);
  assert(io.read(io.user, 0, &byte, 1) == AX_REMOVAL_E_ARGUMENT);
  assert(io.write(io.user, 0, &byte, 1) == 1);
  assert(io.close(io.user, 0) == 0 && ax_removal_owner_quiescent(&owner));
  assert(io.sync(io.user) == 0);
}
static void failed_write_and_sync(void) {
  const int32_t results[] = {-75, 0, 1, 3};
  for (uint32_t i = 0; i < 4; ++i) {
    struct device d = {.write_result = results[i], .force_write_result = 1};
    struct ax_removal_owner owner = {0};
    struct ax_removal_backend io = start(&d, &owner);
    uint8_t bytes[2] = {1, 2};
    assert(io.open(io.user, 0, 1) == 0);
    assert(io.write(io.user, 0, bytes, 2) == results[i]);
    assert(owner.first_stage == AX_REMOVAL_OWNER_WRITE);
    denied_after_poison(&d, &owner);
    assert(io.close(io.user, 0) == 0 && d.closes == 1);
    assert(!owner.physical_live && !ax_removal_owner_quiescent(&owner));
  }
  struct device d = {.sync_error = -76};
  struct ax_removal_owner owner = {0};
  struct ax_removal_journal journal = {.backend = start(&d, &owner)};
  struct ax_removal_snapshot pair = {0};
  assert(ax_removal_inspect(&journal, &pair) == AX_REMOVAL_E_IO);
  assert(d.opens == 2 && owner.first_stage == AX_REMOVAL_OWNER_SYNC);
  denied_after_poison(&d, &owner);
}
static void excessive_read_is_not_an_eof(void) {
  struct device d = {.present = {1, 0}, .read_error = 2};
  struct ax_removal_owner owner = {0};
  struct ax_removal_backend io = start(&d, &owner);
  uint8_t byte = 0;
  assert(io.open(io.user, 0, 0) == 0);
  assert(io.read(io.user, 0, &byte, 1) == 2);
  assert(owner.poisoned && owner.first_stage == AX_REMOVAL_OWNER_READ);
  assert(io.close(io.user, 0) == 0 && d.closes == 1);
  denied_after_poison(&d, &owner);
}
int main(void) {
  absence_and_unknown_owner();
  close_failure();
  io_failure_still_closes_once();
  bounds_mode_and_reentry();
  failed_write_and_sync();
  excessive_read_is_not_an_eof();
  puts("removal owner contracts: passed (abstract callbacks only)");
  return 0;
}
