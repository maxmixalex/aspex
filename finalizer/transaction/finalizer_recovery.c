#include "finalizer_recovery.h"
static int same(const void* a, const void* b, uint32_t n) {
  const uint8_t *x = a, *y = b;
  while (n--)
    if (*x++ != *y++)
      return 0;
  return 1;
}
static void copy(void* a, const void* b, uint32_t n) {
  uint8_t* x = a;
  const uint8_t* y = b;
  while (n--)
    *x++ = *y++;
}
static int any(const uint8_t* p, uint32_t n) {
  uint32_t bits = 0;
  while (n--)
    bits |= *p++;
  return !!bits;
}
int32_t ax_finalizer_recovery_record(const struct ax_removal_record* ready,
                                     const struct ax_removal_snapshot* input,
                                     struct ax_removal_record* output) {
  if (!ready || !input || !output || ax_removal_validate(ready) || ready->generation != 7 ||
      ready->phase != AX_REMOVAL_FINAL_PURGE_READY || ready->typed || ready->status)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_removal_snapshot pair = *input;
  int32_t status = ax_removal_classify(&pair);
  if (status || !same(&pair, input, sizeof pair) ||
      (pair.state != AX_REMOVAL_PAIR_CHAIN && pair.state != AX_REMOVAL_PAIR_TERMINAL_MIRROR))
    return AX_REMOVAL_E_RECOVERY;
  struct ax_removal_record actual;
  status = ax_removal_decode(pair.slot[pair.selected].wire, 512, &actual);
  if (status || actual.status || actual.typed || actual.phase == AX_REMOVAL_APPLYING ||
      actual.phase > AX_REMOVAL_TERMINAL_SEALED ||
      !same(actual.transaction, ready->transaction, 16) ||
      actual.boot_sequence != ready->boot_sequence)
    return AX_REMOVAL_E_CONFLICT;
  if (actual.phase >= AX_REMOVAL_FINAL_PURGING) {
    uint32_t generation = ready->generation + 2u * actual.cursor +
                          (actual.phase == AX_REMOVAL_TERMINAL_SEALED ||
                           any(actual.hash[AX_REMOVAL_PENDING_ACTION], 32));
    if (actual.generation != generation || actual.total != ready->total ||
        actual.capture_sequence != ready->capture_sequence ||
        !same(actual.hash, ready->hash, 11u * 32u))
      return AX_REMOVAL_E_CONFLICT;
  } else {
    /* Reconstruct the exact canonical durable admission prefix. In particular,
     * recovery never republishes READY over a later cursor or changes its hash. */
    struct ax_removal_record expected = {0};
    expected.generation = expected.phase = expected.operation = 1;
    expected.boot_sequence = ready->boot_sequence;
    copy(expected.transaction, ready->transaction, 16);
    static const uint8_t initial[] = {4, 5, 6, 8};
    for (uint32_t i = 0; i < sizeof initial; ++i)
      copy(expected.hash[initial[i]], ready->hash[initial[i]], 32);
    static const uint8_t phases[] = {1, 2, 3, 4, 6, 7};
    uint8_t wire[512];
    for (uint32_t i = 0; i < sizeof phases; ++i) {
      status = ax_removal_encode(&expected, wire);
      if (status)
        return status;
      ax_removal_digest(wire, expected.hash[AX_REMOVAL_PREVIOUS_RECORD]);
      ++expected.generation;
      expected.phase = phases[i];
      if (phases[i] == 2) {
        expected.capture_sequence = ready->capture_sequence;
        expected.total = ready->total;
        copy(expected.hash, ready->hash, 3u * 32u);
      } else if (phases[i] == 3)
        copy(expected.hash[3], ready->hash[3], 32);
      else if (phases[i] == 4)
        copy(expected.hash[9], ready->hash[9], 32);
      else if (phases[i] == 6)
        copy(expected.hash[10], ready->hash[10], 32);
      else if (phases[i] == 7)
        copy(expected.hash[7], ready->hash[7], 32);
      if (phases[i] == actual.phase) {
        status = ax_removal_encode(&expected, wire);
        if (status || !same(wire, pair.slot[pair.selected].wire, 512))
          return AX_REMOVAL_E_CONFLICT;
        break;
      }
    }
  }
  *output = actual;
  return 0;
}
