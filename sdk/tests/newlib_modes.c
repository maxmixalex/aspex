/* Execute pinned ARM newlib stdio and the production SDK port. Only the
 * Runtime API boundaries are replaced; this is not original-OS acceptance. */
#include "aspex_sdk.h"
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* Exercise the real example's resource validation without its graphical loop. */
#define main standard_c_example_main
#include "../../apps/src/standard_c.c"
#undef main

extern int _open(const char*, int, ...);
extern ax_status axf_app_entry(const struct ax_api*, const struct ax_call*, struct ax_result*);
_Static_assert(O_BINARY == 0x10000, "Pinned ARM newlib binary flag");

static unsigned char memory[262144];
static ax_u32 used, opened, closed, last_mode, last_namespace, position, directory_position;
static const char* resource_case = "SDK.TXT";
static const char* resource_data = "Aspex standard C external resource\n";
/* The ARM harness supplies the independently generated Python fixture bytes. */
const unsigned char* large_resource_data;
static ax_u32 large_bytes = LARGE_RESOURCE_BYTES, large_corrupt_at = UINT32_MAX;
static ax_u32 large_error_at = UINT32_MAX, large_max_read, large_total_read;
static int large_active, large_missing, large_seek_error, large_close_error;
static void* test_allocate(void* context, ax_u32 bytes) {
  (void)context;
  bytes = (bytes + 15u) & ~15u;
  if (bytes > sizeof(memory) - used)
    return NULL;
  void* result = memory + used;
  used += bytes;
  return result;
}
static ax_status test_release(void* context, void* pointer) {
  (void)context;
  (void)pointer;
  return AX_OK;
}
static void* test_reallocate(void* context, void* pointer, ax_u32 bytes) {
  (void)context;
  (void)pointer;
  (void)bytes;
  return NULL; /* No operation in this bounded stdio test requires realloc. */
}
static ax_i32 test_open(ax_u32 space, ax_u32 mode) {
  large_active = 0;
  ++opened;
  last_namespace = space;
  last_mode = mode;
  position = 0;
  return 1;
}
static ax_i32 named_open(void* context, const char* path, ax_u32 mode) {
  (void)context;
  (void)path;
  return test_open(0, mode);
}
static ax_i32 workspace_open(void* context, const char* path, ax_u32 mode) {
  (void)context;
  (void)path;
  return test_open(1, mode);
}
static ax_i32 exchange_open(void* context, const char* path, ax_u32 mode) {
  (void)context;
  int large = !strcmp(path, "/Resources/sdk-large.dat");
  if (large && large_missing)
    return AX_E_NOT_FOUND;
  ax_i32 result = test_open(2, mode);
  large_active = large;
  return result;
}
static ax_status test_close(void* context, ax_i32 handle) {
  (void)context;
  (void)handle;
  ++closed;
  return large_active && large_close_error ? AX_E_IO : AX_OK;
}
static ax_i32 test_read(void* context, ax_i32 handle, void* buffer, ax_u32 bytes) {
  (void)context;
  (void)handle;
  ax_u32 length = large_active ? large_bytes : (ax_u32)strlen(resource_data);
  if (large_active && position >= large_error_at)
    return AX_E_IO;
  if (position >= length)
    return 0;
  if (bytes > length - position)
    bytes = length - position;
  if (large_active && bytes > large_error_at - position)
    bytes = large_error_at - position;
  for (ax_u32 i = 0; i < bytes; ++i) {
    ax_u32 at = position + i;
    ((unsigned char*)buffer)[i] = large_active ? large_resource_data[at] ^ (at == large_corrupt_at)
                                               : (unsigned char)resource_data[at];
  }
  if (large_active) {
    if (bytes > large_max_read)
      large_max_read = bytes;
    large_total_read += bytes;
  }
  position += bytes;
  return (ax_i32)bytes;
}
static ax_i32 test_write(void* context, ax_i32 handle, const void* buffer, ax_u32 bytes) {
  (void)context;
  (void)handle;
  (void)buffer;
  return (ax_i32)bytes;
}
static ax_i32 test_size(void* context, ax_i32 handle) {
  (void)context;
  (void)handle;
  return large_active ? (ax_i32)large_bytes : (ax_i32)strlen(resource_data);
}
static ax_i32 test_seek(void* context, ax_i32 handle, ax_i32 offset, ax_u32 origin) {
  (void)context;
  (void)handle;
  if (large_active && large_seek_error)
    return AX_E_IO;
  ax_i32 start = origin == AX_SEEK_SET   ? 0
                 : origin == AX_SEEK_CUR ? (ax_i32)position
                 : large_active          ? (ax_i32)large_bytes
                                         : (ax_i32)strlen(resource_data);
  if (offset < -start)
    return AX_E_ARGUMENT;
  position = (ax_u32)(start + offset);
  return (ax_i32)position;
}
static ax_i32 directory_open(void* context, const char* path) {
  (void)context;
  if (strcmp(path, "/Resources"))
    return AX_E_NOT_FOUND;
  directory_position = 0;
  return 2;
}
static ax_i32 directory_read(void* context, ax_i32 handle, struct ax_directory_entry* entry) {
  (void)context;
  (void)handle;
  if (directory_position++)
    return 0;
  *entry = (struct ax_directory_entry){0};
  size_t length = strlen(resource_case);
  if (length >= sizeof(entry->name))
    return AX_E_RANGE;
  for (size_t i = 0; i <= length; ++i)
    entry->name[i] = resource_case[i];
  return 1;
}
static ax_status directory_close(void* context, ax_i32 handle) {
  (void)context;
  (void)handle;
  return AX_OK;
}

