#include "ax_stock_fs_borrow.h"
#include "stock_fs_borrow_internal.h"
#include "stock_journal_native.h"

/* Only the synchronous operation guard is cleared on failure. Publication,
 * epochs, the parent's three reservations and every uncertain handle remain. */
static int32_t poison(struct ax_stock_fs_borrow* child, struct ax_stock_journal* parent,
                      int32_t status) {
  if (!child)
    return AX_REMOVAL_E_ARGUMENT;
  if (!status)
    status = AX_REMOVAL_E_RECOVERY;
  if (!child->poisoned)
    child->first_status = status;
  child->poisoned = 1;
  if (parent) {
    if (!parent->poisoned)
      parent->first_status = status;
    parent->poisoned = 1;
  }
  return status;
}

int32_t ax_stock_fs_borrow_poison(struct ax_stock_fs_borrow* child, int32_t status) {
  return poison(child, child ? child->parent : 0, status);
}

int32_t ax_stock_fs_retain_error(struct ax_stock_fs_borrow* child, struct ax_stock_journal* parent,
                                 int32_t status) {
  return poison(child, parent, status);
}

static uint32_t fresh(const struct ax_stock_fs_borrow* child) {
  return !child->parent && !child->initialized && !child->active && !child->busy &&
         !child->poisoned && !child->epoch && !child->directory_live &&
         !child->directory_open_attempted && !child->directory_close_attempted &&
         !child->file_live && !child->file_open_attempted && !child->file_close_attempted &&
         !child->unknown_open_owner && !child->close_uncertain && !child->scope_live &&
         !child->directory_handle && !child->file_handle && !child->first_status;
}

/* Check again after each native callback: the shared lease primitive checks
 * identity before its state callback. A callback must not change our binding. */
static uint32_t bound(const struct ax_stock_fs_borrow* child,
                      const struct ax_stock_journal* parent) {
  return parent && child->parent == parent && child->initialized == 1 && child->active == 1 &&
         child->epoch && parent->initialized == 1 && parent->lease_owned == 1 &&
         parent->borrower == child && parent->borrow_epoch == child->epoch && parent->busy == 1 &&
         parent->journal.busy == 1 && parent->owner.busy == 1 && parent->owner.initialized == 1 &&
         !parent->directory_live && !parent->file_live && !parent->unknown_open_owner &&
         !parent->owner.logical_live && !parent->owner.physical_live &&
         !parent->owner.unknown_open_owner;
}

static int32_t lease(struct ax_stock_fs_borrow* child, struct ax_stock_journal* parent) {
  if (!bound(child, parent) || child->busy != 1)
    return poison(child, parent, AX_REMOVAL_E_RECOVERY);
  uint32_t epoch = child->epoch;
  int32_t status = ax_stock_journal_check_lease(parent, child);
  if (status || child->epoch != epoch || !bound(child, parent) || child->busy != 1)
    return poison(child, parent, status ? status : AX_REMOVAL_E_RECOVERY);
  return 0;
}

static uint32_t healthy(const struct ax_stock_fs_borrow* child) {
  return !child->poisoned && !child->parent->poisoned && !child->parent->owner.poisoned &&
         !child->unknown_open_owner && !child->close_uncertain;
}

static int32_t enter(struct ax_stock_fs_borrow* child, uint32_t closing) {
  if (!child)
    return AX_REMOVAL_E_ARGUMENT;
  if (child->busy)
    return ax_stock_fs_borrow_poison(child, AX_REMOVAL_E_BUSY);
  if (!bound(child, child->parent) || (!closing && !healthy(child)))
    return ax_stock_fs_borrow_poison(child, AX_REMOVAL_E_RECOVERY);
  child->busy = 1;
  return 0;
}

int32_t ax_stock_fs_io_begin(struct ax_stock_fs_borrow* child, struct ax_stock_fs_io* io) {
  if (!io || io->child || io->parent || io->epoch || io->active)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = enter(child, 0);
  if (status)
    return status;
  io->child = child;
  io->parent = child->parent;
  io->epoch = child->epoch;
  io->active = 1;
  status = lease(child, io->parent);
  if (!status && (child->epoch != io->epoch || !healthy(child)))
    status = poison(child, io->parent, AX_REMOVAL_E_RECOVERY);
  if (status) {
    child->busy = 0;
    io->active = 0;
  }
  return status;
}

int32_t ax_stock_fs_io_end(struct ax_stock_fs_io* io, int32_t status) {
  if (!io || io->active != 1 || !io->child || !io->parent)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_stock_fs_borrow* child = io->child;
  if (status)
    poison(child, io->parent, status);
  int32_t checked = child->epoch == io->epoch ? lease(child, io->parent)
                                              : poison(child, io->parent, AX_REMOVAL_E_RECOVERY);
  if (!checked && !status && !healthy(child))
    checked = poison(child, io->parent, AX_REMOVAL_E_RECOVERY);
  child->busy = 0;
  io->active = 0;
  return status ? status : checked;
}

