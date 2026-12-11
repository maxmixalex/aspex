#include "ax_removal_journal.h"
#include "private.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int equal(const void* a, const void* b, size_t size) {
  return memcmp(a, b, size) == 0;
}
static void binding(struct ax_removal_record* r, uint32_t index, uint8_t value) {
  for (uint32_t i = 0; i < 32; ++i)
    r->hash[index][i] = value;
}
static struct ax_removal_record initial(void) {
  struct ax_removal_record r = {
      .generation = 1, .phase = AX_REMOVAL_PREPARING, .operation = 1, .boot_sequence = 7};
  for (uint32_t i = 0; i < 16; ++i)
    r.transaction[i] = (uint8_t)(i + 1);
  const uint32_t first[] = {4, 5, 6, 8};
  for (uint32_t i = 0; i < 4; ++i)
    binding(&r, first[i], (uint8_t)(first[i] + 1));
  assert(ax_removal_validate(&r) == 0);
  return r;
}
static struct ax_removal_record next(const struct ax_removal_record* a) {
  struct ax_removal_record b = *a;
  uint8_t wire[512];
  assert(ax_removal_encode(a, wire) == 0);
  ax_removal_digest(wire, b.hash[AX_REMOVAL_PREVIOUS_RECORD]);
  ++b.generation;
  return b;
}
static struct ax_removal_record records[32];
static uint32_t record_count;
static void append(const struct ax_removal_record* r, uint32_t proof_kind) {
  assert(record_count < 32);
  if (record_count) {
    const struct ax_removal_record* old = &records[record_count - 1];
    struct ax_removal_evidence proof = {.kind = proof_kind};
    if (proof_kind)
      axl_copy(proof.digest,
               old->hash[proof_kind == AX_REMOVAL_EVIDENCE_ACTION ? AX_REMOVAL_PENDING_ACTION
                                                                  : AX_REMOVAL_EXPECTED_CAPSULE],
               32);
    assert(ax_removal_chain(old, r) == 0);
    assert(ax_removal_transition(old, r, &proof) == 0);
    if (proof_kind)
      assert(ax_removal_transition(old, r, 0) == AX_REMOVAL_E_TRANSITION);
  }
  records[record_count++] = *r;
}
static void fixtures(void) {
  struct ax_removal_record r = initial();
  append(&r, 0);
  r = next(&r);
  append(&r, 0);
  r = next(&r);
  r.phase = AX_REMOVAL_CAPTURED;
  r.capture_sequence = 9;
  r.total = 4;
  r.typed = 2;
  for (uint32_t i = 0; i < 3; ++i)
    binding(&r, i, (uint8_t)(i + 1));
  append(&r, 0);
  r = next(&r);
  r.phase = AX_REMOVAL_BACKUP_VERIFIED;
  binding(&r, AX_REMOVAL_BACKUP_RECEIPT, 4);
  append(&r, 0);
  r = next(&r);
  r.phase = AX_REMOVAL_AUTHORIZED;
  binding(&r, AX_REMOVAL_INITIAL_AUTHORIZATION, 10);
  append(&r, 0);
  for (uint32_t i = 0; i < 2; ++i) {
    r = next(&r);
    r.phase = AX_REMOVAL_APPLYING;
    binding(&r, AX_REMOVAL_PENDING_ACTION, (uint8_t)(0xa0u + i));
    append(&r, 0);
    r = next(&r);
    binding(&r, AX_REMOVAL_PENDING_ACTION, 0);
    ++r.cursor;
    append(&r, AX_REMOVAL_EVIDENCE_ACTION);
  }
  r = next(&r);
  r.phase = AX_REMOVAL_DATA_VERIFIED;
  binding(&r, AX_REMOVAL_TERMINAL_INVENTORY, 11);
  append(&r, 0);
  r = next(&r);
  r.phase = AX_REMOVAL_FINAL_PURGE_READY;
  binding(&r, AX_REMOVAL_EXPECTED_CAPSULE, 8);
  append(&r, 0);
  for (uint32_t i = 2; i < 4; ++i) {
    r = next(&r);
    r.phase = AX_REMOVAL_FINAL_PURGING;
    binding(&r, AX_REMOVAL_PENDING_ACTION, (uint8_t)(0xa0u + i));
    append(&r, i == 2 ? AX_REMOVAL_EVIDENCE_CAPSULE : 0);
    r = next(&r);
    binding(&r, AX_REMOVAL_PENDING_ACTION, 0);
    ++r.cursor;
    append(&r, AX_REMOVAL_EVIDENCE_ACTION);
  }
  r = next(&r);
  r.phase = AX_REMOVAL_TERMINAL_SEALED;
  append(&r, 0);
}

