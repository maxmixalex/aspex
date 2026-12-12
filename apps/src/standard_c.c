/* Independent standard-C example. All private files survive new runs. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "aspex_sdk.h"
#include "aspex_text.h"
#include "aspex_display.h"

static int compare(const void* a, const void* b) {
  int x = *(const int*)a, y = *(const int*)b;
  return (x > y) - (x < y);
}

static int basic_example(void) {
  int* values = calloc(6, sizeof(*values));
  if (!values)
    return 0;
  for (int i = 0; i < 6; i++)
    values[i] = 6 - i;
  int* grown = realloc(values, 48 * sizeof(*values));
  if (!grown) {
    free(values);
    return 0;
  }
  qsort(grown, 6, sizeof(*grown), compare);
  int sum = 0;
  for (int i = 0; i < 6; i++)
    sum += grown[i];
  free(grown);
  /* The expected sum is checked before writing its fixed result text. Avoid
   * linking newlib's floating-point formatter just for this integer example. */
  static const char expected[] = "Aspex C: sorted sum=21\n";
  char actual[64];
  if (sum != 21)
    return 0;
  FILE* file = fopen("standard-c.txt", "w");
  if (!file)
    return 0;
  int written = fputs(expected, file), closed = fclose(file);
  if (written == EOF || closed)
    return 0;
  file = fopen("standard-c.txt", "r");
  if (!file)
    return 0;
  int valid = fgets(actual, sizeof(actual), file) != NULL && !strcmp(expected, actual);
  return fclose(file) == 0 && valid;
}

static int random_access(const char* path) {
  static const char initial[] = "0123456789";
  static const char expected[] = "0123AB67Q9XY";
  FILE* file = fopen(path, "w+");
  if (!file)
    return 0;
  int valid = fwrite(initial, 1, sizeof(initial) - 1, file) == sizeof(initial) - 1;
  valid = valid && fseek(file, 4, SEEK_SET) == 0 && fputs("AB", file) != EOF;
  int closed = fclose(file);
  if (!valid || closed)
    return 0;
  file = fopen(path, "r+");
  if (!file)
    return 0;
  valid = fseek(file, -2, SEEK_END) == 0 && ftell(file) == 8 && fgetc(file) == '8';
  valid = valid && fseek(file, -1, SEEK_CUR) == 0 && fputc('Q', file) == 'Q';
  closed = fclose(file);
  if (!valid || closed)
    return 0;
  file = fopen(path, "a+");
  if (!file)
    return 0;
  /* Append writes must remain at EOF even after a read-position seek. */
  valid = fseek(file, 0, SEEK_SET) == 0 && fputs("XY", file) != EOF;
  valid = valid && fflush(file) == 0 && fseek(file, 0, SEEK_SET) == 0;
  char actual[sizeof(expected)];
  valid = valid && fread(actual, 1, sizeof(expected) - 1, file) == sizeof(expected) - 1;
  valid = valid && !memcmp(actual, expected, sizeof(expected) - 1) && fgetc(file) == EOF;
  closed = fclose(file);
  if (!valid || closed)
    return 0;
  file = fopen(path, "r+");
  if (!file)
    return 0;
  valid = fseek(file, 15, SEEK_SET) == 0 && fputc('Z', file) == 'Z';
  valid = valid && fflush(file) == 0 && fseek(file, 11, SEEK_SET) == 0;
  char tail[5];
  static const char expected_tail[5] = {'Y', 0, 0, 0, 'Z'};
  valid = valid && fread(tail, 1, sizeof(tail), file) == sizeof(tail);
  valid = valid && !memcmp(tail, expected_tail, sizeof(tail)) && fgetc(file) == EOF;
  closed = fclose(file);
  return valid && closed == 0;
}

static int next_run(const char* path, ax_u32* count) {
  FILE* file = fopen(path, "a+");
  if (!file)
    return 0;
  int valid = fseek(file, 0, SEEK_END) == 0;
  long length = valid ? ftell(file) : -1;
  ax_u32 previous = 0;
  valid = valid && length >= 0 && length % (long)sizeof(previous) == 0;
  if (valid && length) {
    valid = fseek(file, -(long)sizeof(previous), SEEK_END) == 0;
    valid = valid && fread(&previous, sizeof(previous), 1, file) == 1;
  }
  valid = valid && previous != 0xFFFFFFFFu;
  if (valid) {
    *count = previous + 1;
    valid = fseek(file, 0, SEEK_END) == 0 && fwrite(count, sizeof(*count), 1, file) == 1;
  }
  int closed = fclose(file);
  return valid && closed == 0;
}