int32_t ax_stock_fs_borrow_begin(struct ax_stock_fs_borrow* child,
                                 struct ax_stock_journal* parent) {
  if (!child || !parent)
    return AX_REMOVAL_E_ARGUMENT;
  /* No child or parent mutations, or native callbacks, before publication.
   * In particular a competing begin cannot poison the incumbent borrower. */
  if (parent->borrower || parent->busy || parent->journal.busy || parent->owner.busy)
    return AX_REMOVAL_E_BUSY;
  if (!fresh(child) || parent->initialized != 1 || parent->lease_owned != 1 ||
      parent->owner.initialized != 1 || !ax_stock_journal_quiescent(parent))
    return AX_REMOVAL_E_RECOVERY;
  if (parent->borrow_epoch == UINT32_MAX)
    return AX_REMOVAL_E_RANGE;
  child->parent = parent;
  child->initialized = child->active = child->busy = 1;
  child->epoch = parent->borrow_epoch + 1u;
  child->directory_handle = child->file_handle = -1;
  parent->borrow_epoch = child->epoch;
  parent->borrower = child;
  parent->busy = parent->journal.busy = parent->owner.busy = 1;
  int32_t status = lease(child, parent);
  if (!status && !healthy(child))
    status = ax_stock_fs_borrow_poison(child, AX_REMOVAL_E_RECOVERY);
  child->busy = 0;
  return status;
}

int32_t ax_stock_fs_borrow_check(struct ax_stock_fs_borrow* child) {
  int32_t status = enter(child, 0);
  if (status)
    return status;
  status = lease(child, child->parent);
  if (!status && !healthy(child))
    status = ax_stock_fs_borrow_poison(child, AX_REMOVAL_E_RECOVERY);
  child->busy = 0;
  return status;
}

int32_t ax_stock_fs_borrow_end(struct ax_stock_fs_borrow* child) {
  int32_t status = enter(child, 0);
  if (status)
    return status;
  if (child->directory_live || child->file_live || child->scope_live)
    status = ax_stock_fs_borrow_poison(child, AX_REMOVAL_E_BUSY);
  else
    status = lease(child, child->parent);
  /* Reentry may have poisoned the scope while the physical state was read. */
  if (!status &&
      (!healthy(child) || child->directory_live || child->file_live || child->scope_live))
    status = ax_stock_fs_borrow_poison(child, AX_REMOVAL_E_RECOVERY);
  if (!status) {
    child->parent->borrower = 0;
    child->parent->busy = child->parent->journal.busy = child->parent->owner.busy = 0;
    child->active = 0;
  }
  child->busy = 0;
  return status;
}

static int32_t close_handle(struct ax_stock_fs_borrow* child, uint32_t directory) {
  int32_t status = enter(child, 1);
  if (status)
    return status;
  /* Preserve the authority captured before either native callback. A corrupt
   * child->parent must never redirect poison or authorize another close. */
  struct ax_stock_journal* parent = child->parent;
  uint32_t* live = directory ? &child->directory_live : &child->file_live;
  uint32_t* attempted =
      directory ? &child->directory_close_attempted : &child->file_close_attempted;
  uint32_t opened = directory ? child->directory_open_attempted : child->file_open_attempted;
  int32_t* handle = directory ? &child->directory_handle : &child->file_handle;
  int32_t owned_handle = *handle;
  uint32_t epoch = child->epoch;
  if (child->unknown_open_owner || child->close_uncertain || *live != 1 || opened != 1 ||
      *attempted || *handle < 0)
    status = poison(child, parent, AX_REMOVAL_E_RECOVERY);
  else
    status = lease(child, parent);
  if (!status && (child->unknown_open_owner || child->close_uncertain || *live != 1 ||
                  (directory ? child->directory_open_attempted : child->file_open_attempted) != 1 ||
                  *attempted || *handle != owned_handle ||
                  (child->directory_live && child->file_live &&
                   child->directory_handle == child->file_handle)))
    status = poison(child, parent, AX_REMOVAL_E_RECOVERY);
  if (!status) {
    /* Consume the attempt before invoking original code. Neither a failed
     * close nor a lost lease after a successful result can be retried. */
    *attempted = 1;
    if (ax_sj_close(owned_handle))
      status = poison(child, parent, AX_REMOVAL_E_IO);
    else
      status = child->epoch == epoch ? lease(child, parent)
                                     : poison(child, parent, AX_REMOVAL_E_RECOVERY);
    if (!status && (child->unknown_open_owner || child->close_uncertain || *live != 1 ||
                    *attempted != 1 || *handle != owned_handle))
      status = poison(child, parent, AX_REMOVAL_E_RECOVERY);
    if (status)
      child->close_uncertain = 1;
    else {
      *live = 0;
      *handle = -1;
    }
  }
  child->busy = 0;
  return status;
}

int32_t ax_stock_fs_borrow_close_file(struct ax_stock_fs_borrow* child) {
  return close_handle(child, 0);
}

int32_t ax_stock_fs_borrow_close_directory(struct ax_stock_fs_borrow* child) {
  return close_handle(child, 1);
}