struct handle {
  uint32_t live, slot, writing, position;
};
struct backend {
  uint8_t cache[2][513], durable[2][513];
  int32_t length[2], saved_length[2];
  struct handle handles[4];
  uint32_t event, fail_at, writes, syncs, sync_fail, mutate_sync, opens, closes;
  uint32_t torn_durable;
  int32_t write_limit, read_limit;
  struct ax_removal_journal* reenter;
  struct ax_removal_snapshot* mutate_request;
  uint32_t reentries;
};
static int fault(struct backend* b) {
  if (b->reenter) {
    struct ax_removal_snapshot out;
    axl_zero(&out, sizeof out);
    out.state = 0xdead;
    assert(ax_removal_inspect(b->reenter, &out) == AX_REMOVAL_E_BUSY);
    assert(out.state == 0xdead);
    ++b->reentries;
  }
  if (b->mutate_request) {
    axl_zero(b->mutate_request, sizeof *b->mutate_request);
    b->mutate_request = 0;
  }
  return ++b->event == b->fail_at;
}
static int32_t io_open(void* user, uint32_t slot, uint32_t write) {
  struct backend* b = user;
  assert(slot < 2 && write <= 1);
  if (fault(b))
    return AX_REMOVAL_E_IO;
  if (!write && b->length[slot] < 0)
    return AX_REMOVAL_E_ABSENT;
  for (uint32_t i = 0; i < 4; ++i) {
    if (!b->handles[i].live) {
      b->handles[i] = (struct handle){.live = 1, .slot = slot, .writing = write};
      if (write)
        b->length[slot] = 0;
      ++b->opens;
      return (int32_t)i;
    }
  }
  assert(0);
  return AX_REMOVAL_E_IO;
}
static int32_t io_read(void* user, int32_t fd, void* output, uint32_t bytes) {
  struct backend* b = user;
  assert(fd >= 0 && fd < 4);
  struct handle* h = &b->handles[fd];
  assert(h->live && !h->writing);
  if (fault(b))
    return AX_REMOVAL_E_IO;
  uint32_t available = (uint32_t)b->length[h->slot] - h->position;
  uint32_t take = bytes < available ? bytes : available;
  if (b->read_limit >= 0 && take > (uint32_t)b->read_limit)
    take = (uint32_t)b->read_limit;
  axl_copy(output, b->cache[h->slot] + h->position, take);
  h->position += take;
  return (int32_t)take;
}
static int32_t io_write(void* user, int32_t fd, const void* input, uint32_t bytes) {
  struct backend* b = user;
  assert(fd >= 0 && fd < 4 && bytes == 512);
  struct handle* h = &b->handles[fd];
  assert(h->live && h->writing && !h->position);
  if (fault(b))
    return AX_REMOVAL_E_IO;
  uint32_t take = b->write_limit < 0 ? bytes : (uint32_t)b->write_limit;
  assert(take <= bytes);
  axl_copy(b->cache[h->slot], input, take);
  b->length[h->slot] = (int32_t)take;
  if (b->torn_durable) {
    axl_copy(b->durable[h->slot], input, take);
    b->saved_length[h->slot] = (int32_t)take;
  }
  h->position += take;
  ++b->writes;
  return (int32_t)take;
}
static int32_t io_close(void* user, int32_t fd) {
  struct backend* b = user;
  assert(fd >= 0 && fd < 4 && b->handles[fd].live);
  b->handles[fd].live = 0;
  ++b->closes;
  return fault(b) ? AX_REMOVAL_E_IO : 0;
}
static int32_t io_sync(void* user) {
  struct backend* b = user;
  ++b->syncs;
  if (fault(b) || b->sync_fail)
    return AX_REMOVAL_E_IO;
  if (b->mutate_sync)
    b->cache[0][0] ^= 1;
  axl_copy(b->durable, b->cache, sizeof b->durable);
  for (uint32_t i = 0; i < 2; ++i)
    b->saved_length[i] = b->length[i];
  return 0;
}
static struct ax_removal_journal journal(struct backend* b) {
  return (struct ax_removal_journal){.backend = {.user = b,
                                                 .open = io_open,
                                                 .read = io_read,
                                                 .write = io_write,
                                                 .close = io_close,
                                                 .sync = io_sync}};
}
static void reset(struct backend* b) {
  axl_zero(b, sizeof *b);
  b->length[0] = b->length[1] = b->saved_length[0] = b->saved_length[1] = -1;
  b->write_limit = b->read_limit = -1;
}
static void closed(const struct backend* b) {
  assert(b->opens == b->closes);
  for (uint32_t i = 0; i < 4; ++i)
    assert(!b->handles[i].live);
}
static void seed(struct backend* b, uint32_t first, uint32_t second) {
  reset(b);
  assert(ax_removal_encode(&records[first], b->cache[0]) == 0);
  assert(ax_removal_encode(&records[second], b->cache[1]) == 0);
  b->length[0] = b->length[1] = 512;
  assert(io_sync(b) == 0);
  b->event = b->syncs = 0;
}
static void faults(void) {
  struct backend b;
  reset(&b);
  struct ax_removal_journal j = journal(&b);
  struct ax_removal_snapshot pair;
  assert(ax_removal_inspect(&j, &pair) == 0 && pair.state == AX_REMOVAL_PAIR_EMPTY);
  assert(ax_removal_start(&j, &records[0], &pair) == 0);
  assert(pair.state == AX_REMOVAL_PAIR_CHAIN && pair.selected == 1);
  assert(equal(pair.slot[0].wire, b.durable[0], 512));
  assert(ax_removal_start(&j, &records[0], &pair) == AX_REMOVAL_E_RECOVERY);
  assert(ax_removal_mirror_terminal(&j, &pair, &pair) == AX_REMOVAL_E_TRANSITION);
  for (uint32_t i = 2; i < record_count; ++i) {
    struct ax_removal_evidence proof = {0};
    const struct ax_removal_record* old = &records[i - 1];
    if (records[i].cursor > old->cursor) {
      proof.kind = AX_REMOVAL_EVIDENCE_ACTION;
      axl_copy(proof.digest, old->hash[AX_REMOVAL_PENDING_ACTION], 32);
    } else if (old->phase == AX_REMOVAL_FINAL_PURGE_READY) {
      proof.kind = AX_REMOVAL_EVIDENCE_CAPSULE;
      axl_copy(proof.digest, old->hash[AX_REMOVAL_EXPECTED_CAPSULE], 32);
    }
    assert(ax_removal_publish(&j, &pair, &records[i], &proof, &pair) == 0);
  }
  assert(ax_removal_mirror_terminal(&j, &pair, &pair) == 0);
  assert(pair.state == AX_REMOVAL_PAIR_TERMINAL_MIRROR);
  uint32_t writes = b.writes;
  assert(ax_removal_mirror_terminal(&j, &pair, &pair) == 0 && b.writes == writes);
  closed(&b);

  /* Every callback cut in start/publication/mirror/inspection, including close
   * and post-sync read. No error may clobber the caller's previous snapshot. */
  for (uint32_t operation = 0; operation < 5; ++operation) {
    uint32_t events = 0;
    for (uint32_t failure = 0; failure <= events; ++failure) {
      if (operation == 4) {
        reset(&b);
        assert(!ax_removal_encode(&records[0], b.cache[0]));
        b.length[0] = 512;
        assert(!io_sync(&b));
        b.event = b.syncs = 0;
      } else if (operation)
        seed(&b, operation == 2 ? record_count - 2u : 0u, operation == 2 ? record_count - 1u : 1u);
      else
        reset(&b);
      j = journal(&b);
      if (operation)
        assert(ax_removal_inspect(&j, &pair) == 0);
      struct ax_removal_snapshot output = {0};
      output.state = 0xcafe;
      b.event = 0;
      b.fail_at = failure;
      int32_t result = operation == 4   ? ax_removal_finish_initial(&j, &pair, &records[0], &output)
                       : operation == 3 ? ax_removal_inspect(&j, &output)
                       : operation == 2 ? ax_removal_mirror_terminal(&j, &pair, &output)
                       : operation == 1 ? ax_removal_publish(&j, &pair, &records[2], 0, &output)
                                        : ax_removal_start(&j, &records[0], &output);
      if (!failure) {
        assert(!result);
        events = b.event;
      } else {
        assert(result && output.state == 0xcafe && !j.busy);
      }
      closed(&b);
      if (operation == 4)
        assert(equal(b.durable[0], pair.slot[0].wire, 512));
      else if (operation)
        assert(equal(b.durable[1], pair.slot[1].wire, 512));
      /* Independent restart sees only durable media, never readable cache. */
      struct backend cold = b;
      cold.fail_at = 0;
      axl_copy(cold.cache, cold.durable, sizeof cold.cache);
      for (uint32_t slot = 0; slot < 2; ++slot)
        cold.length[slot] = cold.saved_length[slot];
      struct ax_removal_journal restarted = journal(&cold);
      struct ax_removal_snapshot cold_pair;
      assert(ax_removal_inspect(&restarted, &cold_pair) == 0);
      assert(cold_pair.state == AX_REMOVAL_PAIR_EMPTY ||
             cold_pair.state == AX_REMOVAL_PAIR_SINGLE ||
             cold_pair.state == AX_REMOVAL_PAIR_CHAIN ||
             cold_pair.state == AX_REMOVAL_PAIR_TERMINAL_MIRROR);
      closed(&cold);
      b.fail_at = 0;
      assert(ax_removal_inspect(&j, &output) == 0);
      assert(!j.busy);
      closed(&b);
    }
    assert(events >= 17 && events < 100);
    printf("operation %u: %u callback interruption points\n", operation, events);
  }
  /* Every partial write leaves old durable current bytes intact. */
  for (uint32_t cut = 0; cut < 512; ++cut) {
    seed(&b, 0, 1);
    j = journal(&b);
    assert(ax_removal_inspect(&j, &pair) == 0);
    b.write_limit = (int32_t)cut;
    b.torn_durable = 1;
    assert(ax_removal_publish(&j, &pair, &records[2], 0, &pair) == AX_REMOVAL_E_IO);
    assert(equal(b.durable[1], pair.slot[1].wire, 512));
    b.write_limit = -1;
    assert(ax_removal_inspect(&j, &pair) == 0 && pair.state == AX_REMOVAL_PAIR_CORRUPT);
    uint32_t before = b.writes;
    assert(ax_removal_publish(&j, &pair, &records[2], 0, &pair) == AX_REMOVAL_E_RECOVERY);
    assert(b.writes == before);
    closed(&b);
  }
  /* Readable cached candidate cannot bypass a continuing failed sync barrier. */
  seed(&b, 0, 1);
  j = journal(&b);
  assert(ax_removal_inspect(&j, &pair) == 0);
  assert(ax_removal_encode(&records[2], b.cache[0]) == 0);
  b.sync_fail = 1;
  assert(ax_removal_inspect(&j, &pair) == AX_REMOVAL_E_IO);
  assert(ax_removal_publish(&j, &pair, &records[2], 0, &pair) == AX_REMOVAL_E_IO);
  assert(b.writes == 0);
  b.sync_fail = 0;
  struct ax_removal_snapshot newer;
  assert(ax_removal_inspect(&j, &newer) == 0 && newer.selected == 0);
  assert(ax_removal_publish(&j, &pair, &records[2], 0, &pair) == AX_REMOVAL_E_STALE);
  b.mutate_sync = 1;
  assert(ax_removal_inspect(&j, &newer) == AX_REMOVAL_E_STALE);
  closed(&b);

  /* All callback reentries are BUSY; an aliased caller snapshot is copied. */
  seed(&b, 0, 1);
  j = journal(&b);
  b.reenter = &j;
  assert(ax_removal_inspect(&j, &pair) == 0);
  b.mutate_request = &pair;
  assert(ax_removal_publish(&j, &pair, &records[2], 0, &pair) == 0);
  assert(b.reentries > 20 && !j.busy);
  closed(&b);

  /* Short, oversized and corrupt slots never select a prior record for apply. */
  for (uint32_t kind = 0; kind < 5; ++kind) {
    seed(&b, 0, 1);
    j = journal(&b);
    if (!kind)
      b.read_limit = 23;
    else if (kind == 1)
      b.length[0] = 513;
    else if (kind == 2)
      b.cache[0][100] ^= 1;
    else if (kind == 3)
      b.length[0] = -1;
    else
      assert(ax_removal_encode(&records[1], b.cache[0]) == 0);
    assert(ax_removal_inspect(&j, &pair) == 0);
    assert(pair.state == (kind < 3    ? AX_REMOVAL_PAIR_CORRUPT
                          : kind == 3 ? AX_REMOVAL_PAIR_SINGLE
                                      : AX_REMOVAL_PAIR_CONFLICT));
    assert(ax_removal_start(&j, &records[0], &pair) == AX_REMOVAL_E_RECOVERY);
    assert(ax_removal_finish_initial(&j, &pair, &records[0], &pair) != 0 && b.writes == 0);
    assert(ax_removal_publish(&j, &pair, &records[2], 0, &pair) != 0 && b.writes == 0);
    closed(&b);
  }
  /* Generation gaps and two individually valid foreign chains conflict. */
  seed(&b, 0, 2);
  j = journal(&b);
  assert(ax_removal_inspect(&j, &pair) == 0 && pair.state == AX_REMOVAL_PAIR_CONFLICT);
  struct ax_removal_record foreign = records[1];
  foreign.transaction[0] ^= 1;
  assert(ax_removal_encode(&foreign, b.cache[1]) == 0);
  assert(ax_removal_inspect(&j, &pair) == 0 && pair.state == AX_REMOVAL_PAIR_CONFLICT);
  closed(&b);
}

