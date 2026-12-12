#include "finalizer_recovery.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void fill(void* output, int value, size_t bytes) {
  uint8_t* target = output;
  for (size_t i = 0; i < bytes; ++i)
    target[i] = (uint8_t)value;
}

static void advance(struct ax_removal_record* r, uint32_t phase) {
  uint8_t raw[512];
  assert(!ax_removal_encode(r, raw));
  ax_removal_digest(raw, r->hash[AX_REMOVAL_PREVIOUS_RECORD]);
  ++r->generation;
  r->phase = phase;
}
static struct ax_removal_snapshot pair(const struct ax_removal_record* a,
                                       const struct ax_removal_record* b) {
  struct ax_removal_snapshot p = {0};
  p.slot[0].state = p.slot[1].state = AX_REMOVAL_SLOT_VALID;
  p.slot[0].bytes = p.slot[1].bytes = 512;
  assert(!ax_removal_encode(a, p.slot[0].wire));
  assert(!ax_removal_encode(b, p.slot[1].wire));
  assert(!ax_removal_classify(&p));
  return p;
}
static void generated_prefix(const char* path) {
  FILE* stream = fopen(path, "rb");
  assert(stream);
  struct ax_removal_record prefix[7], out;
  const uint8_t phases[] = {1, 1, 2, 3, 4, 6, 7};
  uint32_t count = 0;
  while (count < 7) {
    uint8_t wire[512];
    size_t bytes = fread(wire, 1, sizeof wire, stream);
    if (!bytes)
      break;
    assert(bytes == sizeof wire);
    assert(!ax_removal_decode(wire, sizeof wire, prefix + count));
    ++count;
  }
  assert(fgetc(stream) == EOF && !ferror(stream));
  assert(!fclose(stream));
  assert(count >= 2);
  for (uint32_t i = 1; i < count; ++i) {
    struct ax_removal_snapshot p = pair(prefix + i - 1, prefix + i);
    assert(!ax_finalizer_recovery_record(prefix + count - 1, &p, &out));
    assert(!memcmp(&out, prefix + i, sizeof out));
  }
  assert(count == 7);
  for (uint32_t i = 0; i < count; ++i)
    assert(prefix[i].generation == i + 1 && prefix[i].phase == phases[i]);
  assert(!prefix[0].capture_sequence && !prefix[0].total);
  assert(!prefix[1].capture_sequence && !prefix[1].total);
  const struct ax_removal_record sentinel = out;
  struct ax_removal_record wrong = prefix[6];
  wrong.generation = 6;
  struct ax_removal_snapshot p = pair(prefix, prefix + 1);
  assert(ax_finalizer_recovery_record(&wrong, &p, &out));
  assert(!memcmp(&out, &sentinel, sizeof out));
  puts("Generated host READY matches the canonical native recovery prefix");
}
int main(int argc, char** argv) {
  assert(argc == 1 || argc == 2);
  if (argc == 2) {
    generated_prefix(argv[1]);
    return 0;
  }

  struct ax_removal_record r = {.generation = 1, .phase = 1, .operation = 1, .boot_sequence = 3};
  fill(r.transaction, 0x42, 16);
  const uint32_t initial[] = {4, 5, 6, 8};
  for (uint32_t i = 0; i < 4; ++i)
    fill(r.hash[initial[i]], initial[i] + 1, 32);
  struct ax_removal_record prefix[7];
  prefix[0] = r;
  const uint8_t phases[] = {1, 2, 3, 4, 6, 7};
  for (uint32_t i = 0; i < sizeof phases; ++i) {
    advance(&r, phases[i]);
    if (r.phase == 2) {
      r.capture_sequence = 9;
      r.total = 2;
      for (uint32_t j = 0; j < 3; ++j)
        fill(r.hash[j], j + 1, 32);
    } else if (r.phase == 3)
      fill(r.hash[3], 4, 32);
    else if (r.phase == 4)
      fill(r.hash[9], 10, 32);
    else if (r.phase == 6)
      fill(r.hash[10], 11, 32);
    else if (r.phase == 7)
      fill(r.hash[7], 8, 32);
    prefix[i + 1] = r;
  }
  const struct ax_removal_record ready = r;
  struct ax_removal_record out;
  struct ax_removal_snapshot p;
  for (uint32_t i = 1; i < 7; ++i) {
    p = pair(prefix + i - 1, prefix + i);
    assert(!ax_finalizer_recovery_record(&ready, &p, &out));
    assert(!memcmp(&out, prefix + i, sizeof out));
  }
  for (uint32_t i = 0; i < 2; ++i) {
    struct ax_removal_record previous = r;
    advance(&r, 8);
    fill(r.hash[12], 0x60 + i, 32);
    p = pair(&previous, &r);
    assert(!ax_finalizer_recovery_record(&ready, &p, &out));
    assert(out.cursor == i && out.hash[12][0]);
    previous = r;
    advance(&r, 8);
    ++r.cursor;
    fill(r.hash[12], 0, 32);
    p = pair(&previous, &r);
    assert(!ax_finalizer_recovery_record(&ready, &p, &out));
    assert(out.cursor == i + 1 && !out.hash[12][0]);
  }
  struct ax_removal_record previous = r;
  advance(&r, 9);
  p = pair(&previous, &r);
  assert(!ax_finalizer_recovery_record(&ready, &p, &out));
  p = pair(&r, &r);
  assert(!ax_finalizer_recovery_record(&ready, &p, &out));
  const struct ax_removal_record sentinel = out;
  for (uint32_t field = 0; field < 15; ++field) {
    struct ax_removal_record wrong = ready;
    if (field < 11)
      wrong.hash[field][0] ^= 1;
    else if (field == 11)
      ++wrong.boot_sequence;
    else if (field == 12)
      wrong.transaction[0] ^= 1;
    else if (field == 13)
      ++wrong.capture_sequence;
    else
      ++wrong.total;
    assert(ax_finalizer_recovery_record(&wrong, &p, &out));
    assert(!memcmp(&out, &sentinel, sizeof out));
  }
  p.slot[0] = (struct ax_removal_slot){.state = AX_REMOVAL_SLOT_ABSENT};
  assert(!ax_removal_classify(&p));
  assert(ax_finalizer_recovery_record(&ready, &p, &out));
  p = pair(prefix, prefix + 1);
  p.selected ^= 1;
  assert(ax_finalizer_recovery_record(&ready, &p, &out));
  puts("Finalizer recovery preserves durable phase, cursor, pending action and sealed generation");
  return 0;
}
