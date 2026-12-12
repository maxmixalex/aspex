#include "ax_stock_fs_borrow.h"
#include "stock_fs_borrow_internal.h"
#include "stock_journal_native.h"
#include <assert.h>
#include <stdio.h>

/* Use the real journal's acquire/check_lease/release paths. No mock predicate
 * grants ownership, and unexpected directory/file I/O aborts this fixture. */
static struct native_fixture {
  struct ax_stock_journal_state state;
  struct ax_stock_journal* parent;
  struct ax_stock_fs_borrow* child;
  struct ax_stock_journal* replacement;
  uint32_t states, takes, gives, closes, cache, media;
  uint32_t audit, reenter, fail_state, fail_close, break_after_close, change_handle;
  uint32_t replace_at_state, replace_during_close, epoch_at_state, epoch_during_close;
} native;

static void reservations(void) {
  assert(native.parent->borrower == native.child);
  assert(native.child->parent == native.parent);
  assert(native.child->initialized == 1 && native.child->active == 1);
  assert(native.child->epoch && native.child->epoch == native.parent->borrow_epoch);
  assert(native.parent->busy == 1 && native.parent->journal.busy == 1 &&
         native.parent->owner.busy == 1 && native.child->busy == 1);
  assert(native.parent->lease_owned == 1 && native.state.fs_count == 1);
}

static void blocked_parent(void) {
  struct ax_removal_snapshot snapshot;
  struct ax_stock_fs_borrow competitor = {0};
  uint32_t states = native.states, poisoned = native.parent->poisoned;
  assert(ax_stock_journal_release(native.parent) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_journal_check_lease(native.parent, 0) == AX_REMOVAL_E_BUSY);
  assert(ax_removal_inspect(&native.parent->journal, &snapshot) == AX_REMOVAL_E_BUSY);
  struct ax_removal_backend owner = ax_removal_owner_backend(&native.parent->owner);
  assert(owner.open(owner.user, 0, 0) == AX_REMOVAL_E_BUSY);
  assert(native.parent->owner.physical.open(native.parent, 0, 0) == AX_REMOVAL_E_BUSY);
  assert(ax_stock_fs_borrow_begin(&competitor, native.parent) == AX_REMOVAL_E_BUSY);
  assert(ax_stock_fs_borrow_begin(native.child, native.parent) == AX_REMOVAL_E_BUSY);
  assert(!competitor.parent && !competitor.initialized && !competitor.poisoned);
  assert(native.states == states && native.parent->poisoned == poisoned);
}

