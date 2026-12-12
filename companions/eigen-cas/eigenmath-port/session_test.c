/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "session.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(void) {
  remove("session.0.cas");
  remove("session.1.cas");
  char data[256];
  uint32_t gen = 0;
  assert(session_load(data, sizeof(data), &gen) == 0 && gen == 0);
  assert(session_save("a=7\n", &gen) == 0 && gen == 1);
  assert(session_save("a=9\n", &gen) == 0 && gen == 2);
  gen = 0;
  assert(session_load(data, sizeof(data), &gen) == 1 && gen == 2 && !strcmp(data, "a=9\n"));
  FILE* f = fopen("session.0.cas", "wb");
  assert(f);
  assert(fwrite("ECS1", 1, 4, f) == 4);
  assert(!fclose(f));
  gen = 0;
  assert(session_load(data, sizeof(data), &gen) == 1 && gen == 1 && !strcmp(data, "a=7\n"));
  assert(session_save("f(x)=x^2+1\n", &gen) == 0 && gen == 2);
  f = fopen("session.0.cas", "r+b");
  assert(f);
  assert(!fseek(f, 20, SEEK_SET));
  assert(fputc('!', f) != EOF);
  assert(!fclose(f));
  gen = 0;
  assert(session_load(data, sizeof(data), &gen) == 1 && gen == 1 && !strcmp(data, "a=7\n"));
  assert(session_load(data, 2, &gen) == 0);
  gen = UINT32_MAX;
  assert(session_save("x=1\n", &gen) == -1);
  remove("session.0.cas");
  remove("session.1.cas");
  puts("{\"status\":\"passed\",\"generation_recovery\":true,\"truncated_"
       "checkpoint_crc_"
       "capacity_exhausted_generation\":true}");
}
