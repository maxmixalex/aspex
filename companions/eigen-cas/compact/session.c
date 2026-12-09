/* SPDX-License-Identifier: GPL-2.0-or-later
 * Unbuffered dual-slot session I/O through the public invocation API.
 */
#include "session.h"
#include "workspace.h"
#include "aspex_sdk.h"
#include <limits.h>
#include <string.h>
static const char* names[2] = {"session.0.cas", "session.1.cas"};
int cas_workspace_append(char* data, size_t capacity, uint32_t budget) {
  if (!data || (budget != CAS_ENGINE_HEAP_BUDGET && budget != CAS_ENGINE_HEAP_LARGE))
    return -1;
  size_t length = 0;
  while (length < capacity && data[length])
    ++length;
  unsigned newline = length && data[length - 1] != '\n';
  if (length == capacity || capacity - length < 10u + newline)
    return -1;
  if (newline)
    data[length++] = '\n';
  memcpy(data + length, budget == CAS_ENGINE_HEAP_LARGE ? "#W:49152\n" : "#W:32768\n", 10);
  return 0;
}
uint32_t cas_workspace_restore(char* data) {
  uint32_t budget = CAS_ENGINE_HEAP_BUDGET;
  unsigned records = 0;
  char* read = data;
  char* write = data;
  while (*read) {
    char* end = strchr(read, '\n');
    end = end ? end + 1 : read + strlen(read);
    size_t bytes = (size_t)(end - read);
    if (bytes >= 3 && !memcmp(read, "#W:", 3)) {
      ++records;
      budget = bytes == 9 && !memcmp(read, "#W:49152\n", 9) ? CAS_ENGINE_HEAP_LARGE
                                                            : CAS_ENGINE_HEAP_BUDGET;
    } else {
      memmove(write, read, bytes);
      write += bytes;
    }
    read = end;
  }
  *write = 0;
  return records == 1 ? budget : CAS_ENGINE_HEAP_BUDGET;
}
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
static int read_exact(const struct ax_api* api, ax_i32 file, void* data, size_t bytes) {
  unsigned char* p = data;
  while (bytes) {
    ax_u32 request = bytes > 4096 ? 4096 : (ax_u32)bytes;
    ax_i32 received = api->file_read(api->context, file, p, request);
    if (received <= 0 || (ax_u32)received > request)
      return 0;
    p += received;
    bytes -= (ax_u32)received;
  }
  return 1;
}
static int write_exact(const struct ax_api* api, ax_i32 file, const void* data, size_t bytes) {
  const unsigned char* p = data;
  while (bytes) {
    ax_u32 request = bytes > 4096 ? 4096 : (ax_u32)bytes;
    ax_i32 written = api->file_write(api->context, file, p, request);
    if (written <= 0 || (ax_u32)written > request)
      return 0;
    p += written;
    bytes -= (ax_u32)written;
  }
  return 1;
}
static int read_slot(unsigned slot, char* data, size_t cap, uint32_t* generation) {
  const struct ax_api* api = aspex_api();
  unsigned char h[20], trailing;
  ax_i32 file = api->file_open_named(api->context, names[slot], AX_FILE_READ);
  if (file < 0)
    return 0;
  int valid = read_exact(api, file, h, sizeof(h)) && !memcmp(h, "ECS1", 4) && u32(h + 4) == 1;
  uint32_t n = valid ? u32(h + 12) : 0;
  valid = valid && u32(h + 8) > 0 && (u32(h + 8) & 1u) == slot && n < cap;
  if (valid)
    valid = read_exact(api, file, data, n) && crc((const unsigned char*)data, n) == u32(h + 16) &&
            api->file_read(api->context, file, &trailing, 1) == 0;
  if (api->file_close(api->context, file) != AX_OK)
    valid = 0;
  if (!valid)
    return 0;
  data[n] = 0;
  *generation = u32(h + 8);
  return 1;
}
int session_load(char* data, size_t cap, uint32_t* generation) {
  if (!data || !cap || !generation || !aspex_api())
    return -1;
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
  const struct ax_api* api = aspex_api();
  if (!data || !generation || *generation == UINT32_MAX || !api)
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
  ax_i32 file = api->file_open_named(api->context, names[next & 1u], AX_FILE_WRITE);
  if (file < 0)
    return -1;
  int ok = write_exact(api, file, h, sizeof(h)) && write_exact(api, file, data, n);
  /* No buffered FILE exists: every byte has already crossed file_write. */
  if (api->file_close(api->context, file) != AX_OK)
    ok = 0;
  if (ok)
    *generation = next;
  return ok ? 0 : -1;
}
