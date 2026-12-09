#include "objects.h"
#include "aspex_display.h"
#include <assert.h>
#include <string.h>

static ax_u8 memory[4096], original[4096];
static ax_u32 roots[AX_OBJECT_ROOT_COUNT], reads, fail_read;
static struct ax_service_scope scope;
static int foreground = 1;
static ax_u8 backing_bytes[68];
static ax_u32 backing_position, backing_live, backing_enabled, backing_fail, backing_closes;
ax_status axf_app_entry(const struct ax_api*, const struct ax_call*, struct ax_result*);
struct ax_service_scope* ax_resource_scope(void* context) {
  return context == &scope && foreground ? &scope : 0;
}
/* This fixture isolates the unchanged v1 copying provider. The v2 file owner
 * is exercised together with production resources.c in objects_backing_test. */
ax_i32 ax_resource_object_open(struct ax_service_scope* owner,
                               const struct ax_object_identity* identity, ax_u32* bytes) {
  assert(owner == &scope && identity->root == 56 && !backing_live);
  if (!backing_enabled)
    return AX_E_UNAVAILABLE;
  backing_live = 1;
  backing_position = 0;
  *bytes = sizeof(backing_bytes);
  return 77;
}
static ax_i32 backing_read(void* context, ax_i32 file, void* output, ax_u32 count) {
  assert(context == &scope && file == 77 && backing_live);
  if (backing_fail == 1)
    return AX_E_IO;
  if (count > sizeof(backing_bytes) - backing_position)
    count = sizeof(backing_bytes) - backing_position;
  for (ax_u32 i = 0; i < count; ++i)
    ((ax_u8*)output)[i] = backing_bytes[backing_position + i];
  backing_position += count;
  return (ax_i32)count;
}
static ax_i32 backing_size(void* context, ax_i32 file) {
  assert(context == &scope && file == 77 && backing_live);
  return sizeof(backing_bytes);
}
static ax_i32 backing_seek(void* context, ax_i32 file, ax_i32 offset, ax_u32 origin) {
  assert(context == &scope && file == 77 && backing_live && offset >= 0 &&
         (ax_u32)offset <= sizeof(backing_bytes) && origin == AX_SEEK_SET);
  backing_position = (ax_u32)offset;
  return offset;
}
static ax_status backing_close(void* context, ax_i32 file) {
  assert(context == &scope && file == 77 && backing_live);
  backing_live = 0;
  ++backing_closes;
  return backing_fail == 2 ? AX_E_IO : AX_OK;
}
static ax_status root_address(ax_u32 ordinal, ax_u32* address) {
  assert(ordinal < AX_OBJECT_ROOT_COUNT);
  *address = roots[ordinal];
  return AX_OK;
}
static ax_status read_memory(ax_u32 address, void* output, ax_u32 bytes) {
  ++reads;
  if (reads == fail_read)
    return AX_E_IO;
  if (address < 0x1000u || address - 0x1000u > sizeof(memory) ||
      bytes > sizeof(memory) - (address - 0x1000u))
    return AX_E_FIRMWARE;
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, memory + address - 0x1000u, bytes);
  return AX_OK;
}
const struct ax_object_backend ax_stock_objects = {root_address, read_memory};
static void w32(ax_u32 offset, ax_u32 value) {
  for (ax_u32 i = 0; i < 4; ++i)
    memory[offset + i] = (ax_u8)(value >> (8u * i));
}
static void set(ax_u32 offset, const ax_u8* value, ax_u32 bytes) {
  assert(offset + bytes <= sizeof(memory));
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(memory + offset, value, bytes);
}
static void packed(ax_u32 offset, ax_u32 lo, ax_u32 hi) {
  w32(offset, lo);
  w32(offset + 4, hi);
}
static void expect_i32(const struct ax_object_number* number, ax_i32 expected) {
  ax_i32 value = 909;
  assert(ax_decimal_i32(&number->real, &value) == AX_OK && value == expected);
}