int32_t ax_sj_state(struct ax_stock_journal_state* out) {
  ++native.states;
  if (native.audit) {
    reservations();
    blocked_parent();
  }
  if (native.reenter) {
    uint32_t action = native.reenter;
    native.reenter = 0;
    int32_t status = action == 1   ? ax_stock_fs_borrow_check(native.child)
                     : action == 2 ? ax_stock_fs_borrow_end(native.child)
                                   : ax_stock_fs_borrow_close_file(native.child);
    assert(status == AX_REMOVAL_E_BUSY);
    assert(native.child->busy == 1);
  }
  if (native.change_handle) {
    native.change_handle = 0;
    native.child->file_handle = 99;
  }
  if (native.replace_at_state == native.states)
    native.child->parent = native.replacement;
  if (native.epoch_at_state == native.states) {
    ++native.child->epoch;
    ++native.parent->borrow_epoch;
  }
  *out = native.state;
  return native.fail_state ? -1 : 0;
}
int32_t ax_sj_fs_take(void) {
  assert(native.state.fs_count == 0);
  ++native.takes;
  native.state.fs_count = 1;
  native.state.fs_owner = native.state.thread;
  return 0;
}
int32_t ax_sj_fs_give(void) {
  assert(native.state.fs_count == 1 && !native.parent->borrower);
  ++native.gives;
  native.state.fs_count = native.state.fs_owner = 0;
  return 0;
}
int32_t ax_sj_cwd(void) {
  assert(native.state.fs_count == 1);
  return 0;
}
int32_t ax_sj_close(int32_t handle) {
  reservations();
  blocked_parent();
  assert((handle == 7 && native.child->directory_live == 1 &&
          native.child->directory_close_attempted == 1) ||
         (handle == 8 && native.child->file_live == 1 && native.child->file_close_attempted == 1));
  ++native.closes;
  if (native.replace_during_close)
    native.child->parent = native.replacement;
  if (native.epoch_during_close) {
    ++native.child->epoch;
    ++native.parent->borrow_epoch;
  }
  if (native.break_after_close)
    native.state.fs_count = 2;
  return native.fail_close ? -1 : 0;
}
int32_t ax_sj_cache_flush(void) {
  assert(native.state.fs_count == 1 && !native.parent->borrower);
  ++native.cache;
  return 0;
}
int32_t ax_sj_media_flush(void) {
  assert(native.state.fs_count == 1 && !native.parent->borrower);
  ++native.media;
  return 0;
}
int32_t ax_sj_first(void* entry) {
  (void)entry;
  assert(0);
  return -1;
}
uint64_t ax_sj_raw_slot(int32_t handle, uint32_t index, uint8_t raw[32]) {
  (void)handle;
  (void)index;
  (void)raw;
  assert(0);
  return 0;
}
int32_t ax_sj_name(int32_t handle, uint32_t index, uint16_t name[AX_SJ_NAME_UNITS]) {
  (void)handle;
  (void)index;
  (void)name;
  assert(0);
  return -1;
}
int32_t ax_sj_open(const uint16_t* name, const char* mode) {
  (void)name;
  (void)mode;
  assert(0);
  return -1;
}
int32_t ax_sj_read(int32_t handle, void* bytes, uint32_t size) {
  (void)handle;
  (void)bytes;
  (void)size;
  assert(0);
  return -1;
}
int32_t ax_sj_write(int32_t handle, const void* bytes, uint32_t size) {
  (void)handle;
  (void)bytes;
  (void)size;
  assert(0);
  return -1;
}
int32_t ax_sj_seek_start(int32_t handle) {
  (void)handle;
  assert(0);
  return -1;
}
int32_t ax_sj_handle(int32_t handle, uint8_t raw[44]) {
  (void)handle;
  (void)raw;
  assert(0);
  return -1;
}

static void acquire(struct ax_stock_journal* parent, struct ax_stock_fs_borrow* child) {
  native = (struct native_fixture){0};
  native.parent = parent;
  native.child = child;
  native.state.thread = 0x1000;
  native.state.fs_pointer = 0x1f84c;
  const uint8_t transaction[16] = {1, 2, 3, 4};
  assert(ax_stock_journal_acquire(parent, transaction) == 0);
  assert(native.takes == 1 && !native.gives && ax_stock_journal_quiescent(parent));
}

static void retained(const struct ax_stock_journal* parent,
                     const struct ax_stock_fs_borrow* child) {
  assert(parent->borrower == child && child->parent == parent && child->active == 1);
  assert(parent->busy == 1 && parent->journal.busy == 1 && parent->owner.busy == 1);
  assert(parent->lease_owned == 1 && parent->borrow_epoch == child->epoch && child->epoch);
  assert(!child->busy && !native.gives && !native.cache && !native.media);
  assert(ax_stock_journal_release(native.parent) == AX_REMOVAL_E_RECOVERY);
}

static void live_handles(struct ax_stock_fs_borrow* child) {
  child->directory_live = child->directory_open_attempted = 1;
  child->file_live = child->file_open_attempted = 1;
  child->directory_handle = 7;
  child->file_handle = 8;
}