static int allocation_failure(void) {
  /* Below the original allocator's 0x0FFFF000-byte page-count limit, but larger
   * than available RAM. Include SDK bookkeeping within that representable range
   * so this exercises original allocation failure, not an adapter size guard. */
  const size_t unavailable = 0x08000000u;
  errno = 0;
  void* large = malloc(unavailable);
  int valid = large == NULL && errno == ENOMEM;
  free(large);
  unsigned char* small = malloc(16);
  if (!small)
    return 0;
  small[0] = 0x5A;
  errno = 0;
  void* replacement = realloc(small, unavailable);
  if (replacement) {
    free(replacement);
    return 0;
  }
  valid = valid && errno == ENOMEM && small[0] == 0x5A;
  free(small);
  return valid;
}

static int resource_filename(const char* name) {
  static const char expected[] = "sdk.txt";
  for (size_t i = 0; i < sizeof(expected); ++i) {
    unsigned char c = (unsigned char)name[i];
    if (c >= 'A' && c <= 'Z')
      c += 'a' - 'A';
    if (c != (unsigned char)expected[i])
      return 0;
  }
  return 1;
}

static int external_resource(void) {
  static const char expected[] = "Aspex standard C external resource\n";
  struct aspex_directory* directory = aspex_opendir("ASPEX:/Resources");
  if (!directory)
    return 0;
  struct ax_directory_entry entry;
  int found = 0, status;
  while ((status = aspex_readdir(directory, &entry)) == 1) {
    /* FAT preserves LFN spelling and the short-name NTRes case flags. */
    if (resource_filename(entry.name))
      found = 1;
  }
  int closed = aspex_closedir(directory);
  if (status != 0 || closed || !found)
    return 0;
  FILE* file = fopen("ASPEX:/Resources/sdk.txt", "rb");
  if (!file)
    return 0;
  char actual[sizeof(expected)];
  int valid = fseek(file, 0, SEEK_END) == 0 && ftell(file) == (long)sizeof(expected) - 1;
  valid = valid && fseek(file, 0, SEEK_SET) == 0;
  valid = valid && fread(actual, 1, sizeof(expected) - 1, file) == sizeof(expected) - 1;
  valid = valid && !memcmp(actual, expected, sizeof(expected) - 1);
  closed = fclose(file);
  return valid && closed == 0;
}

#define LARGE_RESOURCE_BYTES (1024u * 1024u + 513u)
static int resource_chunk(FILE* file, unsigned char buffer[512], ax_u32 offset, size_t count) {
  if (fread(buffer, 1, count, file) != count)
    return 0;
  for (size_t i = 0; i < count; ++i) {
    ax_u32 at = offset + (ax_u32)i;
    unsigned char expected = (unsigned char)((at * 37u) ^ (at >> 8) ^ (at >> 16) ^ 0xA5u);
    if (buffer[i] != expected)
      return 0;
  }
  return 1;
}

static int large_resource(void) {
  FILE* file = fopen("ASPEX:/Resources/sdk-large.dat", "rb");
  if (!file)
    return 0;
  /* Both the application's chunk and newlib's buffering stay bounded at 512 bytes. */
  unsigned char buffer[512];
  int valid = setvbuf(file, NULL, _IOFBF, sizeof(buffer)) == 0;
  valid = valid && fseek(file, 0, SEEK_END) == 0 && ftell(file) == (long)LARGE_RESOURCE_BYTES;
  valid = valid && fseek(file, 0, SEEK_SET) == 0;
  for (ax_u32 offset = 0; valid && offset < LARGE_RESOURCE_BYTES;) {
    size_t count = LARGE_RESOURCE_BYTES - offset;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    valid = resource_chunk(file, buffer, offset, count);
    offset += (ax_u32)count;
  }
  valid = valid && fgetc(file) == EOF && feof(file) && !ferror(file);
  /* Cross sector, cluster, 64 KiB and 1 MiB boundaries after reaching EOF. */
  static const ax_u32 boundaries[] = {511, 4095, 65535, 1048575};
  for (size_t i = 0; valid && i < sizeof(boundaries) / sizeof(boundaries[0]); ++i) {
    ax_u32 offset = boundaries[i];
    valid = fseek(file, (long)offset, SEEK_SET) == 0 && ftell(file) == (long)offset;
    valid = valid && !feof(file) && resource_chunk(file, buffer, offset, sizeof(buffer));
    valid = valid && fseek(file, -1, SEEK_CUR) == 0;
    valid = valid && resource_chunk(file, buffer, offset + 511u, 1);
  }
  valid = valid && fseek(file, -513, SEEK_END) == 0;
  valid = valid && resource_chunk(file, buffer, LARGE_RESOURCE_BYTES - 513, sizeof(buffer));
  valid = valid && resource_chunk(file, buffer, LARGE_RESOURCE_BYTES - 1, 1);
  valid = valid && ftell(file) == (long)LARGE_RESOURCE_BYTES && fgetc(file) == EOF && !ferror(file);
  int closed = fclose(file);
  return valid && closed == 0;
}

