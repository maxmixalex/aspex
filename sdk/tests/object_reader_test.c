#include "ax_object_reader.h"
#ifdef __arm__
volatile ax_u32 ax_object_reader_test_failure;
static void failure(ax_u32 line) {
  ax_object_reader_test_failure = line;
  for (;;) {
  }
}
#define assert(condition) ((condition) ? (void)0 : failure(__LINE__))
#else
#include <assert.h>
#endif

static ax_u8 wire[8192];
static ax_u32 length, position, live, calls, fail_at, short_at, bad_seek, close_fail;
static ax_u32 opens, closes, size_calls, wrong_service, wrong_descriptor;
static struct ax_api api;
static void zeros(void* p, ax_u32 n) {
  ax_u8* out = p;
  while (n--)
    *out++ = 0;
}
static int equal(const void* a, const void* b, ax_u32 n) {
  const ax_u8* left = a;
  const ax_u8* right = b;
  while (n--)
    if (*left++ != *right++)
      return 0;
  return 1;
}
static void w32(ax_u32 at, ax_u32 value) {
  assert(at <= sizeof(wire) - 4u);
  for (ax_u32 i = 0; i < 4; ++i)
    wire[at + i] = (ax_u8)(value >> (i * 8u));
}
static ax_u32 record(ax_u32 kind, ax_u32 bytes) {
  assert(length <= sizeof(wire) && bytes <= sizeof(wire) - length);
  ax_u32 at = length;
  zeros(wire + length, bytes);
  length += bytes;
  wire[at] = (ax_u8)kind;
  wire[at + 1] = 1;
  wire[at + 2] = 9;
  return at;
}
static ax_u32 list(ax_u32 count) {
  ax_u32 at = record(AX_OBJECT_LIST, 8u + 4u * count);
  wire[at + 4] = (ax_u8)count;
  wire[at + 5] = (ax_u8)(count >> 8);
  for (ax_u32 i = 0; i < count; ++i)
    w32(at + 8u + 4u * i, 0xdead0000u + i * 17u);
  return at;
}
static void integer(ax_i32 value) {
  ax_u32 at = record(AX_VALUE_INTEGER, 8);
  w32(at + 3, (ax_u32)value);
  wire[at + 7] = value < 0 ? 255 : 0;
}
static void decimal(ax_u32 at, ax_i32 value, int packed) {
  ax_u32 magnitude = value < 0 ? (ax_u32)-value : (ax_u32)value;
  ax_u8 digits[15] = {0};
  ax_u32 count = 0;
  do {
    digits[count++] = (ax_u8)(magnitude % 10u);
    magnitude /= 10u;
  } while (magnitude);
  ax_u32 offset = packed ? at : at + 8u;
  if (packed) {
    wire[at] = (ax_u8)(count - 1);
    wire[at + 7] = value < 0 ? 0x90 : 0;
  } else {
    wire[at + 3] = value < 0 ? 255 : 1;
    w32(at + 4, count - 1);
  }
  for (ax_u32 i = 0; i < count; ++i) {
    ax_u32 nibble = 14u - i;
    wire[offset + nibble / 2u] |= (ax_u8)(digits[count - 1u - i] << ((nibble & 1u) * 4u));
  }
}
static void real(ax_i32 value) {
  decimal(record(AX_VALUE_REAL, 16), value, 0);
}
static void prepare(void) {
  assert(!live && opens == closes);
  length = position = calls = size_calls = 0;
  fail_at = short_at = bad_seek = close_fail = wrong_service = wrong_descriptor = 0;
  zeros(wire, sizeof(wire));
}
static ax_status open_backing(void* context, ax_u32 root, struct ax_object_backing* output) {
  assert(context == &api && root == 56 && output->size == sizeof(*output) && !live);
  live = 1;
  ++opens;
  position = 0;
  *output =
      (struct ax_object_backing){sizeof(*output), AX_OBJECT_BACKING_REV19148, root, length, 11};
  if (wrong_descriptor)
    output->format += 1;
  return AX_OK;
}
static const struct ax_objects_api_v2 objects = {.copy = {.size = sizeof(struct ax_objects_api)},
                                                 .open_backing = open_backing};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* output) {
  assert(context == &api && id == AX_SERVICE_ORIGINAL_OBJECTS && version == 2);
  *output = (struct ax_service){sizeof(*output), id,       version, AX_SERVICE_UI_THREAD,
                                sizeof(objects), &objects, context};
  if (wrong_service == 1)
    output->table_bytes = sizeof(struct ax_objects_api);
  else if (wrong_service == 2)
    output->context = 0;
  else if (wrong_service == 3)
    output->flags |= 0x80000000u;
  else if (wrong_service == 4)
    output->version = 1;
  else if (wrong_service == 5)
    output->id = AX_SERVICE_THREADS;
  else if (wrong_service == 6)
    output->size = 0;
  else if (wrong_service == 7)
    output->table = 0;
  return AX_OK;
}
static ax_i32 file_size(void* context, ax_i32 file) {
  assert(context == &api && file == 11 && live);
  ++size_calls;
  return ++calls == fail_at ? AX_E_DIRTY : (ax_i32)length;
}
static ax_i32 file_seek(void* context, ax_i32 file, ax_i32 offset, ax_u32 origin) {
  assert(context == &api && file == 11 && live && origin == AX_SEEK_SET && offset >= 0 &&
         (ax_u32)offset <= length);
  if (++calls == fail_at)
    return AX_E_IO;
  position = (ax_u32)offset;
  return bad_seek ? offset + 1 : offset;
}
static ax_i32 file_read(void* context, ax_i32 file, void* output, ax_u32 bytes) {
  assert(context == &api && file == 11 && live && bytes <= length - position);
  if (++calls == fail_at)
    return AX_E_IO;
  if (calls == short_at && bytes)
    --bytes;
  for (ax_u32 i = 0; i < bytes; ++i)
    ((ax_u8*)output)[i] = wire[position + i];
  position += bytes;
  return (ax_i32)bytes;
}
static ax_status file_close(void* context, ax_i32 file) {
  assert(context == &api && file == 11 && live);
  live = 0;
  ++closes;
  return ++calls == fail_at || close_fail ? AX_E_IO : AX_OK;
}
static void expect_number(struct ax_object_reader* reader, struct ax_object_path* path, ax_i32 re,
                          ax_i32 im) {
  struct ax_object_number n = {.size = sizeof(n)};
  ax_i32 value;
  assert(ax_object_reader_number(reader, path, &n) == AX_OK);
  assert(ax_decimal_i32(&n.real, &value) == AX_OK && value == re);
  assert(ax_decimal_i32(&n.imaginary, &value) == AX_OK && value == im);
}
static void composite(void) {
  prepare();
  list(6);
  list(2); /* index5: {42,{}} */
  list(0);
  integer(42);
  ax_u32 at = record(AX_OBJECT_MATRIX, 16u + 4u * 16u); /* index4: complex2x2 */
  wire[at + 1] |= 16u;
  w32(at + 8, 2);
  w32(at + 12, 2);
  for (ax_u32 i = 0; i < 4; ++i) {
    decimal(at + 16u + 16u * i, (ax_i32)(7u + i), 1);
    decimal(at + 24u + 16u * i, -(ax_i32)(1u + i), 1);
  }
  at = record(AX_VALUE_STRING, 22); /* index3: seven UTF16 units */
  wire[at + 4] = 7;
  const ax_u16 text[] = {'H', 'e', 'l', 'l', 'o', ' ', 0x3b8};
  for (ax_u32 i = 0; i < 7; ++i) {
    wire[at + 6u + 2u * i] = (ax_u8)text[i];
    wire[at + 7u + 2u * i] = (ax_u8)(text[i] >> 8);
  }
  at = record(AX_OBJECT_COMPLEX, 32);
  decimal(at, 4, 0);
  decimal(at + 16, -6, 0);
  integer(-23);
  real(91);
}
int ax_object_reader_test(void) {
  api =
      (struct ax_api){.magic = AX_API_MAGIC,
                      .major = AX_ABI_MAJOR,
                      .minor = AX_ABI_MINOR,
                      .size = sizeof(api),
                      .context = &api,
                      .capabilities = AX_CAP_APP_FILES | AX_CAP_FILE_SEEK | AX_CAP_SYSTEM_SERVICES,
                      .query_service = query,
                      .file_size = file_size,
                      .file_seek = file_seek,
                      .file_read = file_read,
                      .file_close = file_close};
  const struct ax_object_reader_limits limits = {sizeof(wire), 512, 16};
  struct ax_object_reader reader = {0};
  struct ax_object_info info = {.size = sizeof(info)};
  ax_u32 indices[2] = {0};
  struct ax_object_path path = {56, 0, indices};
  composite();
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_OK);
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_E_BUSY);
  assert(ax_object_reader_inspect(&reader, &path, &info) == AX_OK && info.count == 6);
  path.depth = 1;
  expect_number(&reader, &path, 91, 0);
  indices[0] = 1;
  expect_number(&reader, &path, -23, 0);
  indices[0] = 2;
  expect_number(&reader, &path, 4, -6);
  indices[0] = 3;
  ax_u16 string[8] = {0};
  ax_u32 copied = 909;
  assert(ax_object_reader_string(&reader, &path, 4, string, 8, &copied) == AX_OK && copied == 3);
  assert(string[0] == 'o' && string[1] == ' ' && string[2] == 0x3b8);
  indices[0] = 4;
  assert(ax_object_reader_inspect(&reader, &path, &info) == AX_OK && info.rows == 2 &&
         info.columns == 2);
  for (ax_u32 i = 0; i < 4; ++i) {
    struct ax_object_number number = {.size = sizeof(number)};
    ax_i32 value;
    assert(ax_object_reader_matrix_number(&reader, &path, i / 2, i % 2, &number) == AX_OK);
    assert(ax_decimal_i32(&number.real, &value) == AX_OK && value == (ax_i32)(7u + i));
    assert(ax_decimal_i32(&number.imaginary, &value) == AX_OK && value == -(ax_i32)(1u + i));
  }
  indices[0] = 5;
  path.depth = 2;
  expect_number(&reader, &path, 42, 0);
  indices[1] = 1;
  assert(ax_object_reader_inspect(&reader, &path, &info) == AX_OK && !info.count);
  indices[1] = 2;
  assert(ax_object_reader_inspect(&reader, &path, &info) == AX_E_RANGE && !reader.error);
  assert(ax_object_reader_close(&reader) == AX_OK);
  assert(ax_object_reader_close(&reader) == AX_E_HANDLE);
  /* Cache boundaries, stale pointer words, and last-to-first child order. */
  prepare();
  list(80);
  for (ax_u32 i = 80; i--;)
    real((ax_i32)(i * 7u));
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_OK);
  path.depth = 1;
  for (indices[0] = 0; indices[0] < 80; ++indices[0])
    expect_number(&reader, &path, (ax_i32)(indices[0] * 7u), 0);
  /* A cached value cannot commit after the second identity check fails. */
  indices[0] = 79;
  expect_number(&reader, &path, 553, 0);
  struct ax_object_number unchanged = {.size = sizeof(unchanged), .kind = 909};
  struct ax_object_number number = unchanged;
  fail_at = calls + 2u;
  assert(ax_object_reader_number(&reader, &path, &number) == AX_E_DIRTY);
  assert(equal(&number, &unchanged, sizeof(number)));
  fail_at = 0;
  assert(ax_object_reader_number(&reader, &path, &number) == AX_E_DIRTY);
  assert(ax_object_reader_close(&reader) == AX_OK);
  /* All structural truncations, limits, unsupported records and trailing data. */
  composite();
  ax_u32 complete = length;
  for (ax_u32 n = 0; n < complete; ++n) {
    length = n;
    assert(ax_object_reader_open(&reader, &api, 56, &limits) != AX_OK && !live);
  }
  length = complete + 1u;
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_E_FIRMWARE && !live);
  length = complete;
  struct ax_object_reader_limits tight = limits;
  tight.max_nodes = 3;
  assert(ax_object_reader_open(&reader, &api, 56, &tight) == AX_E_RANGE && !live);
  tight = limits;
  tight.max_depth = 1;
  assert(ax_object_reader_open(&reader, &api, 56, &tight) == AX_E_RANGE && !live);
  tight = limits;
  tight.max_bytes = length - 1;
  assert(ax_object_reader_open(&reader, &api, 56, &tight) == AX_E_RANGE && !live);
  wire[0] = AX_VALUE_ERROR;
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_E_TYPE && !live);
  composite();
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_OK);
  ax_u32 successful = calls;
  assert(ax_object_reader_close(&reader) == AX_OK);
  for (ax_u32 i = 1; i <= successful; ++i) {
    composite();
    fail_at = i;
    assert(ax_object_reader_open(&reader, &api, 56, &limits) != AX_OK && !live);
  }
  composite();
  short_at = 3;
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_E_IO && !live);
  composite();
  bad_seek = 1;
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_E_IO && !live);
  for (ax_u32 fault = 1; fault <= 7; ++fault) {
    composite();
    wrong_service = fault;
    assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_E_ABI && !live);
  }
  composite();
  wrong_descriptor = 1;
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_E_ABI && !live);
  /* Correct numeric kind with bad BCD/sign is corrupt data, not a request for
   * the wrong type. It invalidates every later selection until close. */
  for (ax_u32 fault = 0; fault < 4; ++fault) {
    prepare();
    list(2);
    real(7); /* logical index1 remains valid */
    ax_u32 at;
    if (fault < 2) {
      at = length;
      real(3);
      wire[at + (fault ? 3u : 15u)] = fault ? 4 : 0x0a;
    } else {
      at = record(AX_OBJECT_MATRIX, 32);
      wire[at + 1] |= 16u;
      w32(at + 8, 1);
      w32(at + 12, 1);
      decimal(at + 16, 3, 1);
      decimal(at + 24, 4, 1);
      wire[at + (fault == 2 ? 23u : 31u)] = 0x23;
    }
    assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_OK);
    indices[0] = 0;
    path.depth = 1;
    number = unchanged;
    ax_status status = fault < 2 ? ax_object_reader_number(&reader, &path, &number)
                                 : ax_object_reader_matrix_number(&reader, &path, 0, 0, &number);
    assert(status == AX_E_TYPE && equal(&number, &unchanged, sizeof(number)));
    indices[0] = 1;
    assert(ax_object_reader_number(&reader, &path, &number) == AX_E_TYPE &&
           reader.error == AX_E_TYPE);
    assert(equal(&number, &unchanged, sizeof(number)));
    assert(ax_object_reader_close(&reader) == AX_OK);
  }
  composite();
  assert(ax_object_reader_open(&reader, &api, 56, &limits) == AX_OK);
  close_fail = 1;
  assert(ax_object_reader_close(&reader) == AX_E_IO && !live && !reader.api);
  assert(opens == closes && size_calls);
  return 0;
}
#ifndef __arm__
int main(void) {
  return ax_object_reader_test();
}
#endif
