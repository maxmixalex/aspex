/* SPDX-License-Identifier: GPL-2.0-or-later
 * Synthetic provider for executing the SAME notebook failure assertions on
 * ARM. The production SDK pager and notebook are linked unchanged. */
#ifndef CAS_NOTEBOOK_ARM_IO_H
#define CAS_NOTEBOOK_ARM_IO_H
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define EOF (-1)
#define SEEK_SET 0
unsigned cas_notebook_checks, cas_notebook_failure;
_Noreturn static void test_failure(unsigned line) {
  cas_notebook_failure = line;
  __asm__ volatile("bkpt 0");
  for (;;) {
  }
}
#define assert(condition)                                                                          \
  do {                                                                                             \
    ++cas_notebook_checks;                                                                         \
    if (!(condition))                                                                              \
      test_failure(__LINE__);                                                                      \
  } while (0)
#define abort() test_failure(__LINE__)
typedef struct {
  unsigned char data[CAS_NOTEBOOK_LOGICAL_BYTES];
  unsigned bytes, position, exists, open;
} FILE;
/* One transient file and two independent dual-slot format namespaces. */
static FILE fixture_files[5];
/* Keep the original provider's total 27,000-byte backing, but model malloc
 * using aligned live extents. Three 9,000-byte slots falsely rejected the
 * fourth small allocation after the UI adopted dynamic math documents. */
static union {
  uint64_t alignment;
  unsigned char bytes[27000];
} fixture_memory;
static struct {
  size_t offset, bytes;
} fixture_allocations[16];
static void* malloc(size_t bytes) {
  if (!bytes || bytes > sizeof(fixture_memory.bytes) - 7u)
    return NULL;
  bytes = (bytes + 7u) & ~(size_t)7u;
  unsigned slot = 0;
  while (slot < 16 && fixture_allocations[slot].bytes)
    ++slot;
  if (slot == 16)
    return NULL;
  size_t offset = 0;
  for (;;) {
    size_t next = offset;
    for (unsigned i = 0; i < 16; ++i)
      if (fixture_allocations[i].bytes &&
          offset < fixture_allocations[i].offset + fixture_allocations[i].bytes &&
          offset + bytes > fixture_allocations[i].offset &&
          next < fixture_allocations[i].offset + fixture_allocations[i].bytes)
        next = fixture_allocations[i].offset + fixture_allocations[i].bytes;
    if (next == offset)
      break;
    offset = next;
  }
  if (offset > sizeof(fixture_memory.bytes) || bytes > sizeof(fixture_memory.bytes) - offset)
    return NULL;
  fixture_allocations[slot].offset = offset;
  fixture_allocations[slot].bytes = bytes;
  return fixture_memory.bytes + offset;
}
static void free(void* value) {
  for (unsigned i = 0; i < 16; ++i)
    if (fixture_allocations[i].bytes &&
        fixture_memory.bytes + fixture_allocations[i].offset == value) {
      fixture_allocations[i].bytes = 0;
      return;
    }
  abort();
}
static FILE* tmpfile(void) {
  FILE* file = fixture_files;
  assert(!file->open);
  file->bytes = file->position = 0;
  file->exists = file->open = 1;
  return file;
}
static FILE* fopen(const char* name, const char* mode) {
  unsigned slot = !strcmp(name, "history2.0.cas")   ? 1
                  : !strcmp(name, "history2.1.cas") ? 2
                  : !strcmp(name, "history.0.cas")  ? 3
                  : !strcmp(name, "history.1.cas")  ? 4
                                                    : 0;
  assert(slot);
  FILE* file = fixture_files + slot;
  assert(!file->open);
  if (mode[0] == 'r' && !file->exists)
    return NULL;
  if (mode[0] == 'w')
    file->bytes = 0;
  file->exists = file->open = 1;
  file->position = 0;
  return file;
}
static int fclose(FILE* file) {
  assert(file->open);
  file->open = 0;
  if (file == fixture_files)
    file->exists = 0;
  return 0;
}
static int fseek(FILE* file, long offset, int origin) {
  assert(file->open && origin == SEEK_SET && offset >= 0 &&
         (unsigned long)offset <= sizeof(file->data));
  file->position = (unsigned)offset;
  return 0;
}
static size_t fread(void* output, size_t size, size_t bytes, FILE* file) {
  assert(file->open && size == 1);
  unsigned remaining = file->position < file->bytes ? file->bytes - file->position : 0;
  if (bytes > remaining)
    bytes = remaining;
  memcpy(output, file->data + file->position, bytes);
  file->position += bytes;
  return bytes;
}
static size_t fwrite(const void* input, size_t size, size_t bytes, FILE* file) {
  assert(file->open && size == 1 && bytes <= sizeof(file->data) - file->position);
  memcpy(file->data + file->position, input, bytes);
  file->position += bytes;
  if (file->bytes < file->position)
    file->bytes = file->position;
  return bytes;
}
static int fputc(int value, FILE* file) {
  unsigned char byte = (unsigned char)value;
  assert(fwrite(&byte, 1, 1, file) == 1);
  return byte;
}
static int remove(const char* name) {
  unsigned slot = !strcmp(name, "history2.0.cas")   ? 1
                  : !strcmp(name, "history2.1.cas") ? 2
                  : !strcmp(name, "history.0.cas")  ? 3
                  : !strcmp(name, "history.1.cas")  ? 4
                                                    : 0;
  assert(slot && fixture_files[slot].exists && !fixture_files[slot].open);
  fixture_files[slot].exists = 0;
  return 0;
}
static int snprintf(char* output, size_t capacity, const char* format, unsigned value) {
  assert(!strcmp(format, "case%u") && capacity >= 7 && value < 100);
  memcpy(output, "case", 4);
  unsigned at = 4;
  if (value >= 10)
    output[at++] = (char)('0' + value / 10);
  output[at++] = (char)('0' + value % 10);
  output[at] = 0;
  return (int)at;
}
#define main cas_notebook_test
#endif
