/* SPDX-License-Identifier: GPL-2.0-or-later. Synthetic saved-list transactions. */
#include "objects.h"
#include <stdint.h>
#include <string.h>

extern unsigned cas_objects_checks;
#define CHECK(value)                                                                               \
  do {                                                                                             \
    ++cas_objects_checks;                                                                          \
    if (!(value))                                                                                  \
      return 1000 + __LINE__;                                                                      \
  } while (0)

static unsigned char wire[8192];
static unsigned length, position, live, opens, closes, file_reads, sizes, faults;
static unsigned unavailable, open_failure, read_failure, short_read, close_failure, dirty_at;
static unsigned ready, live_reads, backing_queries;
static int context;
static char* watched_output;
static unsigned char original_output[CAS_OBJECT_LITERAL_BYTES];

static void u32(unsigned offset, uint32_t value) {
  for (unsigned i = 0; i < 4; ++i)
    wire[offset + i] = (unsigned char)(value >> (8u * i));
}
static void list(unsigned count) {
  unsigned at = length;
  wire[at] = AX_OBJECT_LIST;
  wire[at + 1] = 1;
  wire[at + 2] = 9;
  wire[at + 4] = (unsigned char)count;
  wire[at + 5] = (unsigned char)(count >> 8);
  for (unsigned i = 0; i < count; ++i)
    u32(at + 8 + 4u * i, 0xdead0000u + i * 17u);
  length += 8u + 4u * count;
}
static void real(unsigned digit) {
  wire[length] = AX_VALUE_REAL;
  wire[length + 1] = 1;
  wire[length + 2] = 9;
  wire[length + 3] = 1;
  wire[length + 15] = (unsigned char)digit;
  length += 16;
}
static void prepare(void) {
  if (live || opens != closes)
    ++faults;
  /* Synthetic arrays have the explicit extents checked above or sizeof bounds. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(wire, 0, sizeof(wire));
  length = position = opens = closes = file_reads = sizes = backing_queries = 0;
  unavailable = open_failure = read_failure = short_read = close_failure = dirty_at = ready = 0;
  list(3);
  /* Serialized children run last-to-first; stale pointer words above must
   * never be followed. The required literal remains in original index order. */
  real(8);
  real(4);
  real(2);
}
static ax_status root(void* owner, ax_u32 ordinal, struct ax_object_root* out) {
  if (owner != &context || !out || out->size != sizeof(*out)) {
    ++faults;
    return AX_E_ARGUMENT;
  }
  *out = (struct ax_object_root){sizeof(*out), ordinal, {'L', '9', 0, 0}};
  return AX_OK;
}
static ax_status inspect(void* owner, const struct ax_object_path* path,
                         struct ax_object_info* out) {
  if (owner != &context || !path || path->depth || path->indices || !out ||
      out->size != sizeof(*out)) {
    ++faults;
    return AX_E_ARGUMENT;
  }
  *out = (struct ax_object_info){.size = sizeof(*out),
                                 .kind = AX_OBJECT_LIST,
                                 .state = ready ? AX_OBJECT_READY : AX_OBJECT_LAZY,
                                 .count = 3};
  return ready ? AX_OK : AX_E_UNAVAILABLE;
}
static ax_status number(void* owner, const struct ax_object_path* path,
                        struct ax_object_number* out) {
  if (owner != &context || !ready || path->depth != 1 || !path->indices || path->indices[0] >= 3 ||
      !out || out->size != sizeof(*out)) {
    ++faults;
    return AX_E_ARGUMENT;
  }
  ++live_reads;
  *out = (struct ax_object_number){.size = sizeof(*out), .kind = AX_VALUE_REAL};
  out->real.sign = 1;
  out->real.digits[0] = (ax_u8)(5u + path->indices[0]);
  return AX_OK;
}
static ax_status matrix_number(void* owner, const struct ax_object_path* path, ax_u32 row,
                               ax_u32 column, struct ax_object_number* out) {
  (void)owner;
  (void)path;
  (void)row;
  (void)column;
  (void)out;
  ++faults;
  return AX_E_TYPE;
}
static ax_status open_backing(void* owner, ax_u32 ordinal, struct ax_object_backing* out) {
  if (owner != &context || live || ready || ordinal != AX_OBJECT_ROOT_LIST + 9u || !out ||
      out->size != sizeof(*out)) {
    ++faults;
    return AX_E_ARGUMENT;
  }
  if (open_failure)
    return AX_E_IO;
  ++opens;
  live = 1;
  position = 0;
  *out = (struct ax_object_backing){sizeof(*out), AX_OBJECT_BACKING_REV19148, ordinal, length, 11};
  return AX_OK;
}
static const struct ax_objects_api_v2 table = {
    .copy = {sizeof(struct ax_objects_api), root, inspect, number, matrix_number, NULL},
    .open_backing = open_backing};
