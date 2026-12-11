#include "finalizer_admission_fixture.h"
#include "ax_finalizer_entry.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void fill(void* output, int value, size_t bytes) {
  uint8_t* target = output;
  for (size_t i = 0; i < bytes; ++i)
    target[i] = (uint8_t)value;
}

int main(void) {
  struct ax_finalizer_admission_fixture f;
  struct ax_removal_record r = {0};
  uint8_t capsule[576] = {0}, sealed[512];
  r.generation = 12;
  r.phase = AX_REMOVAL_TERMINAL_SEALED;
  r.operation = 1;
  r.capture_sequence = r.boot_sequence = r.cursor = r.total = 1;
  fill(r.transaction, 0x41, sizeof r.transaction);
  for (uint32_t i = 0; i < 12; ++i)
    fill(r.hash[i], i + 1, 32);
  assert(!ax_finalizer_admission_fixture(&f, &r, capsule, sizeof capsule));
  assert(!ax_removal_encode(&r, sealed));
  assert(!ax_finalizer_admission_terminal(&f.admission, sealed));
  assert(ax_finalizer_admission_overlap(&f.admission, f.package + 1200, 1));
  assert(ax_finalizer_admission_overlap(&f.admission, f.live + 3, 1));
  assert(!ax_finalizer_admission_overlap(&f.admission, f.live + 4, 1));
  f.live[0] ^= 1;
  assert(ax_finalizer_admission_terminal(&f.admission, sealed));
  f.live[0] ^= 1;
  f.live[4] = 99; /* Mutable BSS never changes executable identity. */
  assert(!ax_finalizer_admission_terminal(&f.admission, sealed));
  f.package[1024] ^= 1;
  assert(ax_finalizer_admission_terminal(&f.admission, sealed));
  f.package[1024] ^= 1;
  r.hash[AX_REMOVAL_BACKUP_RECEIPT][0] ^= 1;
  assert(!ax_removal_encode(&r, sealed));
  assert(ax_finalizer_admission_terminal(&f.admission, sealed));
  puts("Finalizer admission binds actual immutable evidence and relocated code");
  return 0;
}
