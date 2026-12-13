/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "session.h"
#include <limits.h>
#include <stdio.h>
#include <string.h>
static const char* names[2] = {"session.0.cas", "session.1.cas"};
static uint32_t crc(const unsigned char* s, size_t n) {
  uint32_t c = ~0u;
  for (size_t i = 0; i < n; ++i) {
    c ^= s[i];
    for (unsigned j = 0; j < 8; ++j)
      c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
  }
  return ~c;
}
static uint32_t u32(const unsigned char* p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static void put32(unsigned char* p, uint32_t n) {
  for (unsigned i = 0; i < 4; ++i)
    p[i] = (unsigned char)(n >> (i * 8));
}
static int read_slot(unsigned slot, char* data, size_t cap, uint32_t* generation) {
  unsigned char h[20];
  FILE* f = fopen(names[slot], "rb");
  if (!f)
    return 0;
  int valid = fread(h, 1, sizeof(h), f) == sizeof(h) && !memcmp(h, "ECS1", 4) && u32(h + 4) == 1;
  uint32_t n = valid ? u32(h + 12) : 0;
  valid = valid && u32(h + 8) > 0 && (u32(h + 8) & 1u) == slot && n < cap;
  if (valid)
    valid = fread(data, 1, n, f) == n && crc((const unsigned char*)data, n) == u32(h + 16) &&
            fgetc(f) == EOF && !ferror(f);
  if (fclose(f))
    valid = 0;
  if (!valid)
    return 0;
  data[n] = 0;
  *generation = u32(h + 8);
  return 1;
}
int session_load(char* data, size_t cap, uint32_t* generation) {
  if (!data || !cap || !generation)
    return -1;
  /* Inspect each slot into the caller's buffer, then reread the winner. */
  uint32_t a = 0, b = 0;
  int av = read_slot(0, data, cap, &a), bv = read_slot(1, data, cap, &b);
  unsigned chosen = bv && (!av || b > a) ? 1u : 0u;
  if (!av && !bv) {
    data[0] = 0;
    *generation = 0;
    return 0;
  }
  return read_slot(chosen, data, cap, generation) ? 1 : -1;
}
int session_save(const char* data, uint32_t* generation) {
  if (!data || !generation || *generation == UINT32_MAX)
    return -1;
  size_t n = strlen(data);
  if (n > UINT32_MAX)
    return -1;
  uint32_t next = *generation + 1u;
  unsigned char h[20];
  memcpy(h, "ECS1", 4);
  put32(h + 4, 1);
  put32(h + 8, next);
  put32(h + 12, (uint32_t)n);
  put32(h + 16, crc((const unsigned char*)data, n));
  FILE* f = fopen(names[next & 1u], "wb");
  if (!f)
    return -1;
  int ok = fwrite(h, 1, sizeof(h), f) == sizeof(h) && fwrite(data, 1, n, f) == n;
  if (fflush(f))
    ok = 0;
  if (fclose(f))
    ok = 0;
  if (ok)
    *generation = next;
  return ok ? 0 : -1;
}