static ax_status query(void* owner, ax_u32 id, ax_u32 version, struct ax_service* out) {
  if (owner != &context || id != AX_SERVICE_ORIGINAL_OBJECTS || !out || out->size != sizeof(*out) ||
      (version != 1 && version != 2)) {
    ++faults;
    return AX_E_ARGUMENT;
  }
  if (version == 2) {
    ++backing_queries;
    if (unavailable)
      return AX_E_UNAVAILABLE;
  }
  *out = (struct ax_service){sizeof(*out),
                             id,
                             version,
                             AX_SERVICE_UI_THREAD,
                             version == 1 ? sizeof(table.copy) : sizeof(table),
                             &table,
                             owner};
  return AX_OK;
}
static ax_i32 file_size(void* owner, ax_i32 token) {
  if (owner != &context || token != 11 || !live) {
    ++faults;
    return AX_E_HANDLE;
  }
  ++sizes;
  return sizes == dirty_at ? AX_E_DIRTY : (ax_i32)length;
}
static ax_i32 seek(void* owner, ax_i32 token, ax_i32 offset, ax_u32 whence) {
  if (owner != &context || token != 11 || !live || offset < 0 || (unsigned)offset > length ||
      whence != AX_SEEK_SET) {
    ++faults;
    return AX_E_ARGUMENT;
  }
  position = (unsigned)offset;
  return offset;
}
static ax_i32 read_file(void* owner, ax_i32 token, void* output, ax_u32 bytes) {
  if (owner != &context || token != 11 || !live || !output || bytes > length - position) {
    ++faults;
    return AX_E_ARGUMENT;
  }
  ++file_reads;
  if (read_failure)
    return AX_E_IO;
  if (short_read && bytes)
    --bytes;
  /* Synthetic arrays have the explicit extents checked above or sizeof bounds. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, wire + position, bytes);
  position += bytes;
  return (ax_i32)bytes;
}
static ax_status close_file(void* owner, ax_i32 token) {
  if (owner != &context || token != 11 || !live || !watched_output ||
      memcmp(watched_output, original_output, sizeof(original_output))) {
    ++faults;
    return AX_E_HANDLE;
  }
  live = 0;
  ++closes;
  return close_failure ? AX_E_IO : AX_OK;
}
static void preserve(char* output) {
  /* Synthetic arrays have the explicit extents checked above or sizeof bounds. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(output, 0xa5, CAS_OBJECT_LITERAL_BYTES);
  /* Synthetic arrays have the explicit extents checked above or sizeof bounds. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, "keep this input", 16);
  /* Synthetic arrays have the explicit extents checked above or sizeof bounds. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(original_output, output, sizeof(original_output));
  watched_output = output;
}
static int fails(const struct cas_object_provider* provider, char* output, ax_status expected,
                 enum cas_object_issue expected_issue, size_t capacity) {
  preserve(output);
  enum cas_object_issue problem = CAS_OBJECT_NONE;
  CHECK(cas_objects_literal(provider, AX_OBJECT_ROOT_LIST + 9, output, capacity, &problem) ==
        expected);
  CHECK(problem == expected_issue && !memcmp(output, original_output, sizeof(original_output)));
  CHECK(!live && opens == closes && !faults);
  return 0;
}
int cas_objects_backing_test(void) {
  const struct ax_api api = {.magic = AX_API_MAGIC,
                             .major = 1,
                             .minor = 8,
                             .size = sizeof(api),
                             .capabilities =
                                 AX_CAP_SYSTEM_SERVICES | AX_CAP_APP_FILES | AX_CAP_FILE_SEEK,
                             .context = &context,
                             .query_service = query,
                             .file_read = read_file,
                             .file_close = close_file,
                             .file_seek = seek,
                             .file_size = file_size};
  struct cas_object_provider provider;
  CHECK(!cas_objects_open(&api, &provider));
  struct {
    char text[CAS_OBJECT_LITERAL_BYTES];
    unsigned guard;
  } output = {.guard = 0xabc123ef};
  prepare();
  preserve(output.text);
  enum cas_object_issue problem;
  CHECK(!cas_objects_literal(&provider, AX_OBJECT_ROOT_LIST + 9, output.text, sizeof(output.text),
                             &problem));
  CHECK(!strcmp(output.text, "list(2,4,8)") && problem == CAS_OBJECT_NONE && !live && opens == 1 &&
        closes == 1);
  CHECK(file_reads == 1 && sizes >= 8 && !faults);
  unsigned identity_checks = sizes;
  for (unsigned at = 1; at <= identity_checks; ++at) {
    prepare();
    dirty_at = at;
    CHECK(!fails(&provider, output.text, AX_E_DIRTY, CAS_OBJECT_READ, sizeof(output.text)));
    CHECK(opens == 1 && closes == 1);
  }
  for (unsigned fault = 0; fault < 4; ++fault) {
    prepare();
    open_failure = fault == 0;
    read_failure = fault == 1;
    short_read = fault == 2;
    close_failure = fault == 3;
    CHECK(!fails(&provider, output.text, AX_E_IO, CAS_OBJECT_READ, sizeof(output.text)));
    CHECK(opens == (fault != 0));
  }
  prepare();
  unavailable = 1;
  CHECK(!fails(&provider, output.text, AX_E_UNAVAILABLE, CAS_OBJECT_LAZY, sizeof(output.text)));
  CHECK(!opens && backing_queries == 1);
  for (size_t capacity = 1; capacity < sizeof("list(2,4,8)"); ++capacity) {
    prepare();
    CHECK(!fails(&provider, output.text, AX_E_RANGE, CAS_OBJECT_CAPACITY, capacity));
    CHECK(opens == 1 && closes == 1);
  }
  prepare();
  length = 4097;
  CHECK(!fails(&provider, output.text, AX_E_RANGE, CAS_OBJECT_READ, sizeof(output.text)));
  prepare();
  wire[67] = 10;
  CHECK(!fails(&provider, output.text, AX_E_TYPE, CAS_OBJECT_KIND, sizeof(output.text)));
  prepare();
  /* Synthetic arrays have the explicit extents checked above or sizeof bounds. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(wire, 0, sizeof(wire));
  length = 0;
  list(33);
  for (unsigned i = 0; i < 33; ++i)
    real(1);
  CHECK(!fails(&provider, output.text, AX_E_RANGE, CAS_OBJECT_READ, sizeof(output.text)));
  prepare();
  /* Synthetic arrays have the explicit extents checked above or sizeof bounds. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(wire, 0, sizeof(wire));
  length = 0;
  list(2);
  list(2);
  real(3);
  real(2);
  real(1);
  CHECK(!fails(&provider, output.text, AX_E_TYPE, CAS_OBJECT_KIND, sizeof(output.text)));
  prepare();
  /* Synthetic arrays have the explicit extents checked above or sizeof bounds. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(wire, 0, sizeof(wire));
  length = 0;
  list(2);
  list(1);
  list(1);
  list(1);
  real(2);
  real(1);
  CHECK(!fails(&provider, output.text, AX_E_RANGE, CAS_OBJECT_READ, sizeof(output.text)));
  prepare();
  ready = 1;
  live_reads = 0;
  CHECK(!cas_objects_literal(&provider, AX_OBJECT_ROOT_LIST + 9, output.text, sizeof(output.text),
                             &problem));
  CHECK(!strcmp(output.text, "list(5,6,7)") && live_reads == 3 && !opens && !backing_queries);
  prepare();
  preserve(output.text);
  CHECK(cas_objects_literal(&provider, 25, output.text, sizeof(output.text), &problem) ==
        AX_E_UNAVAILABLE);
  CHECK(problem == CAS_OBJECT_LAZY && !backing_queries &&
        !memcmp(output.text, original_output, sizeof(original_output)));
  prepare();
  preserve(output.text);
  CHECK(!cas_objects_literal(&provider, AX_OBJECT_ROOT_LIST + 9, output.text, sizeof(output.text),
                             &problem));
  CHECK(!strcmp(output.text, "list(2,4,8)") && opens == closes && !live && !faults &&
        output.guard == 0xabc123ef);
  return 0;
}