static void lifecycle(void) {
  struct ax_stock_journal parent = {0};
  struct ax_stock_fs_borrow child = {0}, next = {0};
  acquire(&parent, &child);
  native.audit = 1;
  assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
  assert(child.epoch == 1 && native.takes == 1);
  assert(ax_stock_fs_borrow_check(&child) == 0);
  live_handles(&child);
  assert(ax_stock_fs_borrow_close_file(&child) == 0);
  assert(ax_stock_fs_borrow_close_directory(&child) == 0);
  assert(!child.file_live && !child.directory_live && native.closes == 2);
  uint32_t states = native.states;
  assert(ax_stock_fs_borrow_end(&child) == 0 && native.states == states + 1);
  assert(!parent.borrower && !parent.busy && !parent.journal.busy && !parent.owner.busy);
  assert(!child.active && child.initialized == 1 && child.epoch == 1 && child.parent == &parent);
  assert(parent.lease_owned == 1 && !native.gives && !native.cache && !native.media);
  assert(ax_stock_fs_borrow_begin(&child, &parent) == AX_REMOVAL_E_RECOVERY);
  assert(!parent.poisoned && !child.poisoned);
  native.child = &next;
  assert(ax_stock_fs_borrow_begin(&next, &parent) == 0 && next.epoch == 2);
  assert(ax_stock_fs_borrow_end(&next) == 0);
  native.audit = 0;
  assert(ax_stock_journal_release(&parent) == 0);
  assert(!parent.lease_owned && native.gives == 1 && native.cache == 1 && native.media == 1);
}

static void epoch_limit(void) {
  struct ax_stock_journal parent = {0};
  struct ax_stock_fs_borrow child = {0}, next = {0};
  acquire(&parent, &child);
  parent.borrow_epoch = UINT32_MAX - 1u;
  assert(ax_stock_fs_borrow_begin(&child, &parent) == 0 && child.epoch == UINT32_MAX);
  assert(ax_stock_fs_borrow_end(&child) == 0);
  uint32_t states = native.states;
  assert(ax_stock_fs_borrow_begin(&next, &parent) == AX_REMOVAL_E_RANGE);
  assert(parent.borrow_epoch == UINT32_MAX && !parent.borrower && !parent.poisoned);
  assert(!next.parent && !next.initialized && !next.poisoned && native.states == states);
}

static void reentry(void) {
  for (uint32_t action = 1; action <= 3; ++action) {
    for (uint32_t stage = 0; stage < 3; ++stage) {
      struct ax_stock_journal parent = {0};
      struct ax_stock_fs_borrow child = {0};
      acquire(&parent, &child);
      native.audit = 1;
      if (stage)
        assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
      native.reenter = action;
      int32_t status = stage == 0   ? ax_stock_fs_borrow_begin(&child, &parent)
                       : stage == 1 ? ax_stock_fs_borrow_check(&child)
                                    : ax_stock_fs_borrow_end(&child);
      assert(status == AX_REMOVAL_E_RECOVERY);
      assert(child.first_status == AX_REMOVAL_E_BUSY && parent.first_status == AX_REMOVAL_E_BUSY);
      retained(&parent, &child);
    }
  }
}

static void physical_lease_faults(void) {
  for (uint32_t stage = 0; stage < 3; ++stage) {
    for (uint32_t fault = 0; fault < 8; ++fault) {
      struct ax_stock_journal parent = {0};
      struct ax_stock_fs_borrow child = {0};
      acquire(&parent, &child);
      if (stage)
        assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
      switch (fault) {
      case 0:
        native.fail_state = 1;
        break;
      case 1:
        native.state.thread += 4;
        break;
      case 2:
        native.state.manager = 1;
        break;
      case 3:
        native.state.fs_pointer += 4;
        break;
      case 4:
        native.state.fs_count = 0;
        break;
      case 5:
        native.state.fs_count = 2;
        break;
      case 6:
        native.state.fs_owner += 4;
        break;
      case 7:
        native.state.nand_count = 1;
        native.state.nand_owner = native.state.thread;
        break;
      }
      int32_t status = stage == 0   ? ax_stock_fs_borrow_begin(&child, &parent)
                       : stage == 1 ? ax_stock_fs_borrow_check(&child)
                                    : ax_stock_fs_borrow_end(&child);
      assert(status == AX_REMOVAL_E_RECOVERY && child.poisoned && parent.poisoned);
      retained(&parent, &child);
    }
  }
}

