#include "ax_fence.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static uint32_t count, ordinal, emitted, closes, finished, malformed;
static int32_t first_error, next_error, close_error;
static struct ax_fence_inventory final;
static int32_t first(struct ax_fence_directory_entry* entry, const char* pattern) {
  assert(!strcmp(pattern, "*.*"));
  assert(!memcmp(entry, &(struct ax_fence_directory_entry){0}, sizeof(*entry)));
  if (first_error)
    return first_error;
  entry->next = 1;
  entry->size = 23;
  return 17;
}
static int32_t next(int32_t handle, struct ax_fence_directory_entry* entry) {
  assert(handle == 17);
  assert(!memcmp(entry, &(struct ax_fence_directory_entry){0}, sizeof(*entry)));
  ++ordinal;
  if (ordinal == count)
    return next_error ? next_error : (int32_t)AX_FENCE_DIRECTORY_END;
  entry->next = malformed ? 1 : ordinal + 1;
  return 0;
}
static int32_t close_directory(int32_t handle) {
  assert(handle == 17);
  ++closes;
  return close_error;
}
static void record(const struct ax_fence_inventory* state,
                   const struct ax_fence_directory_entry* entry) {
  if (entry) {
    assert(state->seen == ++emitted);
    assert(state->owns_handle && !closes);
  } else {
    ++finished;
    final = *state;
  }
}
static void run(void) {
  struct ax_fence_inventory state;
  struct ax_fence_directory_entry entry;
  const struct ax_fence_inventory_ops ops = {first, next, close_directory, record};
  ordinal = emitted = closes = finished = 0;
  /* Poison exact complete objects to detect writes on rejected operations.
   * This host fixture does not assume optional C11 Annex K functions. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(&state, 0xa5, sizeof(state));
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(&entry, 0xa5, sizeof(entry));
  ax_fence_inventory(&state, &ops, &entry);
  assert(finished == 1 && !memcmp(&final, &state, sizeof(state)));
  assert(emitted == state.seen);
}
int main(void) {
  count = 3;
  run();
  assert(closes == 1 && emitted == 3 && final.directory_end_observed && !final.status);
  assert(!final.owns_handle);
  for (uint32_t i = 0; i < 4; ++i) {
    const int32_t errors[] = {-1, -123, (int32_t)AX_FENCE_DIRECTORY_END, INT32_MIN};
    first_error = errors[i];
    run();
    assert(!closes && !emitted && final.status == first_error);
    assert(!final.directory_end_observed && !final.owns_handle);
  }
  first_error = 0;
  for (int32_t error = -2; error <= 1; ++error) {
    if (!error)
      continue;
    next_error = error;
    run();
    assert(closes == 1 && emitted == 3 && final.status == error);
    assert(!final.owns_handle && !final.directory_end_observed);
    close_error = -31;
    run();
    assert(closes == 1 && final.status == error && final.close_status == -31);
    assert(final.owns_handle);
    close_error = 0;
  }
  next_error = 0;
  close_error = -31;
  run();
  assert(closes == 1 && final.status == -31 && final.owns_handle);
  assert(final.directory_end_observed); /* EOF does not establish successful close. */
  close_error = 0;
  malformed = 1;
  run();
  assert(closes == 1 && emitted == 1 && final.status == AX_FENCE_E_STATE);
  malformed = 0;
  count = AX_FENCE_MAX_ENTRIES + 1;
  run();
  assert(closes == 1 && emitted == AX_FENCE_MAX_ENTRIES && final.status == AX_FENCE_E_STATE);
  assert(!final.directory_end_observed && !final.owns_handle);
  puts("read-only inventory: strict EOF, bounded traversal and exact close ownership passed");
  return 0;
}
