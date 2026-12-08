#include "ax_shell_settings.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

struct slot_file {
  ax_u8 bytes[64];
  ax_u32 length, exists;
};
static struct slot_file files[2];
static ax_i32 active;
static ax_u32 position, writing, opened, closed, writes, directories, chunk;
static ax_i32 fail_write_after;
static ax_status close_error, write_close_error;
static ax_u32 corrupt_write, directory_is_file;
static const struct ax_shell_preferences english = {1, 0, 0}, chinese = {2, 3, 1};

static void clear_bytes(void* data, size_t bytes) {
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(data, 0, bytes);
}
static void copy_bytes(void* out, const void* data, size_t bytes) {
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(out, data, bytes);
}
static void reset(void) {
  clear_bytes(files, sizeof(files));
  active = -1;
  position = writing = opened = closed = writes = directories = 0;
  chunk = 7;
  fail_write_after = -1;
  close_error = write_close_error = AX_OK;
  corrupt_write = directory_is_file = 0;
}
static ax_i32 open_file(void* context, const char* path, ax_u32 flags) {
  (void)context;
  assert(active == -1);
  ax_u32 slot = !strcmp(path, "/System/Settings/shell.a") ? 0u : 1u;
  assert(slot == 0 || !strcmp(path, "/System/Settings/shell.b"));
  if (flags == AX_PATH_READ && !files[slot].exists)
    return AX_E_NOT_FOUND;
  writing = flags != AX_PATH_READ;
  if (writing) {
    assert(flags == (AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE));
    files[slot].exists = 1;
    files[slot].length = 0;
  }
  active = (ax_i32)slot;
  position = 0;
  ++opened;
  return 1;
}
static ax_i32 read_file(void* context, ax_i32 handle, void* out, ax_u32 bytes) {
  (void)context;
  assert(handle == 1 && active >= 0 && !writing);
  ax_u32 available = files[active].length - position;
  if (bytes > available)
    bytes = available;
  if (bytes > chunk)
    bytes = chunk;
  copy_bytes(out, files[active].bytes + position, bytes);
  position += bytes;
  return (ax_i32)bytes;
}
static ax_i32 write_file(void* context, ax_i32 handle, const void* data, ax_u32 bytes) {
  (void)context;
  assert(handle == 1 && active >= 0 && writing);
  ++writes;
  if (fail_write_after >= 0 && position >= (ax_u32)fail_write_after)
    return AX_E_NO_SPACE;
  if (bytes > chunk)
    bytes = chunk;
  assert(position + bytes <= sizeof(files[active].bytes));
  copy_bytes(files[active].bytes + position, data, bytes);
  position += bytes;
  files[active].length = position;
  return (ax_i32)bytes;
}
static ax_status close_file(void* context, ax_i32 handle) {
  (void)context;
  assert(handle == 1 && active >= 0);
  if (writing && corrupt_write)
    files[active].bytes[31] ^= 1;
  ax_status status = writing && write_close_error ? write_close_error : close_error;
  active = -1;
  writing = 0;
  ++closed;
  return status;
}
static ax_status make_directory(void* context, const char* path) {
  (void)context;
  assert(!strcmp(path, "/System") || !strcmp(path, "/System/Settings"));
  ++directories;
  return AX_E_EXISTS;
}
static ax_status stat_path(void* context, const char* path, struct ax_path_info* out) {
  (void)context;
  (void)path;
  *out = (struct ax_path_info){.attributes = directory_is_file ? 0 : AX_PATH_DIRECTORY};
  return AX_OK;
}
static const struct ax_path_api paths = {
    .size = sizeof(paths), .open = open_file, .stat = stat_path, .mkdir = make_directory};
static const struct ax_api api = {.size = sizeof(api),
                                  .file_read = read_file,
                                  .file_write = write_file,
                                  .file_close = close_file,
                                  .paths = &paths};
static void seed(ax_u32 slot, const struct ax_shell_preferences* values, ax_u32 generation) {
  assert(ax_shell_settings_encode(values, generation, files[slot].bytes) == AX_OK);
  files[slot].length = AX_SHELL_SETTINGS_BYTES;
  files[slot].exists = 1;
}
static void no_handles(void) {
  assert(active == -1 && opened == closed);
}

static void record_contract(void) {
  /* Independently generated with Python struct.pack('<IHHIIIII') and zlib.crc32. */
  static const ax_u8 expected[32] = {0x41, 0x58, 0x53, 0x31, 0x20, 0x00, 0x01, 0x00,
                                     0xfe, 0xff, 0xff, 0xff, 0x02, 0x00, 0x00, 0x00,
                                     0x03, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00,
                                     0x00, 0x00, 0x00, 0x00, 0xe2, 0x01, 0xa5, 0x43};
  ax_u8 record[33];
  assert(ax_shell_settings_encode(&chinese, 0xFFFFFFFEu, record) == AX_OK);
  assert(!memcmp(record, expected, sizeof(expected)));
  struct ax_shell_preferences values = english;
  ax_u32 generation = 123;
  for (ax_u32 bytes = 0; bytes < 32; ++bytes) {
    assert(ax_shell_settings_decode(record, bytes, &values, &generation) == AX_E_TYPE);
    assert(!memcmp(&values, &english, sizeof(values)) && generation == 123);
  }
  assert(ax_shell_settings_decode(record, 33, &values, &generation) == AX_E_TYPE);
  for (ax_u32 byte = 0; byte < 32; ++byte) {
    record[byte] ^= 1;
    ax_status status = ax_shell_settings_decode(record, 32, &values, &generation);
    assert(status == AX_E_TYPE || status == AX_E_ABI);
    assert(!memcmp(&values, &english, sizeof(values)) && generation == 123);
    record[byte] ^= 1;
  }
  assert(ax_shell_settings_decode(record, 32, &values, &generation) == AX_OK);
  assert(generation == 0xFFFFFFFEu && !memcmp(&values, &chinese, sizeof(values)));
  for (ax_u32 mode = 0; mode <= AX_SHELL_STATUS_MAX; ++mode) {
    struct ax_shell_preferences preference = {2, mode, 3};
    assert(ax_shell_settings_encode(&preference, mode + 1u, record) == AX_OK);
    assert(ax_shell_settings_decode(record, 32, &values, &generation) == AX_OK);
    assert(values.language == 2 && values.status == mode && values.sort == 3);
    assert(generation == mode + 1u);
  }
  values.status = AX_SHELL_STATUS_MAX + 1u;
  assert(ax_shell_settings_encode(&values, 1, record) == AX_E_ARGUMENT);
}

