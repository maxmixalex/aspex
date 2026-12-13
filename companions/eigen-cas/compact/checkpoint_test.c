/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "checkpoint.h"
#include "phase.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
static unsigned allocations, releases, live, fail_allocate, fail_release;
static void* retained[4];
static unsigned retained_count;
static void* allocate(void* context, ax_u32 bytes) {
  assert(!context && bytes && bytes <= CAS_MATH_CHECKPOINT_BYTES);
  ++allocations;
  if (fail_allocate)
    return NULL;
  void* result = malloc(bytes);
  assert(result);
  ++live;
  return result;
}
static ax_status release(void* context, void* pointer) {
  assert(!context && pointer && live);
  ++releases;
  if (fail_release) {
    --fail_release;
    assert(retained_count < 4);
    retained[retained_count++] = pointer;
    return AX_E_IO;
  }
  --live;
  free(pointer);
  return AX_OK;
}
static void finish_scope(void) {
  while (retained_count) {
    free(retained[--retained_count]);
    --live;
  }
  assert(!live);
}
int main(void) {
  const struct ax_api api = {.mem_alloc = allocate, .mem_free = release};
  struct cas_checkpoint owner = {0};
  assert(cas_checkpoint_resize(&api, &owner, 0, CAS_MATH_CHECKPOINT_BYTES) == AX_OK);
  assert(owner.capacity == CAS_MATH_CHECKPOINT_BYTES && !owner.data[0]);
  for (unsigned i = 0; i < 48; ++i)
    owner.data[i] = (char)('A' + i % 26);
  owner.data[48] = 0;
  char expected[49];
  memcpy(expected, owner.data, sizeof(expected));
  assert(cas_checkpoint_resize(&api, &owner, 48, 49) == AX_OK);
  assert(owner.capacity == 49 && !memcmp(expected, owner.data, sizeof(expected)) && live == 1);
  for (unsigned cycle = 0; cycle < 100; ++cycle) {
    assert(cas_checkpoint_resize(&api, &owner, 48, CAS_MATH_CHECKPOINT_BYTES) == AX_OK);
    assert(!memcmp(expected, owner.data, sizeof(expected)));
    assert(cas_checkpoint_resize(&api, &owner, 48, 49) == AX_OK);
    assert(!memcmp(expected, owner.data, sizeof(expected)) && live == 1);
  }
  fail_allocate = 1;
  char* saved = owner.data;
  assert(cas_checkpoint_resize(&api, &owner, 48, CAS_MATH_CHECKPOINT_BYTES) == AX_E_RESOURCE);
  assert(owner.data == saved && owner.capacity == 49 && !memcmp(expected, owner.data, 49));
  fail_allocate = 0;
  assert(cas_checkpoint_resize(&api, &owner, 48, CAS_MATH_CHECKPOINT_BYTES) == AX_OK);
  saved = owner.data;
  fail_allocate = 1;
  assert(cas_checkpoint_resize(&api, &owner, 48, 49) == AX_OK);
  assert(owner.data == saved && owner.capacity == CAS_MATH_CHECKPOINT_BYTES);
  fail_allocate = 0;
  for (unsigned i = 0; i < CAS_MATH_CHECKPOINT_BYTES - 1; ++i)
    owner.data[i] = (char)('A' + i % 26);
  owner.data[CAS_MATH_CHECKPOINT_BYTES - 1] = 0;
  unsigned before = allocations;
  assert(cas_checkpoint_resize(&api, &owner, CAS_MATH_CHECKPOINT_BYTES - 1,
                               CAS_MATH_CHECKPOINT_BYTES) == AX_OK);
  assert(allocations == before);
  assert(cas_checkpoint_resize(&api, &owner, CAS_MATH_CHECKPOINT_BYTES - 1, 49) == AX_E_ARGUMENT);
  assert(cas_checkpoint_resize(&api, &owner, CAS_MATH_CHECKPOINT_BYTES, 8192) == AX_E_ARGUMENT);
  assert(cas_checkpoint_resize(&api, &owner, 0, 0) == AX_OK && !owner.data && !owner.capacity);
  assert(!live);
  for (unsigned errors = 1; errors <= 2; ++errors) {
    assert(cas_checkpoint_resize(&api, &owner, 0, CAS_MATH_CHECKPOINT_BYTES) == AX_OK);
    memcpy(owner.data, expected, 49);
    fail_release = errors;
    unsigned release_before = releases;
    assert(cas_checkpoint_resize(&api, &owner, 48, 49) == AX_E_RESOURCE);
    assert(!owner.data && !owner.capacity && retained_count == errors);
    assert(releases == release_before + 2);
    assert(cas_checkpoint_destroy(&api, &owner) == AX_OK && releases == release_before + 2);
    finish_scope();
  }
  assert(cas_checkpoint_resize(&api, &owner, 0, CAS_MATH_CHECKPOINT_BYTES) == AX_OK);
  fail_release = 1;
  assert(cas_checkpoint_destroy(&api, &owner) == AX_E_RESOURCE && !owner.data);
  before = releases;
  assert(cas_checkpoint_destroy(&api, &owner) == AX_OK && releases == before);
  finish_scope();
  puts("checkpoint ownership: exact bytes, full extent, 100 shrink/grow cycles, OOM preservation "
       "and one-shot release failures PASS");
  return 0;
}