static uint32_t read_u32(FILE* file) {
  uint8_t value[4];
  assert(fread(value, 1, 4, file) == 4);
  return axl_u32(value);
}
static void write_i32(FILE* file, int32_t value) {
  uint8_t bytes[4];
  axl_w32(bytes, (uint32_t)value);
  assert(fwrite(bytes, 1, 4, file) == 4);
}
/* Host oracle batches hostile wire records and transition pairs. */
static void evaluate(const char* input, const char* output) {
  FILE* source = fopen(input, "rb");
  FILE* target = fopen(output, "wb");
  assert(source && target);
  uint32_t count = read_u32(source);
  for (uint32_t i = 0; i < count; ++i) {
    uint32_t length = read_u32(source);
    uint8_t wire[1024], encoded[512] = {0};
    assert(length <= sizeof wire && fread(wire, 1, length, source) == length);
    struct ax_removal_record r;
    int32_t result = ax_removal_decode(wire, length, &r);
    if (!result)
      assert(ax_removal_encode(&r, encoded) == 0);
    write_i32(target, result);
    assert(fwrite(encoded, 1, 512, target) == 512);
  }
  count = read_u32(source);
  for (uint32_t i = 0; i < count; ++i) {
    uint8_t wire[1024];
    assert(fread(wire, 1, sizeof wire, source) == sizeof wire);
    struct ax_removal_record a, b;
    struct ax_removal_evidence evidence = {.kind = read_u32(source)};
    assert(fread(evidence.digest, 1, 32, source) == 32);
    int32_t result = ax_removal_decode(wire, 512, &a);
    if (!result)
      result = ax_removal_decode(wire + 512, 512, &b);
    write_i32(target, result ? result : ax_removal_chain(&a, &b));
    write_i32(target, result ? result : ax_removal_transition(&a, &b, &evidence));
  }
  count = read_u32(source);
  for (uint32_t i = 0; i < count; ++i) {
    struct ax_removal_snapshot pair = {0};
    for (uint32_t slot = 0; slot < 2; ++slot) {
      uint32_t length = read_u32(source);
      struct ax_removal_slot* s = &pair.slot[slot];
      if (length == UINT32_MAX) {
        s->state = AX_REMOVAL_SLOT_ABSENT;
      } else {
        uint8_t bytes[1024];
        assert(length <= sizeof bytes && fread(bytes, 1, length, source) == length);
        s->bytes = length < 512 ? length : 512;
        axl_copy(s->wire, bytes, s->bytes);
        s->trailing = length > 512 ? (uint32_t)bytes[512] + 1u : 0;
        struct ax_removal_record record;
        s->state = length == 512 && !ax_removal_decode(bytes, length, &record)
                       ? AX_REMOVAL_SLOT_VALID
                       : AX_REMOVAL_SLOT_CORRUPT;
      }
    }
    assert(ax_removal_classify(&pair) == 0);
    write_i32(target, (int32_t)pair.state);
    write_i32(target, pair.selected == UINT32_MAX ? -1 : (int32_t)pair.selected);
  }
  assert(fgetc(source) == EOF && !ferror(source));
  assert(fclose(source) == 0 && fclose(target) == 0);
}
int main(int argc, char** argv) {
  fixtures();
  if (argc == 1) {
    faults();
    puts("removal codec/journal fault matrix passed");
  } else if (argc == 3) {
    FILE* out = fopen(argv[2], "wb");
    assert(out && equal(argv[1], "emit", 5));
    for (uint32_t i = 0; i < record_count; ++i) {
      uint8_t wire[512];
      assert(ax_removal_encode(&records[i], wire) == 0);
      assert(fwrite(wire, 1, 512, out) == 512);
    }
    assert(fclose(out) == 0);
  } else {
    assert(argc == 4 && equal(argv[1], "evaluate", 9));
    evaluate(argv[2], argv[3]);
  }
  return 0;
}
