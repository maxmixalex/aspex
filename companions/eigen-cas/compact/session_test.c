/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "session.h"
#include "workspace.h"
#include "aspex_sdk.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static FILE* opened;
static int failed_close, failed_write;
static ax_i32 open_named(void* context, const char* name, ax_u32 mode) {
  (void)context;
  assert(!opened);
  opened = fopen(name, mode == AX_FILE_READ ? "rb" : "wb");
  return opened ? 1 : AX_E_NOT_FOUND;
}
static ax_i32 read_file(void* context, ax_i32 file, void* buffer, ax_u32 count) {
  (void)context;
  assert(file == 1 && opened);
  if (count > 3)
    count = 3;
  size_t read = fread(buffer, 1, count, opened);
  return ferror(opened) ? AX_E_IO : (ax_i32)read;
}
static ax_i32 write_file(void* context, ax_i32 file, const void* buffer, ax_u32 count) {
  (void)context;
  assert(file == 1 && opened);
  if (failed_write)
    return AX_E_IO;
  if (count > 5)
    count = 5;
  size_t wrote = fwrite(buffer, 1, count, opened);
  return ferror(opened) ? AX_E_IO : (ax_i32)wrote;
}
static ax_status close_file(void* context, ax_i32 file) {
  (void)context;
  assert(file == 1 && opened);
  int failed = fclose(opened);
  opened = NULL;
  return failed || failed_close ? AX_E_IO : AX_OK;
}
static const struct ax_api api = {.file_open_named = open_named,
                                  .file_read = read_file,
                                  .file_write = write_file,
                                  .file_close = close_file};
const struct ax_api* aspex_api(void) {
  return &api;
}
int main(void) {
  char data[4096];
  uint32_t generation = 0;
  assert(session_load(data, sizeof(data), &generation) == 0 && !data[0]);
  assert(session_save("a=7\n", &generation) == 0 && generation == 1);
  assert(session_save("a=9\n", &generation) == 0 && generation == 2);
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 2 &&
         !strcmp(data, "a=9\n"));
  FILE* file = fopen("session.0.cas", "r+b");
  assert(file);
  assert(!fseek(file, 20, SEEK_SET));
  assert(fputc('!', file) != EOF);
  assert(!fclose(file));
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 1 &&
         !strcmp(data, "a=7\n"));
  failed_write = 1;
  assert(session_save("a=11\n", &generation) == -1 && generation == 1);
  failed_write = 0;
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 1 &&
         !strcmp(data, "a=7\n"));
  failed_close = 1;
  assert(session_save("a=13\n", &generation) == -1 && generation == 1);
  failed_close = 0;
  /* The bytes of a failed close may already be complete. Recovery accepts
   * only a complete CRC-checked record; the live receipt never advanced. */
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 2 &&
         !strcmp(data, "a=13\n"));
  file = fopen("session.0.cas", "ab");
  assert(file);
  assert(fputc('!', file) != EOF);
  assert(!fclose(file));
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 1 &&
         !strcmp(data, "a=7\n"));
  assert(session_load(data, 2, &generation) == 0);
  generation = UINT32_MAX;
  assert(session_save("a=1\n", &generation) == -1 && generation == UINT32_MAX);
  generation = 1;
  for (unsigned i = 0; i < 100; i++) {
    assert(session_save("matrix=((1/3,2),(3,4))\n", &generation) == 0);
    uint32_t wanted = generation;
    assert(session_load(data, sizeof(data), &generation) == 1 && generation == wanted &&
           !strcmp(data, "matrix=((1/3,2),(3,4))\n"));
  }
  assert(!opened);
  /* The choice uses the same complete CRC record as variable definitions;
   * legacy files remain 32 KiB and malformed preferences cannot raise it. */
  strcpy(data, "a=quote(7)\n#H:a+1\n");
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_BUDGET &&
         !strcmp(data, "a=quote(7)\n#H:a+1\n"));
  for (unsigned i = 0; i < 2; ++i) {
    uint32_t budget = i ? CAS_ENGINE_HEAP_BUDGET : CAS_ENGINE_HEAP_LARGE;
    assert(cas_workspace_append(data, sizeof(data), budget) == 0);
    assert(session_save(data, &generation) == 0);
    memset(data, 0xcc, sizeof(data));
    assert(session_load(data, sizeof(data), &generation) == 1);
    assert(cas_workspace_restore(data) == budget && !strcmp(data, "a=quote(7)\n#H:a+1\n"));
  }
  strcpy(data, "#W:65536\na=7\n");
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_BUDGET && !strcmp(data, "a=7\n"));
  strcpy(data, "#W:49152\na=7\n#W:49152\n");
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_BUDGET && !strcmp(data, "a=7\n"));
  strcpy(data, "#W:49152");
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_BUDGET && !data[0]);
  strcpy(data, "a=7\n");
  assert(cas_workspace_append(data, 13, CAS_ENGINE_HEAP_LARGE) == -1 && !strcmp(data, "a=7\n"));
  assert(cas_workspace_append(data, 14, CAS_ENGINE_HEAP_LARGE) == 0);
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_LARGE && !strcmp(data, "a=7\n"));
  assert(cas_workspace_append(data, sizeof(data), 65536) == -1 && !strcmp(data, "a=7\n"));
  strcpy(data, "a=7");
  assert(cas_workspace_append(data, sizeof(data), CAS_ENGINE_HEAP_LARGE) == 0);
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_LARGE && !strcmp(data, "a=7\n"));
  char unterminated[2] = {'a', 'b'};
  assert(cas_workspace_append(unterminated, sizeof(unterminated), CAS_ENGINE_HEAP_LARGE) == -1 &&
         unterminated[0] == 'a' && unterminated[1] == 'b');
  puts("compact session: short I/O, CRC/trailing recovery, failure receipts, 100 generations PASS");
  puts("workspace: CRC persistence, legacy default, malformed/duplicate records, bounded append "
       "PASS");
  return 0;
}