static void exact_busy_fields(void) {
  for (uint32_t field = 0; field < 3; ++field) {
    for (uint32_t value = 0; value <= 2; value += 2) {
      struct ax_stock_journal parent = {0};
      struct ax_stock_fs_borrow child = {0};
      acquire(&parent, &child);
      assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
      uint32_t* busy = field == 0   ? &parent.busy
                       : field == 1 ? &parent.journal.busy
                                    : &parent.owner.busy;
      *busy = value;
      uint32_t states = native.states;
      assert(ax_stock_fs_borrow_check(&child) == AX_REMOVAL_E_RECOVERY);
      assert(native.states == states && *busy == value);
      assert(parent.borrower == &child && child.active && child.poisoned && parent.poisoned);
      assert(parent.lease_owned && !native.gives);
    }
  }
}

static void unpublished_conflicts(void) {
  for (uint32_t field = 0; field < 3; ++field) {
    struct ax_stock_journal parent = {0};
    struct ax_stock_fs_borrow child = {0};
    acquire(&parent, &child);
    uint32_t* busy = field == 0   ? &parent.busy
                     : field == 1 ? &parent.journal.busy
                                  : &parent.owner.busy;
    *busy = 1;
    uint32_t states = native.states;
    assert(ax_stock_fs_borrow_begin(&child, &parent) == AX_REMOVAL_E_BUSY);
    assert(*busy == 1 && !child.initialized && !child.parent && !child.poisoned);
    assert(!parent.poisoned && !parent.borrower && !parent.borrow_epoch && native.states == states);
  }
  struct ax_stock_journal parent = {0}, other = {0};
  struct ax_stock_fs_borrow child = {0};
  acquire(&parent, &child);
  assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
  other.initialized = other.lease_owned = other.owner.initialized = 1;
  uint32_t states = native.states;
  assert(ax_stock_fs_borrow_begin(&child, &other) == AX_REMOVAL_E_RECOVERY);
  assert(!parent.poisoned && !child.poisoned && !other.borrower && !other.borrow_epoch);
  assert(native.states == states);
  retained(&parent, &child);
}

static void identity_and_close_preconditions(void) {
  for (uint32_t fault = 0; fault < 8; ++fault) {
    struct ax_stock_journal parent = {0};
    struct ax_stock_fs_borrow child = {0};
    acquire(&parent, &child);
    assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
    live_handles(&child);
    switch (fault) {
    case 0:
      ++parent.borrow_epoch;
      break;
    case 1:
      child.epoch = 0;
      break;
    case 2:
      child.initialized = 2;
      break;
    case 3:
      child.active = 2;
      break;
    case 4:
      child.file_open_attempted = 0;
      break;
    case 5:
      child.file_handle = -1;
      break;
    case 6:
      child.file_live = 2;
      break;
    case 7:
      child.file_handle = child.directory_handle;
      break;
    }
    assert(ax_stock_fs_borrow_close_file(&child) == AX_REMOVAL_E_RECOVERY);
    assert(!native.closes && !child.file_close_attempted && child.file_live);
    assert(parent.borrower == &child && parent.lease_owned && child.poisoned && parent.poisoned);
    assert(!native.gives && !child.busy);
  }
}

static void close_after_poison(void) {
  struct ax_stock_journal parent = {0};
  struct ax_stock_fs_borrow child = {0};
  acquire(&parent, &child);
  assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
  live_handles(&child);
  assert(ax_stock_fs_borrow_poison(&child, AX_REMOVAL_E_IO) == AX_REMOVAL_E_IO);
  assert(ax_stock_fs_borrow_poison(&child, AX_REMOVAL_E_CONFLICT) == AX_REMOVAL_E_CONFLICT);
  assert(child.first_status == AX_REMOVAL_E_IO && parent.first_status == AX_REMOVAL_E_IO);
  assert(ax_stock_fs_borrow_close_file(&child) == 0);
  assert(ax_stock_fs_borrow_close_directory(&child) == 0);
  assert(child.poisoned && parent.poisoned && native.closes == 2);
  assert(ax_stock_fs_borrow_close_file(&child) == AX_REMOVAL_E_RECOVERY && native.closes == 2);
  assert(ax_stock_fs_borrow_end(&child) == AX_REMOVAL_E_RECOVERY);
  retained(&parent, &child);
}