static void result_line(const struct ax_api* api, void* surface, ax_i32 y, const char* label,
                        int passed, ax_u32 runs) {
  char number[11]; /* Ten decimal digits cover the full ax_u32 range. */
  size_t offset = sizeof(number) - 1;
  number[offset] = 0;
  do {
    number[--offset] = (char)('0' + runs % 10u);
    runs /= 10u;
  } while (runs);
  /* All callers use fixed labels of at most eleven characters. These three
   * pieces have the same six-pixel spacing as the former formatted string. */
  ax_i32 status_x = 8 + 6 * ((ax_i32)strlen(label) + 1);
  aspex_draw_text(api, surface, 8, y, label, 7);
  aspex_draw_text(api, surface, status_x, y, passed ? "PASS" : "FAIL", 7);
  aspex_draw_text(api, surface, status_x + 30, y, number + offset, 7);
}

int main(void) {
  const struct ax_api* api = aspex_api();
  if (!api || api->minor < 7 || api->size < AX_API_V1_6_BYTES)
    return 1;
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 2;
  unsigned failed;
  for (;;) {
    ax_u32 private_runs = 0, public_runs = 0;
    int memory = allocation_failure();
    int basic = basic_example();
    int private_files =
        random_access("stdio-seek.txt") && next_run("stdio-runs.dat", &private_runs);
    int public_files = random_access("ASPEX:/Documents/stdio-seek.txt") &&
                       next_run("/Documents/stdio-runs.dat", &public_runs);
    int external = external_resource();
    int large = large_resource();
    failed = (basic ? 0u : 1u) | (private_files ? 0u : 2u) | (public_files ? 0u : 4u) |
             (memory ? 0u : 8u) | (external ? 0u : 16u) | (large ? 0u : 32u);
    for (ax_i32 y = 0; y < 127; ++y)
      api->line(surface, 0, y, 255, y, 0);
    aspex_draw_text(api, surface, 65, 5, "STANDARD C FILES", 7);
    result_line(api, surface, 23, "C LIBRARY", basic, 21);
    result_line(api, surface, 39, "PRIVATE RUN", private_files, private_runs);
    result_line(api, surface, 55, "PUBLIC RUN", public_files, public_runs);
    aspex_draw_text(api, surface, 8, 71, memory ? "OOM RECOVERY PASS" : "OOM RECOVERY FAIL", 7);
    aspex_draw_text(api, surface, 8, 87, external ? "RESOURCE FILE PASS" : "NEED RESOURCES/SDK.TXT",
                    7);
    aspex_draw_text(api, surface, 8, 99, large ? "1 MIB RESOURCE PASS" : "SDK-LARGE.DAT FAIL", 7);
    aspex_draw_text(api, surface, 8, 110, "F1 RUN AGAIN    F6 SHELL", 7);
    /* Request display transfer without restoring the original UI view. */
    ax_status presented = aspex_display_present(api);
    if (presented && presented != AX_E_UNAVAILABLE)
      return 4;
    for (;;) {
      ax_u32 key = api->key_wait(100);
      if (key == AX_KEY_F6 || key == AX_KEY_ON_C) {
        if (api->managed_redraw(api->context) != AX_OK)
          return 3;
        /* Keep the explicit C exit path exercised after all files are closed. */
        exit((int)failed);
      }
      if (key == AX_KEY_F1)
        break;
    }
  }
}