static void alternating_slots(void) {
  reset();
  struct ax_shell_settings state;
  assert(ax_shell_settings_load(&api, &state) == AX_OK);
  assert(state.active_slot == AX_SHELL_SETTINGS_NO_SLOT && !state.valid_slots && !writes);
  assert(ax_shell_settings_save(&api, &state, &english) == AX_OK);
  assert(state.active_slot == 0 && state.generation == 1 && state.valid_slots == 1);
  ax_u8 previous[32];
  copy_bytes(previous, files[0].bytes, sizeof(previous));
  assert(ax_shell_settings_save(&api, &state, &chinese) == AX_OK);
  assert(state.active_slot == 1 && state.generation == 2 && state.valid_slots == 3);
  assert(!memcmp(previous, files[0].bytes, sizeof(previous)));
  assert(ax_shell_settings_load(&api, &state) == AX_OK && state.values.language == 2);
  files[1].bytes[20] ^= 1;
  assert(ax_shell_settings_load(&api, &state) == AX_OK);
  assert(state.active_slot == 0 && state.generation == 1 && state.values.language == 1);
  no_handles();
}

static void failures_preserve_previous(void) {
  for (ax_u32 mode = 0; mode < 4; ++mode) {
    reset();
    seed(0, &english, 4);
    struct ax_shell_settings state;
    assert(ax_shell_settings_load(&api, &state) == AX_OK);
    struct ax_shell_settings before = state;
    ax_u8 previous[32];
    copy_bytes(previous, files[0].bytes, sizeof(previous));
    if (mode == 0)
      fail_write_after = 7;
    else if (mode == 1)
      corrupt_write = 1;
    else if (mode == 2)
      directory_is_file = 1;
    else
      write_close_error = AX_E_IO;
    assert(ax_shell_settings_save(&api, &state, &chinese) < 0);
    assert(!memcmp(&state, &before, sizeof(state)));
    assert(!memcmp(previous, files[0].bytes, sizeof(previous)));
    no_handles();
  }
  reset();
  seed(0, &english, 4);
  struct ax_shell_settings state;
  assert(ax_shell_settings_load(&api, &state) == AX_OK);
  close_error = AX_E_IO;
  assert(ax_shell_settings_save(&api, &state, &chinese) == AX_E_IO && !writes);
  no_handles();
}

static void serial_order_and_unknown_versions(void) {
  reset();
  seed(0, &english, 0xFFFFFFFFu);
  struct ax_shell_settings state;
  assert(ax_shell_settings_load(&api, &state) == AX_OK);
  assert(ax_shell_settings_save(&api, &state, &chinese) == AX_OK);
  assert(state.generation == 0 && state.active_slot == 1);
  assert(ax_shell_settings_load(&api, &state) == AX_OK && state.values.language == 2);
  reset();
  seed(0, &english, 10);
  seed(1, &english, 10);
  assert(ax_shell_settings_load(&api, &state) == AX_OK && state.active_slot == 0);
  seed(1, &chinese, 10);
  assert(ax_shell_settings_load(&api, &state) == AX_E_DIRTY && state.blocked == AX_E_DIRTY);
  assert(ax_shell_settings_save(&api, &state, &english) == AX_E_DIRTY && !writes);
  seed(1, &english, 0x8000000Au);
  assert(ax_shell_settings_load(&api, &state) == AX_E_DIRTY);
  reset();
  seed(0, &english, 10);
  seed(1, &chinese, 11);
  files[1].bytes[6] = 2; /* Unknown version is protected even if its future CRC is unknown. */
  assert(ax_shell_settings_load(&api, &state) == AX_E_ABI && state.values.language == 1);
  assert(ax_shell_settings_save(&api, &state, &english) == AX_E_ABI && !writes);
  reset();
  seed(0, &english, 10);
  assert(ax_shell_settings_load(&api, &state) == AX_OK);
  seed(1, &chinese, 11); /* A child/host wrote a new record while the page was open. */
  assert(ax_shell_settings_save(&api, &state, &english) == AX_E_BUSY && !writes);
  no_handles();
}

int main(void) {
  record_contract();
  alternating_slots();
  failures_preserve_previous();
  serial_order_and_unknown_versions();
  puts("settings: record vectors, alternating slots, recovery and serial ordering passed");
  return 0;
}
