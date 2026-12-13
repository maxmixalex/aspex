/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "history.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(void) {
  struct history prefixes = {0};
  history_push(&prefixes, "a");
  history_push(&prefixes, "ab");
  history_push(&prefixes, "a");
  history_push(&prefixes, "a");
  assert(prefixes.count == 3 && !strcmp(prefixes.entry[0], "a") &&
         !strcmp(prefixes.entry[1], "ab") && !strcmp(prefixes.entry[2], "a"));
  struct history h = {0}, restored = {0};
  for (unsigned i = 0; i < 12; ++i) {
    char s[16];
    snprintf(s, sizeof(s), "x+%u", i);
    history_push(&h, s);
  }
  assert(h.count == 8 && !strcmp(h.entry[0], "x+4"));
  history_push(&h, "x+11");
  assert(h.count == 8);
  history_push(&h, "x\ny");
  assert(h.count == 8);
  char session[4096] = "a=quote(7)\n";
  assert(history_append(&h, session, 20) == -1 && !strcmp(session, "a=quote(7)\n"));
  assert(history_append(&h, session, sizeof(session)) == 0);
  history_restore(&restored, session);
  assert(restored.count == h.count && !memcmp(restored.entry, h.entry, sizeof(h.entry)));
  strcpy(session, "a=quote(8)");
  assert(history_append(&h, session, sizeof(session)) == 0);
  history_restore(&restored, session);
  assert(restored.count == 8);
  puts("{\"history_eviction_duplicates_atomic_full_roundtrip\":true}");
}
