#include "ax_removal_journal.h"
#include "private.h"

static int same(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static int same_slot(const struct ax_removal_slot* a, const struct ax_removal_slot* b) {
  return a->state == b->state && a->bytes == b->bytes && a->trailing == b->trailing &&
         same(a->wire, b->wire, 512);
}
static int same_pair(const struct ax_removal_snapshot* a, const struct ax_removal_snapshot* b) {
  return a->state == b->state && a->selected == b->selected &&
         same_slot(&a->slot[0], &b->slot[0]) && same_slot(&a->slot[1], &b->slot[1]);
}
static int zero(const uint8_t* bytes, uint32_t count) {
  uint32_t value = 0;
  while (count--)
    value |= *bytes++;
  return !value;
}
int32_t ax_removal_classify(struct ax_removal_snapshot* pair) {
  if (!pair)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_removal_record record[2];
  uint32_t present = 0, valid = 0;
  pair->selected = UINT32_MAX;
  for (uint32_t i = 0; i < 2; ++i) {
    const struct ax_removal_slot* s = &pair->slot[i];
    if (s->state < AX_REMOVAL_SLOT_ABSENT || s->state > AX_REMOVAL_SLOT_CORRUPT || s->bytes > 512 ||
        s->trailing > 256)
      return AX_REMOVAL_E_ARGUMENT;
    if (s->state == AX_REMOVAL_SLOT_ABSENT) {
      if (s->bytes || s->trailing || !zero(s->wire, 512))
        return AX_REMOVAL_E_ARGUMENT;
      continue;
    }
    ++present;
    if (s->state == AX_REMOVAL_SLOT_VALID) {
      if (s->bytes != 512 || s->trailing || ax_removal_decode(s->wire, 512, &record[i]))
        return AX_REMOVAL_E_ARGUMENT;
      ++valid;
      pair->selected = i;
    }
  }
  if (present != valid) {
    pair->state = AX_REMOVAL_PAIR_CORRUPT;
    pair->selected = UINT32_MAX;
  } else if (!present) {
    pair->state = AX_REMOVAL_PAIR_EMPTY;
  } else if (present == 1) {
    pair->state = AX_REMOVAL_PAIR_SINGLE;
  } else {
    const struct ax_removal_record *a = &record[0], *b = &record[1];
    pair->state = AX_REMOVAL_PAIR_CONFLICT;
    pair->selected = UINT32_MAX;
    if (a->generation == b->generation) {
      if (a->phase == AX_REMOVAL_TERMINAL_SEALED &&
          same(pair->slot[0].wire, pair->slot[1].wire, 512)) {
        pair->state = AX_REMOVAL_PAIR_TERMINAL_MIRROR;
        pair->selected = 0;
      }
    } else {
      uint32_t newer = a->generation > b->generation ? 0u : 1u;
      if (!ax_removal_chain(&record[1u - newer], &record[newer])) {
        pair->state = AX_REMOVAL_PAIR_CHAIN;
        pair->selected = newer;
      }
    }
  }
  return AX_REMOVAL_OK;
}
static int32_t read_slot(const struct ax_removal_backend* io, uint32_t index,
                         struct ax_removal_slot* slot) {
  axl_zero(slot, sizeof *slot);
  int32_t handle = io->open(io->user, index, 0);
  if (handle == AX_REMOVAL_E_ABSENT) {
    slot->state = AX_REMOVAL_SLOT_ABSENT;
    return AX_REMOVAL_OK;
  }
  if (handle < 0)
    return AX_REMOVAL_E_IO;
  int32_t count = io->read(io->user, handle, slot->wire, 512);
  int32_t result = AX_REMOVAL_OK;
  if (count < 0 || count > 512) {
    result = AX_REMOVAL_E_IO;
  } else {
    slot->bytes = (uint32_t)count;
    slot->state = AX_REMOVAL_SLOT_CORRUPT;
    if (count == 512) {
      uint8_t tail = 0;
      count = io->read(io->user, handle, &tail, 1);
      if (count < 0 || count > 1) {
        result = AX_REMOVAL_E_IO;
      } else {
        slot->trailing = count ? (uint32_t)tail + 1u : 0;
        struct ax_removal_record record;
        if (!count && !ax_removal_decode(slot->wire, 512, &record))
          slot->state = AX_REMOVAL_SLOT_VALID;
      }
    }
  }
  if (io->close(io->user, handle))
    result = AX_REMOVAL_E_IO;
  return result;
}
static int32_t read_pair(const struct ax_removal_backend* io, struct ax_removal_snapshot* pair) {
  axl_zero(pair, sizeof *pair);
  int32_t result = read_slot(io, 0, &pair->slot[0]);
  if (!result)
    result = read_slot(io, 1, &pair->slot[1]);
  if (!result)
    result = ax_removal_classify(pair);
  return result;
}
static int32_t load(const struct ax_removal_backend* io, struct ax_removal_snapshot* pair) {
  struct ax_removal_snapshot again;
  int32_t result = read_pair(io, pair);
  if (!result && io->sync(io->user))
    result = AX_REMOVAL_E_IO;
  if (!result)
    result = read_pair(io, &again);
  if (!result && !same_pair(pair, &again))
    result = AX_REMOVAL_E_STALE;
  return result;
}
static int32_t enter(struct ax_removal_journal* journal, struct ax_removal_backend* backend) {
  if (!journal)
    return AX_REMOVAL_E_ARGUMENT;
  if (journal->busy)
    return AX_REMOVAL_E_BUSY;
  *backend = journal->backend;
  if (!backend->open || !backend->read || !backend->write || !backend->close || !backend->sync)
    return AX_REMOVAL_E_ARGUMENT;
  journal->busy = 1;
  return AX_REMOVAL_OK;
}
int32_t ax_removal_inspect(struct ax_removal_journal* journal, struct ax_removal_snapshot* out) {
  if (!out)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_removal_backend io;
  int32_t result = enter(journal, &io);
  if (result)
    return result;
  struct ax_removal_snapshot pair;
  result = load(&io, &pair);
  if (!result)
    *out = pair;
  journal->busy = 0;
  return result;
}
static int32_t healthy(const struct ax_removal_snapshot* pair) {
  if (pair->state == AX_REMOVAL_PAIR_CONFLICT)
    return AX_REMOVAL_E_CONFLICT;
  return pair->state == AX_REMOVAL_PAIR_CHAIN || pair->state == AX_REMOVAL_PAIR_TERMINAL_MIRROR
             ? AX_REMOVAL_OK
             : AX_REMOVAL_E_RECOVERY;
}
/* All buffers are owned local copies, including expected bytes and callbacks. */
static int32_t store(const struct ax_removal_backend* io, struct ax_removal_snapshot* pair,
                     uint32_t index, const uint8_t wire[512]) {
  int32_t handle = io->open(io->user, index, 1);
  if (handle < 0)
    return AX_REMOVAL_E_IO;
  int32_t result = io->write(io->user, handle, wire, 512) == 512 ? AX_REMOVAL_OK : AX_REMOVAL_E_IO;
  if (io->close(io->user, handle))
    result = AX_REMOVAL_E_IO;
  struct ax_removal_slot check;
  if (!result)
    result = read_slot(io, index, &check);
  if (!result && (check.state != AX_REMOVAL_SLOT_VALID || check.bytes != 512 || check.trailing ||
                  !same(check.wire, wire, 512)))
    result = AX_REMOVAL_E_STALE;
  if (!result && io->sync(io->user))
    result = AX_REMOVAL_E_IO;
  if (result)
    return result;
  pair->slot[index] = check;
  result = ax_removal_classify(pair);
  struct ax_removal_snapshot again;
  if (!result)
    result = read_pair(io, &again);
  if (!result && !same_pair(pair, &again))
    result = AX_REMOVAL_E_STALE;
  return result;
}
int32_t ax_removal_start(struct ax_removal_journal* journal,
                         const struct ax_removal_record* initial, struct ax_removal_snapshot* out) {
  if (!initial || !out)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_removal_record record = *initial;
  uint8_t wire[512];
  int32_t result = ax_removal_encode(&record, wire);
  if (result)
    return result;
  if (record.generation != 1 || record.phase != AX_REMOVAL_PREPARING)
    return AX_REMOVAL_E_TRANSITION;
  struct ax_removal_backend io;
  result = enter(journal, &io);
  if (result)
    return result;
  struct ax_removal_snapshot pair;
  result = load(&io, &pair);
  if (!result && pair.state != AX_REMOVAL_PAIR_EMPTY)
    result = AX_REMOVAL_E_RECOVERY;
  if (!result)
    result = store(&io, &pair, 0, wire);
  if (!result) {
    ax_removal_digest(wire, record.hash[AX_REMOVAL_PREVIOUS_RECORD]);
    record.generation = 2;
    result = ax_removal_encode(&record, wire);
  }
  if (!result)
    result = store(&io, &pair, 1, wire);
  if (!result)
    *out = pair;
  journal->busy = 0;
  return result;
}
int32_t ax_removal_finish_initial(struct ax_removal_journal* journal,
                                  const struct ax_removal_snapshot* expected,
                                  const struct ax_removal_record* initial,
                                  struct ax_removal_snapshot* out) {
  if (!expected || !initial || !out)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_removal_snapshot pair = *expected;
  struct ax_removal_record record = *initial;
  uint8_t wire[512];
  int32_t result = ax_removal_encode(&record, wire);
  if (result)
    return result;
  if (record.generation != 1 || record.phase != AX_REMOVAL_PREPARING || record.status ||
      pair.state != AX_REMOVAL_PAIR_SINGLE || pair.selected != 0 ||
      pair.slot[0].state != AX_REMOVAL_SLOT_VALID || pair.slot[0].bytes != 512 ||
      pair.slot[0].trailing || pair.slot[1].state != AX_REMOVAL_SLOT_ABSENT || pair.slot[1].bytes ||
      pair.slot[1].trailing || !zero(pair.slot[1].wire, 512) || !same(pair.slot[0].wire, wire, 512))
    return AX_REMOVAL_E_RECOVERY;
  struct ax_removal_backend io;
  result = enter(journal, &io);
  if (result)
    return result;
  struct ax_removal_snapshot actual;
  result = load(&io, &actual);
  if (!result && !same_pair(&pair, &actual))
    result = AX_REMOVAL_E_STALE;
  if (!result) {
    ax_removal_digest(wire, record.hash[AX_REMOVAL_PREVIOUS_RECORD]);
    record.generation = 2;
    result = ax_removal_encode(&record, wire);
  }
  if (!result)
    result = store(&io, &actual, 1, wire);
  if (!result)
    *out = actual;
  journal->busy = 0;
  return result;
}
int32_t ax_removal_publish(struct ax_removal_journal* journal,
                           const struct ax_removal_snapshot* expected,
                           const struct ax_removal_record* next,
                           const struct ax_removal_evidence* proof,
                           struct ax_removal_snapshot* out) {
  if (!expected || !next || !out)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_removal_snapshot pair = *expected;
  struct ax_removal_record following = *next;
  struct ax_removal_evidence evidence = {0};
  if (proof)
    evidence = *proof;
  uint8_t wire[512];
  int32_t result = ax_removal_encode(&following, wire);
  if (result)
    return result;
  struct ax_removal_backend io;
  result = enter(journal, &io);
  if (result)
    return result;
  struct ax_removal_snapshot actual;
  result = load(&io, &actual);
  if (!result)
    result = healthy(&actual);
  if (!result && !same_pair(&pair, &actual))
    result = AX_REMOVAL_E_STALE;
  struct ax_removal_record previous;
  if (!result)
    result = ax_removal_decode(actual.slot[actual.selected].wire, 512, &previous);
  if (!result)
    result = ax_removal_transition(&previous, &following, &evidence);
  if (!result)
    result = store(&io, &actual, 1u - actual.selected, wire);
  if (!result)
    *out = actual;
  journal->busy = 0;
  return result;
}
int32_t ax_removal_mirror_terminal(struct ax_removal_journal* journal,
                                   const struct ax_removal_snapshot* expected,
                                   struct ax_removal_snapshot* out) {
  if (!expected || !out)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_removal_snapshot pair = *expected;
  struct ax_removal_backend io;
  int32_t result = enter(journal, &io);
  if (result)
    return result;
  struct ax_removal_snapshot actual;
  result = load(&io, &actual);
  if (!result)
    result = healthy(&actual);
  if (!result && !same_pair(&pair, &actual))
    result = AX_REMOVAL_E_STALE;
  struct ax_removal_record record;
  if (!result)
    result = ax_removal_decode(actual.slot[actual.selected].wire, 512, &record);
  if (!result && record.phase != AX_REMOVAL_TERMINAL_SEALED)
    result = AX_REMOVAL_E_TRANSITION;
  if (!result && actual.state != AX_REMOVAL_PAIR_TERMINAL_MIRROR)
    result = store(&io, &actual, 1u - actual.selected, actual.slot[actual.selected].wire);
  if (!result)
    *out = actual;
  journal->busy = 0;
  return result;
}