static void substituted_parent(void) {
  /* A callback can violate the no-mutation contract. The original parent
   * must still be poisoned and retained; the replacement grants no authority. */
  for (uint32_t stage = 0; stage < 6; ++stage) {
    struct ax_stock_journal parent = {0}, replacement = {0};
    struct ax_stock_fs_borrow child = {0};
    acquire(&parent, &child);
    if (stage)
      assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
    if (stage >= 3)
      live_handles(&child);
    native.replacement = &replacement;
    if (stage == 4)
      native.replace_during_close = 1;
    else
      native.replace_at_state = native.states + (stage == 5 ? 2u : 1u);
    int32_t status = stage == 0   ? ax_stock_fs_borrow_begin(&child, &parent)
                     : stage == 1 ? ax_stock_fs_borrow_check(&child)
                     : stage == 2 ? ax_stock_fs_borrow_end(&child)
                                  : ax_stock_fs_borrow_close_file(&child);
    assert(status == AX_REMOVAL_E_RECOVERY && child.parent == &replacement);
    assert(child.poisoned == 1 && child.first_status == AX_REMOVAL_E_RECOVERY);
    assert(parent.poisoned == 1 && parent.first_status == AX_REMOVAL_E_RECOVERY);
    assert(parent.borrower == &child && parent.borrow_epoch == child.epoch && child.active == 1);
    assert(parent.busy == 1 && parent.journal.busy == 1 && parent.owner.busy == 1);
    assert(parent.lease_owned == 1 && !native.gives && !child.busy);
    assert(!replacement.poisoned && !replacement.first_status && !replacement.borrower &&
           !replacement.busy && !replacement.journal.busy && !replacement.owner.busy);
    assert(ax_stock_journal_release(&parent) == AX_REMOVAL_E_RECOVERY);
    if (stage >= 3) {
      assert(child.file_live == 1 && child.directory_live == 1);
      assert(native.closes == (stage >= 4 ? 1u : 0u));
      assert(child.file_close_attempted == (stage >= 4 ? 1u : 0u));
      assert(child.close_uncertain == (stage >= 4 ? 1u : 0u));
    }
  }
}

static void substituted_epoch(void) {
  for (uint32_t stage = 0; stage < 6; ++stage) {
    struct ax_stock_journal parent = {0};
    struct ax_stock_fs_borrow child = {0};
    acquire(&parent, &child);
    if (stage)
      assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
    if (stage >= 3)
      live_handles(&child);
    if (stage == 4)
      native.epoch_during_close = 1;
    else
      native.epoch_at_state = native.states + (stage == 5 ? 2u : 1u);
    int32_t status = stage == 0   ? ax_stock_fs_borrow_begin(&child, &parent)
                     : stage == 1 ? ax_stock_fs_borrow_check(&child)
                     : stage == 2 ? ax_stock_fs_borrow_end(&child)
                                  : ax_stock_fs_borrow_close_file(&child);
    assert(status == AX_REMOVAL_E_RECOVERY && child.epoch == 2 && parent.borrow_epoch == 2);
    assert(child.poisoned && parent.poisoned && child.first_status == AX_REMOVAL_E_RECOVERY);
    retained(&parent, &child);
    if (stage >= 3) {
      assert(child.file_live == 1 && child.directory_live == 1);
      assert(native.closes == (stage >= 4 ? 1u : 0u));
      assert(child.file_close_attempted == (stage >= 4 ? 1u : 0u));
      assert(child.close_uncertain == (stage >= 4 ? 1u : 0u));
    }
  }
}

