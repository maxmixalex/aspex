#include "ax_migration.h"
#include <stdio.h>
#include <stdlib.h>

static unsigned allocations, live, fail_at;
static void* allocate(void* context, uint32_t bytes) {
  (void)context;
  if (++allocations == fail_at)
    return NULL;
  void* result = malloc(bytes);
  if (result)
    ++live;
  return result;
}
static void release(void* context, void* data) {
  (void)context;
  if (data) {
    --live;
    free(data);
  }
}

int main(int argc, char** argv) {
  if (argc < 3 || argc > 5)
    return 90;
  unsigned kind = (unsigned)strtoul(argv[1], NULL, 10);
  fail_at = (unsigned)strtoul(argv[2], NULL, 10);
  uint8_t* input = NULL;
  uint32_t bytes = 0, capacity = 0;
  for (;;) {
    if (bytes == capacity) {
      if (capacity > UINT32_MAX / 2 - 4096) {
        free(input);
        return 91;
      }
      uint32_t next = capacity * 2 + 4096;
      void* grown = realloc(input, next);
      if (!grown) {
        free(input);
        return 92;
      }
      input = grown;
      capacity = next;
    }
    size_t got = fread(input + bytes, 1, capacity - bytes, stdin);
    bytes += (uint32_t)got;
    if (!got) {
      if (ferror(stdin)) {
        free(input);
        return 93;
      }
      break;
    }
  }
  if (kind == 5) {
    int valid = ax_migration_platform_app(input, bytes);
    free(input);
    return valid ? 0 : 3;
  }
  struct ax_migration_memory memory = {NULL, allocate, release};
  struct ax_migration_result result;
  uint8_t template[400] = {0};
  uint32_t mask = argc >= 4 ? (uint32_t)strtoul(argv[3], NULL, 10) : AX_MIGRATION_ALL_COMMANDS;
  int remove_platform = argc == 5 && strtoul(argv[4], NULL, 10);
  int status;
  if (remove_platform && kind == AX_MIGRATION_SETTINGS)
    status = ax_migration_settings_remove_platform(&memory, input, bytes, &result, mask);
  else
    status = ax_migration_file_select(&memory, (enum ax_migration_file_kind)kind, input, bytes,
                                      template, &result, mask);
  int io_failed = 0;
  if (!status)
    io_failed = fwrite(result.data, 1, result.bytes, stdout) != result.bytes;
  release(NULL, result.data);
  free(input);
  if (live)
    return 99;
  return io_failed ? 94 : status == -2 ? 4 : status ? 3 : 0;
}