static ax_u32 pixels, lines, presents, key_index, keys[2];
static int wrong_service_flags;
static void* app_surface(void* context) {
  assert(context == &scope);
  return &scope;
}
static void app_pixel(void* target, ax_i32 x, ax_i32 y, ax_u32 shade) {
  assert(target == &scope && x >= 0 && x < 256 && y >= 0 && y < 127 && shade <= 7 && !presents);
  ++pixels;
}
static void app_line(void* target, ax_i32 x, ax_i32 y, ax_i32 right, ax_i32 bottom, ax_u32 shade) {
  assert(target == &scope && x >= 0 && right < 256 && y >= 0 && bottom < 127 && shade <= 7 &&
         !presents);
  ++lines;
}
static ax_status app_present(void* context) {
  assert(context == &scope && pixels && lines && !presents);
  ++presents;
  return AX_OK;
}
static const struct ax_display_api app_display = {sizeof(app_display), app_present};
static ax_status app_query(void* context, ax_u32 id, ax_u32 version, struct ax_service* output) {
  assert(context == &scope && output->size == sizeof(*output));
  if (id == AX_SERVICE_ORIGINAL_OBJECTS) {
    assert(version == 1 || version == 2);
    ax_status status = version == 2 ? ax_objects_backing_query(context, output)
                                    : ax_objects_query(context, output);
    if (wrong_service_flags)
      output->flags |= 0x80000000u;
    return status;
  }
  assert(version == 1);
  if (id == AX_SERVICE_TEXT)
    return AX_E_UNAVAILABLE;
  assert(id == AX_SERVICE_DISPLAY);
  *output = (struct ax_service){sizeof(*output),     id,           version, AX_SERVICE_UI_THREAD,
                                sizeof(app_display), &app_display, context};
  return AX_OK;
}
static ax_u32 app_key(ax_u32 ticks) {
  assert(ticks == 100 && presents == 1 && key_index < 2);
  return keys[key_index++];
}
static void app_prepare(const ax_u8* real, const ax_u8* two) {
  for (ax_u32 i = 0; i < sizeof(memory); ++i)
    memory[i] = 0;
  for (ax_u32 i = 0; i < AX_OBJECT_ROOT_COUNT; ++i)
    roots[i] = 0;
  roots[25] = 0x1000;
  set(0, real, 16);
  roots[27] = 0x1500;
  memory[0x500] = 3;
  memory[0x503] = memory[0x513] = 1;
  memory[0x50f] = 2;
  memory[0x51f] = 3;
  roots[38] = 0x1400;
  memory[0x400] = 4;
  w32(0x408, 2);
  w32(0x40c, 2);
  for (ax_u32 i = 0; i < 4; ++i)
    packed(0x410 + 8u * i, 0, (i + 1u) << 24);
  roots[56] = 0x1100;
  memory[0x100] = 6;
  memory[0x104] = 3;
  for (ax_u32 i = 0; i < 3; ++i) {
    w32(0x108 + 4u * i, 0x1200 + 16u * i);
    set(0x200 + 16u * i, two, 8);
    memory[0x203 + 16u * i] = (ax_u8)(2u << i);
  }
  pixels = lines = presents = key_index = reads = fail_read = 0;
  wrong_service_flags = 0;
  assert(!backing_live);
  backing_enabled = backing_fail = backing_closes = 0;
  for (ax_u32 i = 0; i < sizeof(backing_bytes); ++i)
    backing_bytes[i] = 0;
  backing_bytes[0] = 6;
  backing_bytes[1] = 1;
  backing_bytes[4] = 3;
  for (ax_u32 i = 0; i < 3; ++i) {
    backing_bytes[8u + 4u * i] = 0xad;
    backing_bytes[11u + 4u * i] = 0xde;
    backing_bytes[23u + 16u * i] = 1;
    backing_bytes[35u + 16u * i] = (ax_u8)(8u >> i);
  }
}
static void check_example(const ax_u8* real, const ax_u8* two) {
  struct ax_api app = {.magic = AX_API_MAGIC,
                       .major = AX_ABI_MAJOR,
                       .minor = AX_ABI_MINOR,
                       .size = sizeof(app),
                       .context = &scope,
                       .managed_surface = app_surface,
                       .pixel = app_pixel,
                       .line = app_line,
                       .key_wait = app_key,
                       .file_read = backing_read,
                       .file_size = backing_size,
                       .file_seek = backing_seek,
                       .file_close = backing_close,
                       .query_service = app_query};
  const struct ax_call call = {0};
  struct ax_result output = {0};
  ax_u32 successful_reads = 0;
  for (ax_u32 scenario = 0; scenario < 4; ++scenario) {
    app_prepare(real, two);
    app.capabilities = AX_CAP_SYSTEM_SERVICES | (scenario == 2 ? 0 : AX_CAP_HOME_INPUT);
    keys[0] = scenario == 1 ? AX_KEY_F6 : scenario == 3 ? AX_KEY_ON_C : AX_KEY_F1;
    keys[1] = AX_KEY_F6;
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(original, memory, sizeof(memory));
    assert(axf_app_entry(&app, &call, &output) == AX_OK);
    assert(!memcmp(original, memory, sizeof(memory)));
    if (!scenario)
      assert(output.kind == AX_RESULT_HOME_INPUT && !strcmp(output.value.input, "314159") &&
             key_index == 1);
    else
      assert(output.kind == AX_RESULT_U32 && output.value.number == 0 &&
             key_index == (scenario == 2 ? 2u : 1u));
    successful_reads = reads;
  }
  /* No drawing, Home result or original mutation on any failed read. */
  for (ax_u32 failure = 1; failure <= successful_reads; ++failure) {
    app_prepare(real, two);
    fail_read = failure;
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(original, memory, sizeof(memory));
    assert(axf_app_entry(&app, &call, &output) == AX_E_IO);
    assert(!pixels && !lines && !presents && !key_index && output.kind == AX_RESULT_U32 &&
           !memcmp(original, memory, sizeof(memory)));
  }
  for (ax_u32 scenario = 0; scenario < 6; ++scenario) {
    app_prepare(real, two);
    if (scenario == 0)
      memory[0x101] = 2; /* Cold list placeholder is not an empty list. */
    else if (scenario == 1)
      memory[15] = 4;
    else if (scenario == 2)
      memory[0x51f] = 4;
    else if (scenario == 3)
      packed(0x428, 0, 0x05000000);
    else if (scenario == 4)
      memory[0x223] = 9;
    else
      wrong_service_flags = 1;
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(original, memory, sizeof(memory));
    if (!scenario)
      keys[0] = AX_KEY_F6;
    ax_status expected = scenario == 0 ? AX_OK : scenario == 5 ? AX_E_ABI : AX_E_DIRTY;
    assert(axf_app_entry(&app, &call, &output) == expected);
    if (scenario)
      assert(!pixels && !lines && !presents && !key_index);
    else
      assert(pixels && lines && presents == 1 && key_index == 1);
    assert(output.kind == AX_RESULT_U32 && !memcmp(original, memory, sizeof(memory)));
  }
  for (ax_u32 fault = 0; fault < 4; ++fault) {
    app_prepare(real, two);
    memory[0x101] = 3;
    backing_enabled = 1;
    backing_fail = fault;
    if (fault == 3)
      backing_bytes[35] = 9;
    app.capabilities |= AX_CAP_APP_FILES | AX_CAP_FILE_SEEK | AX_CAP_HOME_INPUT;
    keys[0] = fault ? AX_KEY_F6 : AX_KEY_F1;
    /* Both fixture arrays have the same complete static extent. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(original, memory, sizeof(memory));
    assert(axf_app_entry(&app, &call, &output) == AX_OK);
    assert(!backing_live && backing_closes == 1 && !memcmp(original, memory, sizeof(memory)));
    assert(presents == 1 && key_index == 1);
    if (!fault)
      assert(output.kind == AX_RESULT_HOME_INPUT && !strcmp(output.value.input, "314159"));
    else
      assert(output.kind == AX_RESULT_U32 && output.value.number == 0);
  }
}
int main(void) {
  struct ax_service service = {.size = sizeof(service)};
  assert(ax_objects_query(&scope, &service) == AX_OK);
  assert(service.id == AX_SERVICE_ORIGINAL_OBJECTS && service.context == &scope);
  const struct ax_objects_api* api = service.table;
  struct ax_object_root named = {.size = sizeof(named)};
  for (ax_u32 i = 0; i < AX_OBJECT_ROOT_COUNT; ++i) {
    assert(api->root(&scope, i, &named) == AX_OK && named.id == i && named.name[0]);
    if (i == 26)
      assert(named.name[0] == 0x3b8 && !named.name[1]);
    if (i == AX_OBJECT_ROOT_LIST + 9)
      assert(named.name[0] == 'L' && named.name[1] == '9');
  }
  assert(api->root(&scope, 58, &named) == AX_E_NOT_FOUND);
  struct ax_object_path path = {25, 0, 0};
  struct ax_object_info info = {.size = sizeof(info)};
  struct ax_object_number number = {.size = sizeof(number)}, saved;
  roots[25] = 0x1000;
  /* Exact original 314159 extended decimal; ownership bytes are immaterial. */
  const ax_u8 real[] = {0, 1, 1, 1, 5, 0, 0, 0, 0, 0, 0, 0, 0x90, 0x15, 0x14, 3};
  set(0, real, sizeof(real));
  assert(api->inspect(&scope, &path, &info) == AX_OK && info.kind == AX_VALUE_REAL);
  assert(api->number(&scope, &path, &number) == AX_OK);
  expect_i32(&number, 314159);
  assert(number.real.exponent == 5 && number.real.digits[5] == 9 && !number.real.reserved);
  memory[3] = 255;
  assert(api->number(&scope, &path, &number) == AX_OK);
  expect_i32(&number, -314159);
  memory[3] = 1;
  memory[8] = 0xa;
  saved = number;
  assert(api->number(&scope, &path, &number) == AX_E_TYPE &&
         !memcmp(&number, &saved, sizeof(number)));
  set(0, real, sizeof(real));
  memory[3] = 3;
  assert(api->number(&scope, &path, &number) == AX_E_TYPE);
  /* The numeric flags bit1 is not the list-root lazy marker. */
  set(0, real, sizeof(real));
  memory[1] = 3;
  assert(api->number(&scope, &path, &number) == AX_OK);
  expect_i32(&number, 314159);
  const ax_u8 integer_max[] = {1, 1, 0, 255, 255, 255, 255, 127};
  set(0, integer_max, sizeof(integer_max));
  assert(api->number(&scope, &path, &number) == AX_OK && number.kind == AX_VALUE_INTEGER);
  const ax_u8 max_digits[15] = {5, 4, 9, 7, 5, 5, 8, 1, 3, 8, 8, 7, 0, 0, 0};
  assert(number.real.sign == 1 && number.real.exponent == 11 &&
         !memcmp(number.real.digits, max_digits, 15));
  ax_i32 converted = 909;
  assert(ax_decimal_i32(&number.real, &converted) == AX_E_RANGE && converted == 909);
  const ax_u8 integer_min[] = {1, 1, 0, 0, 0, 0, 0, 128};
  set(0, integer_min, 8);
  assert(api->number(&scope, &path, &number) == AX_OK && number.real.sign == -1 &&
         number.real.digits[11] == 8);
  const ax_u8 int32_min[] = {1, 1, 0, 0, 0, 0, 128, 255};
  set(0, int32_min, 8);
  assert(api->number(&scope, &path, &number) == AX_OK);
  expect_i32(&number, (-2147483647 - 1));
  roots[56] = 0x1100;
  memory[0x100] = 6;
  memory[0x104] = 3;
  w32(0x108, 0x1200);
  w32(0x10c, 0x1210);
  w32(0x110, 0x1220);
  const ax_u8 two[] = {1, 1, 0, 2, 0, 0, 0, 0};
  set(0x200, two, 8);
  set(0x210, two, 8);
  set(0x220, two, 8);
  memory[0x213] = 4;
  memory[0x223] = 8;
  path.root = 56;
  assert(api->inspect(&scope, &path, &info) == AX_OK && info.kind == 6 && info.count == 3);
  ax_u32 index = 0;
  path.depth = 1;
  path.indices = &index;
  for (index = 0; index < 3; ++index) {
    assert(api->number(&scope, &path, &number) == AX_OK);
    expect_i32(&number, (ax_i32)(2u << index));
  }
  saved = number;
  assert(api->number(&scope, &path, &number) == AX_E_RANGE &&
         !memcmp(&number, &saved, sizeof(number)));
  path.depth = 0;
  memory[0x101] = 3;
  reads = 0;
  assert(api->inspect(&scope, &path, &info) == AX_E_UNAVAILABLE && info.state == AX_OBJECT_LAZY &&
         info.kind == 6 && reads == 1);
  assert(api->number(&scope, &path, &number) == AX_E_UNAVAILABLE &&
         !memcmp(&number, &saved, sizeof(number)));
  memory[0x101] = 1;
  /* A nested list selects a UTF-16 string without exporting its child pointer. */
  memory[0x200] = 6;
  memory[0x204] = 1;
  w32(0x208, 0x1300);
  const ax_u8 string[] = {2, 1, 0, 0, 4, 0, 'A', 0, 0xbb, 3, 0x3d, 0xd8, 0, 0xde, 0, 0};
  set(0x300, string, sizeof(string));
  ax_u32 indices[2] = {0, 0};
  path.depth = 2;
  path.indices = indices;
  assert(api->inspect(&scope, &path, &info) == AX_OK && info.kind == 2 && info.count == 4);
  ax_u16 text[5] = {0x5555, 0x5555, 0x5555, 0x5555, 0x5555};
  ax_u32 copied = 99;
  assert(api->string(&scope, &path, 1, text, 3, &copied) == AX_OK && copied == 3);
  assert(text[0] == 0x3bb && text[1] == 0xd83d && text[2] == 0xde00 && text[3] == 0x5555);
  assert(api->string(&scope, &path, 4, 0, 0, &copied) == AX_OK && copied == 0);
  assert(api->string(&scope, &path, 5, text, 3, &copied) == AX_E_RANGE);
  memory[0x30e] = 1;
  assert(api->string(&scope, &path, 0, text, 5, &copied) == AX_E_FIRMWARE);
  memory[0x30e] = 0;
  path.root = 37;
  path.depth = 0;
  roots[37] = 0x1400;
  memory[0x400] = 4;
  w32(0x408, 2);
  w32(0x40c, 2);
  packed(0x410, 0, 0x01000000);
  packed(0x418, 0, 0x02000000);
  packed(0x420, 0, 0x93000000);
  packed(0x428, 0, 0x04000000);
  assert(api->inspect(&scope, &path, &info) == AX_OK && info.rows == 2 && info.columns == 2 &&
         info.count == 4);
  assert(api->matrix_number(&scope, &path, 1, 0, &number) == AX_OK);
  expect_i32(&number, -3);
  assert(api->matrix_number(&scope, &path, 2, 0, &number) == AX_E_RANGE);
  memory[0x401] = 0x11;
  w32(0x408, 1);
  w32(0x40c, 1);
  packed(0x410, 0, 0x02500000);
  packed(0x418, 0, 0x93500000);
  assert(api->matrix_number(&scope, &path, 0, 0, &number) == AX_OK && number.kind == 3);
  assert(number.real.digits[0] == 2 && number.real.digits[1] == 5 && number.imaginary.sign == -1 &&
         number.imaginary.digits[1] == 5);
  converted = 909;
  assert(ax_decimal_i32(&number.real, &converted) == AX_E_RANGE && converted == 909);
  w32(0x408, 0xffffffffu);
  w32(0x40c, 2);
  assert(api->inspect(&scope, &path, &info) == AX_E_FIRMWARE);
  assert(api->matrix_number(&scope, &path, 0, 0, &number) == AX_E_FIRMWARE);
  w32(0x408, 1);
  w32(0x40c, 0x20000000);
  assert(api->matrix_number(&scope, &path, 0, 0, &number) == AX_E_FIRMWARE);
  roots[37] = 0;
  assert(api->inspect(&scope, &path, &info) == AX_E_NOT_FOUND && info.state == AX_OBJECT_MISSING);
  path.root = 58;
  assert(api->inspect(&scope, &path, &info) == AX_E_ARGUMENT);
  path.root = 25;
  fail_read = reads + 1;
  saved = number;
  assert(api->number(&scope, &path, &number) == AX_E_IO &&
         !memcmp(&number, &saved, sizeof(number)));
  fail_read = 0;
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(original, memory, sizeof(memory));
  assert(api->number(&scope, &path, &number) == AX_OK);
  assert(!memcmp(original, memory, sizeof(memory)));
  foreground = 0;
  assert(api->number(&scope, &path, &number) == AX_E_HANDLE);
  assert(ax_objects_query(&scope, &service) == AX_E_HANDLE);
  foreground = 1;
  scope.child_scopes = 1;
  assert(api->number(&scope, &path, &number) == AX_E_BUSY);
  scope.child_scopes = 0;
  assert(ax_objects_query(0, &service) == AX_E_HANDLE);
  check_example(real, two);
  return 0;
}