static void native_io_scopes(void) {
  for (uint32_t fault = 0; fault < 5; ++fault) {
    struct ax_stock_journal parent = {0}, replacement = {0};
    struct ax_stock_fs_borrow child = {0};
    struct ax_stock_fs_io io = {0};
    acquire(&parent, &child);
    assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
    assert(ax_stock_fs_io_begin(&child, &io) == 0);
    assert(child.busy == 1 && io.active == 1 && io.parent == &parent && io.epoch == 1);
    if (fault == 1)
      child.parent = &replacement;
    if (fault == 2) {
      ++child.epoch;
      ++parent.borrow_epoch;
    }
    if (fault == 3)
      assert(ax_stock_fs_borrow_check(&child) == AX_REMOVAL_E_BUSY);
    int32_t status = ax_stock_fs_io_end(&io, fault == 4 ? AX_REMOVAL_E_IO : 0);
    assert(status == (fault == 0 ? 0 : fault == 4 ? AX_REMOVAL_E_IO : AX_REMOVAL_E_RECOVERY));
    assert(!child.busy && !io.active && !replacement.poisoned);
    uint32_t states = native.states;
    assert(ax_stock_fs_io_end(&io, 0) == AX_REMOVAL_E_ARGUMENT && states == native.states);
    if (fault) {
      assert(child.poisoned && parent.poisoned && parent.borrower == &child && parent.lease_owned);
      assert(parent.busy == 1 && parent.journal.busy == 1 && parent.owner.busy == 1);
    } else {
      assert(ax_stock_fs_borrow_end(&child) == 0);
    }
  }
}

static void uncertain_close(void) {
  for (uint32_t directory = 0; directory < 2; ++directory) {
    for (uint32_t after = 0; after < 2; ++after) {
      struct ax_stock_journal parent = {0};
      struct ax_stock_fs_borrow child = {0};
      acquire(&parent, &child);
      assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
      live_handles(&child);
      native.fail_close = !after;
      native.break_after_close = after;
      int32_t status = directory ? ax_stock_fs_borrow_close_directory(&child)
                                 : ax_stock_fs_borrow_close_file(&child);
      assert(status == (after ? AX_REMOVAL_E_RECOVERY : AX_REMOVAL_E_IO));
      assert(child.file_live == 1 && child.directory_live == 1 && child.close_uncertain == 1);
      assert(directory ? child.directory_close_attempted == 1 : child.file_close_attempted == 1);
      native.state.fs_count = 1;
      native.fail_close = native.break_after_close = 0;
      assert(ax_stock_fs_borrow_close_file(&child) == AX_REMOVAL_E_RECOVERY);
      assert(ax_stock_fs_borrow_close_directory(&child) == AX_REMOVAL_E_RECOVERY);
      assert(native.closes == 1);
      assert(ax_stock_fs_borrow_end(&child) == AX_REMOVAL_E_RECOVERY);
      retained(&parent, &child);
    }
  }
}

static void unknown_and_live_owners(void) {
  for (uint32_t unknown = 0; unknown < 2; ++unknown) {
    struct ax_stock_journal parent = {0};
    struct ax_stock_fs_borrow child = {0};
    acquire(&parent, &child);
    assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
    live_handles(&child);
    child.unknown_open_owner = unknown;
    if (unknown) {
      uint32_t states = native.states;
      assert(ax_stock_fs_borrow_close_file(&child) == AX_REMOVAL_E_RECOVERY);
      assert(ax_stock_fs_borrow_close_directory(&child) == AX_REMOVAL_E_RECOVERY);
      assert(!native.closes && native.states == states && !child.file_close_attempted &&
             !child.directory_close_attempted);
    }
    assert(ax_stock_fs_borrow_end(&child) == (unknown ? AX_REMOVAL_E_RECOVERY : AX_REMOVAL_E_BUSY));
    retained(&parent, &child);
  }
  struct ax_stock_journal parent = {0};
  struct ax_stock_fs_borrow child = {0};
  acquire(&parent, &child);
  assert(ax_stock_fs_borrow_begin(&child, &parent) == 0);
  live_handles(&child);
  native.change_handle = 1;
  assert(ax_stock_fs_borrow_close_file(&child) == AX_REMOVAL_E_RECOVERY);
  assert(!native.closes && !child.file_close_attempted && child.file_live);
  retained(&parent, &child);
}

int main(void) {
  lifecycle();
  epoch_limit();
  reentry();
  physical_lease_faults();
  exact_busy_fields();
  unpublished_conflicts();
  identity_and_close_preconditions();
  close_after_poison();
  substituted_parent();
  substituted_epoch();
  native_io_scopes();
  uncertain_close();
  unknown_and_live_owners();
  puts("Borrowed FS ownership fixture passed");
  return 0;
}