int main(void) {
  static const char* const names[] = {"note",        "workspace:note", "ASPEX:/note",
                                      "aspex:/note", "/note",          "exchange:/note"};
  static const struct {
    const char* mode;
    ax_u32 named, exchange;
  } cases[] = {
      {"r", AX_FILE_READ, AX_PATH_READ},
      {"rb", AX_FILE_READ, AX_PATH_READ},
      {"w", AX_FILE_WRITE, AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE},
      {"wb", AX_FILE_WRITE, AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE},
      {"a", AX_FILE_APPEND, AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_APPEND},
      {"ab", AX_FILE_APPEND, AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_APPEND},
      {"r+", AX_FILE_UPDATE, AX_PATH_READ | AX_PATH_WRITE},
      {"rb+", AX_FILE_UPDATE, AX_PATH_READ | AX_PATH_WRITE},
      {"r+b", AX_FILE_UPDATE, AX_PATH_READ | AX_PATH_WRITE},
      {"w+", AX_FILE_REPLACE, AX_PATH_READ | AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE},
      {"wb+", AX_FILE_REPLACE, AX_PATH_READ | AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE},
      {"a+", AX_FILE_APPEND_READ, AX_PATH_READ | AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_APPEND},
      {"ab+", AX_FILE_APPEND_READ, AX_PATH_READ | AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_APPEND},
  };
  for (ax_u32 space = 0; space < sizeof(names) / sizeof(names[0]); ++space) {
    for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
      FILE* file = fopen(names[space], cases[i].mode);
      if (!file)
        return 100 + (int)(space * 20 + i);
      int matched = last_namespace == (space < 2 ? space : 2) &&
                    last_mode == (space >= 2 ? cases[i].exchange : cases[i].named);
      int close_status = fclose(file);
      if (!matched)
        return 200 + (int)(space * 20 + i);
      if (close_status)
        return 300 + (int)(space * 20 + i);
    }
    ax_u32 before = opened;
    /* O_TEXT is not defined by this ARM profile; neither it nor O_NONBLOCK
     * gains support when the real binary-mode flag is normalized. */
    if (_open(names[space], O_RDONLY | O_BINARY | O_NONBLOCK) != -1 || errno != ENOTSUP ||
        _open(names[space], O_RDONLY | 0x20000) != -1 || errno != ENOTSUP || opened != before)
      return 400 + (int)space;
  }
  static const char* const spellings[] = {"sdk.txt", "SDK.TXT", "sdk.TXT", "SDK.txt", "Sdk.Txt"};
  for (size_t i = 0; i < sizeof(spellings) / sizeof(spellings[0]); ++i) {
    resource_case = spellings[i];
    if (!external_resource())
      return 500 + (int)i;
  }
  resource_case = "sdk.txt.extra";
  if (external_resource())
    return 600;
  resource_case = "sdk.txt";
  resource_data = "Aspex standard C external resourcE\n";
  if (external_resource())
    return 601;
  resource_data = "Aspex standard C external resource\r\n";
  if (external_resource())
    return 602;
  if (!large_resource_data || !large_resource() || large_max_read > 512 ||
      large_total_read < LARGE_RESOURCE_BYTES)
    return 610;
  large_missing = 1;
  if (large_resource())
    return 611;
  large_missing = 0;
  for (ax_u32 length = LARGE_RESOURCE_BYTES - 1; length <= LARGE_RESOURCE_BYTES + 1; length += 2) {
    large_bytes = length;
    if (large_resource())
      return 612;
  }
  large_bytes = LARGE_RESOURCE_BYTES;
  large_corrupt_at = 65536;
  if (large_resource())
    return 613;
  large_corrupt_at = UINT32_MAX;
  large_error_at = 4097;
  if (large_resource())
    return 614;
  large_error_at = UINT32_MAX;
  large_seek_error = 1;
  if (large_resource())
    return 615;
  large_seek_error = 0;
  large_close_error = 1;
  if (large_resource())
    return 616;
  large_close_error = 0;
  return opened == closed ? 0 : 700;
}

int newlib_modes_entry(void) {
  static const struct ax_path_api paths = {.size = sizeof(paths),
                                           .open = exchange_open,
                                           .dir_open = directory_open,
                                           .dir_read = directory_read,
                                           .dir_close = directory_close};
  static const struct ax_api api = {
      .magic = AX_API_MAGIC,
      .major = 1,
      .minor = 6,
      .size = sizeof(api),
      .capabilities = AX_CAP_MEMORY | AX_CAP_REALLOC | AX_CAP_APP_FILES | AX_CAP_NAMED_FILES |
                      AX_CAP_WORKSPACE_FILES | AX_CAP_FILE_SEEK | AX_CAP_PATH_FILES,
      .context = memory,
      .file_read = test_read,
      .file_write = test_write,
      .file_close = test_close,
      .mem_alloc = test_allocate,
      .mem_free = test_release,
      .file_open_named = named_open,
      .mem_realloc = test_reallocate,
      .file_open_workspace = workspace_open,
      .file_seek = test_seek,
      .file_size = test_size,
      .paths = &paths};
  struct ax_result result = {0};
  struct ax_call call = {0};
  ax_status status = axf_app_entry(&api, &call, &result);
  return status ? 800 : (int)result.value.number;
}
