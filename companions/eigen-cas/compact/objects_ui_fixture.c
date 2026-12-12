/* SPDX-License-Identifier: GPL-2.0-or-later. ARM UI fixture, no original OS. */
#include "phase.h"
#include "aspex_display.h"
#include "objects.h"
#include <string.h>

static char checkpoint_buffer[CAS_MATH_CHECKPOINT_BYTES];
static char expression_buffer[CAS_EXPRESSION_BYTES];
static struct cas_view view;
static unsigned char raster[127][256];
static const ax_u32* keys;
static unsigned key_count, key_at, faults, draws, presented;
static unsigned enabled, lazy, singleton, empty, fail_at, reads, menu_extent;
static unsigned saved, file_live, file_opens, file_closes, file_position, close_failure;
static unsigned char saved_list[68];
static int context;
unsigned cas_objects_checks;
#define CHECK(value)                                                                               \
  do {                                                                                             \
    ++cas_objects_checks;                                                                          \
    if (!(value))                                                                                  \
      return __LINE__;                                                                             \
  } while (0)
static void* surface(void* owner) {
  if (owner != &context)
    ++faults;
  return raster;
}
static ax_status restore(void* owner) {
  (void)owner;
  ++faults;
  return AX_E_DIRTY;
}
static void line(void* target, ax_i32 left, ax_i32 y, ax_i32 right, ax_i32 bottom, ax_u32 shade) {
  if (target != raster || left < 0 || right < left || right >= 256 || y < 0 || y >= 127 ||
      bottom != y || (shade != 0 && shade != 2 && shade != 4 && shade != 7)) {
    ++faults;
    return;
  }
  for (ax_i32 x = left; x <= right; ++x)
    raster[y][x] = (unsigned char)shade;
  ++draws;
}
static void pixel(void* target, ax_i32 x, ax_i32 y, ax_u32 shade) {
  line(target, x, y, x, y, shade);
}
static ax_status present(void* owner) {
  if (owner != &context)
    ++faults;
  presented = draws;
  return AX_OK;
}
static ax_u32 key_wait(ax_u32 timeout) {
  if (timeout != 100 || key_at >= key_count || !draws || presented != draws) {
    ++faults;
    return AX_KEY_F6;
  }
  if (menu_extent && key_at == 2) {
    for (unsigned y = 110; y < 114; ++y)
      for (unsigned x = 0; x < 256; ++x)
        if (raster[y][x])
          ++faults;
    if (raster[109][4] != 4)
      ++faults;
    if (raster[114][4] != 7)
      ++faults;
    menu_extent = 0;
  }
  return keys[key_at++];
}
static ax_status root(void* owner, ax_u32 id, struct ax_object_root* out) {
  if (owner != &context || id >= AX_OBJECT_ROOT_COUNT || out->size != sizeof(*out))
    return AX_E_ARGUMENT;
  *out = (struct ax_object_root){sizeof(*out), id, {'A', 0, 0, 0}};
  if (id == 26)
    out->name[0] = 0x3b8;
  return AX_OK;
}
static ax_status inspect(void* owner, const struct ax_object_path* path,
                         struct ax_object_info* out) {
  if (owner != &context || !path || path->depth || path->indices || out->size != sizeof(*out))
    return AX_E_ARGUMENT;
  *out = (struct ax_object_info){.size = sizeof(*out), .kind = AX_VALUE_INTEGER};
  if (path->root >= AX_OBJECT_ROOT_LIST) {
    out->kind = AX_OBJECT_LIST;
    out->count = empty ? 0 : singleton ? 1 : 3;
    if (lazy) {
      out->state = AX_OBJECT_LAZY;
      return AX_E_UNAVAILABLE;
    }
  } else if (path->root >= AX_OBJECT_ROOT_MATRIX) {
    out->kind = AX_OBJECT_MATRIX;
    out->count = 4;
    out->rows = out->columns = 2;
  } else if (path->root >= AX_OBJECT_ROOT_COMPLEX)
    out->kind = AX_OBJECT_COMPLEX;
  return AX_OK;
}
static ax_status number(void* owner, const struct ax_object_path* path,
                        struct ax_object_number* out) {
  if (owner != &context || !path || out->size != sizeof(*out))
    return AX_E_ARGUMENT;
  if (++reads == fail_at)
    return AX_E_IO;
  *out = (struct ax_object_number){.size = sizeof(*out), .kind = AX_VALUE_INTEGER};
  out->real.sign = 1;
  if (path->depth) {
    if (path->depth != 1 || !path->indices || path->indices[0] >= 3)
      return AX_E_ARGUMENT;
    out->real.digits[0] = (ax_u8)(2u << path->indices[0]);
  } else if (path->root >= AX_OBJECT_ROOT_COMPLEX) {
    out->kind = AX_OBJECT_COMPLEX;
    out->real.digits[0] = 1;
    out->imaginary.sign = -1;
    out->imaginary.digits[0] = 2;
  } else {
    static const ax_u8 digits[] = {3, 1, 4, 1, 5, 9};
    out->real.exponent = 5;
    for (unsigned i = 0; i < sizeof(digits); ++i)
      out->real.digits[i] = digits[i];
  }
  return AX_OK;
}
static ax_status matrix(void* owner, const struct ax_object_path* path, ax_u32 row, ax_u32 column,
                        struct ax_object_number* out) {
  if (owner != &context || !path || path->depth || path->indices || row >= 2 || column >= 2 ||
      out->size != sizeof(*out))
    return AX_E_ARGUMENT;
  if (++reads == fail_at)
    return AX_E_IO;
  *out = (struct ax_object_number){.size = sizeof(*out), .kind = AX_VALUE_REAL};
  out->real.sign = 1;
  out->real.digits[0] = (ax_u8)(row * 2 + column + 1);
  return AX_OK;
}
static ax_status open_backing(void* owner, ax_u32 ordinal, struct ax_object_backing* output) {
  if (owner != &context || !saved || !lazy || file_live || ordinal != AX_OBJECT_ROOT_LIST ||
      output->size != sizeof(*output)) {
    ++faults;
    return AX_E_ARGUMENT;
  }
  /* Fixed fixture extent; read requests are range checked before this copy. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(saved_list, 0, sizeof(saved_list));
  saved_list[0] = AX_OBJECT_LIST;
  saved_list[1] = 1;
  saved_list[2] = 9;
  saved_list[4] = 3;
  for (unsigned i = 0; i < 3; ++i) {
    unsigned offset = 20 + i * 16;
    saved_list[offset] = AX_VALUE_REAL;
    saved_list[offset + 1] = 1;
    saved_list[offset + 2] = 9;
    saved_list[offset + 3] = 1;
    saved_list[offset + 15] = (unsigned char)(8u >> i);
  }
  *output = (struct ax_object_backing){sizeof(*output), AX_OBJECT_BACKING_REV19148, ordinal,
                                       sizeof(saved_list), 11};
  file_live = 1;
  file_position = 0;
  ++file_opens;
  return AX_OK;
}
static ax_i32 file_size(void* owner, ax_i32 token) {
  if (owner != &context || token != 11 || !file_live) {
    ++faults;
    return AX_E_HANDLE;
  }
  return sizeof(saved_list);
}
static ax_i32 file_seek(void* owner, ax_i32 token, ax_i32 offset, ax_u32 whence) {
  if (file_size(owner, token) < 0 || offset < 0 || (unsigned)offset > sizeof(saved_list) ||
      whence != AX_SEEK_SET)
    return AX_E_ARGUMENT;
  file_position = (unsigned)offset;
  return offset;
}
static ax_i32 file_read(void* owner, ax_i32 token, void* output, ax_u32 bytes) {
  if (file_size(owner, token) < 0 || !output || bytes > sizeof(saved_list) - file_position)
    return AX_E_ARGUMENT;
  /* Fixed fixture extent; read requests are range checked before this copy. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, saved_list + file_position, bytes);
  file_position += bytes;
  return (ax_i32)bytes;
}
static ax_status file_close(void* owner, ax_i32 token) {
  if (file_size(owner, token) < 0 || strcmp(view.expression, "1/3+1/6")) {
    ++faults;
    return AX_E_HANDLE;
  }
  file_live = 0;
  ++file_closes;
  return close_failure ? AX_E_IO : AX_OK;
}
static const struct ax_objects_api_v2 objects = {
    .copy = {sizeof(struct ax_objects_api), root, inspect, number, matrix, NULL},
    .open_backing = open_backing};
static const struct ax_display_api display = {sizeof(display), present};
static ax_status query(void* owner, ax_u32 id, ax_u32 version, struct ax_service* out) {
  if (owner != &context || (version != 1 && version != 2) || out->size != sizeof(*out))
    return AX_E_ARGUMENT;
  if (id == AX_SERVICE_ORIGINAL_OBJECTS && enabled && (version == 1 || saved)) {
    *out = (struct ax_service){sizeof(*out),
                               id,
                               version,
                               AX_SERVICE_UI_THREAD,
                               version == 1 ? sizeof(objects.copy) : sizeof(objects),
                               &objects,
                               owner};
    return AX_OK;
  }
  if (id == AX_SERVICE_DISPLAY && version == 1) {
    *out = (struct ax_service){sizeof(*out),    id,       version, AX_SERVICE_UI_THREAD,
                               sizeof(display), &display, owner};
    return AX_OK;
  }
  return AX_E_UNAVAILABLE;
}
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .major = 1,
                                  .minor = 8,
                                  .size = sizeof(api),
                                  .capabilities = AX_CAP_SYSTEM_SERVICES,
                                  .context = &context,
                                  .managed_surface = surface,
                                  .managed_redraw = restore,
                                  .line = line,
                                  .pixel = pixel,
                                  .key_wait = key_wait,
                                  .query_service = query};
static int run(const ax_u32* sequence, unsigned count) {
  static const char initial_expression[] = "1/3+1/6";
  memcpy(expression_buffer, initial_expression, sizeof(initial_expression));
  view = (struct cas_view){.magic = CAS_PHASE_MAGIC,
                           .version = CAS_PHASE_VERSION,
                           .bytes = sizeof(view),
                           .math_checkpoint = checkpoint_buffer,
                           .initialized = 1,
                           .expression = expression_buffer,
                           .expression_capacity = sizeof(expression_buffer),
                           .cursor = 7,
                           .matrix_rows = 2,
                           .matrix_columns = 2,
                           .heap_budget = CAS_ENGINE_HEAP_BUDGET,
                           .input_selection = 0xffffu,
                           .result_selection =
                               0xffffu}; /* This fixture exercises explicit linear import. */
  keys = sequence;
  key_count = count;
  key_at = reads = 0;
  struct ax_api selected_api = api;
  if (saved) {
    selected_api.capabilities |= AX_CAP_APP_FILES | AX_CAP_FILE_SEEK;
    selected_api.file_read = file_read;
    selected_api.file_close = file_close;
    selected_api.file_size = file_size;
    selected_api.file_seek = file_seek;
  }
  int result = cas_ui_entry(&selected_api, &view);
  return result == CAS_UI_SAVE && key_at == key_count && !faults && !file_live;
}
int cas_objects_ui_test(void) {
  const ax_u32 unavailable[] = {AX_KEY_F4, AX_KEY_UP, AX_KEY_UP, AX_KEY_F1, AX_KEY_F5};
  const ax_u32 scalar[] = {AX_KEY_F4, AX_KEY_UP, AX_KEY_UP, AX_KEY_F1, AX_KEY_F1, AX_KEY_F5};
  const ax_u32 complex[] = {AX_KEY_F4,    AX_KEY_UP, AX_KEY_UP, AX_KEY_F1,
                            AX_KEY_RIGHT, AX_KEY_F1, AX_KEY_F5};
  const ax_u32 list[] = {AX_KEY_F4, AX_KEY_UP, AX_KEY_UP, AX_KEY_F1, AX_KEY_F3,
                         AX_KEY_F3, AX_KEY_F3, AX_KEY_F1, AX_KEY_F5};
  const ax_u32 matrix_keys[] = {AX_KEY_F4,    AX_KEY_UP,    AX_KEY_UP, AX_KEY_F1,
                                AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_F1, AX_KEY_F5};
  const ax_u32 lazy_keys[] = {AX_KEY_F4,    AX_KEY_UP,    AX_KEY_UP, AX_KEY_F1, AX_KEY_RIGHT,
                              AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_F1, AX_KEY_F6, AX_KEY_F5};
  const ax_u32 small_list[] = {AX_KEY_F4,    AX_KEY_UP,    AX_KEY_UP, AX_KEY_F1, AX_KEY_RIGHT,
                               AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_F1, AX_KEY_F5};
  const ax_u32 failed_matrix[] = {AX_KEY_F4,    AX_KEY_UP, AX_KEY_UP, AX_KEY_F1, AX_KEY_RIGHT,
                                  AX_KEY_RIGHT, AX_KEY_F1, AX_KEY_F6, AX_KEY_F5};
  const ax_u32 cancel[] = {AX_KEY_F4, AX_KEY_UP, AX_KEY_UP, AX_KEY_F1, AX_KEY_F6, AX_KEY_F5};
  menu_extent = 1;
  CHECK(run(unavailable, sizeof(unavailable) / sizeof(*unavailable)));
  CHECK(!strcmp(view.expression, "1/3+1/6") && !reads && !menu_extent);
  enabled = 1;
  CHECK(run(scalar, sizeof(scalar) / sizeof(*scalar)));
  CHECK(!strcmp(view.expression, "314159") && reads == 1 && !view.function_mode);
  CHECK(run(complex, sizeof(complex) / sizeof(*complex)));
  CHECK(!strcmp(view.expression, "(1+(-2)*sqrt(-1))") && reads == 1);
  CHECK(run(list, sizeof(list) / sizeof(*list)));
  CHECK(!strcmp(view.expression, "list(2,4,8)") && reads == 3);
  CHECK(run(matrix_keys, sizeof(matrix_keys) / sizeof(*matrix_keys)));
  CHECK(!strcmp(view.expression, "((1,2),(3,4))") && reads == 4);
  lazy = 1;
  CHECK(run(lazy_keys, sizeof(lazy_keys) / sizeof(*lazy_keys)));
  CHECK(!strcmp(view.expression, "1/3+1/6") && !reads);
  saved = 1;
  CHECK(run(list, sizeof(list) / sizeof(*list)));
  CHECK(!strcmp(view.expression, "list(2,4,8)") && !reads && file_opens == 1 && file_closes == 1 &&
        !view.function_mode && !view.natural);
  close_failure = 1;
  CHECK(run(lazy_keys, sizeof(lazy_keys) / sizeof(*lazy_keys)));
  CHECK(!strcmp(view.expression, "1/3+1/6") && !reads && file_opens == 2 && file_closes == 2);
  close_failure = 0;
  CHECK(run(list, sizeof(list) / sizeof(*list)));
  CHECK(!strcmp(view.expression, "list(2,4,8)") && !reads && file_opens == 3 && file_closes == 3);
  saved = 0;
  lazy = 0;
  singleton = 1;
  CHECK(run(small_list, sizeof(small_list) / sizeof(*small_list)));
  CHECK(!strcmp(view.expression, "list(2)") && reads == 1);
  singleton = 0;
  empty = 1;
  CHECK(run(small_list, sizeof(small_list) / sizeof(*small_list)));
  CHECK(!strcmp(view.expression, "list()") && !reads);
  empty = 0;
  fail_at = 3;
  CHECK(run(failed_matrix, sizeof(failed_matrix) / sizeof(*failed_matrix)));
  CHECK(!strcmp(view.expression, "1/3+1/6") && reads == 3);
  fail_at = 0;
  CHECK(run(cancel, sizeof(cancel) / sizeof(*cancel)));
  CHECK(!strcmp(view.expression, "1/3+1/6") && !reads);
  enabled = 0;
  CHECK(run(unavailable, sizeof(unavailable) / sizeof(*unavailable)));
  CHECK(!strcmp(view.expression, "1/3+1/6") && !reads);
  return 0;
}
