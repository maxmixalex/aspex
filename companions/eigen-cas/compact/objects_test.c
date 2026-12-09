/* SPDX-License-Identifier: GPL-2.0-or-later. Synthetic copied-value contracts. */
#include "objects.h"
#include <limits.h>
#include <stdint.h>
#include <string.h>

unsigned cas_objects_checks;
int cas_objects_backing_test(void);
static unsigned query_shape, root_bad, fail_read, reads, bad_arguments;
static ax_status read_status;
static int context;
static struct ax_object_info information;
static struct ax_object_number values[CAS_OBJECT_ELEMENTS];
#define CHECK(value)                                                                               \
  do {                                                                                             \
    ++cas_objects_checks;                                                                          \
    if (!(value))                                                                                  \
      return __LINE__;                                                                             \
  } while (0)

static ax_status root(void* owner, ax_u32 ordinal, struct ax_object_root* out) {
  if (owner != &context || !out || out->size != sizeof(*out) || ordinal >= AX_OBJECT_ROOT_COUNT) {
    ++bad_arguments;
    return AX_E_ARGUMENT;
  }
  *out = (struct ax_object_root){sizeof(*out), ordinal, {'A', 0, 0, 0}};
  if (root_bad == 1)
    ++out->id;
  if (root_bad == 2)
    out->name[1] = out->name[2] = out->name[3] = 'X';
  return AX_OK;
}
static ax_status inspect(void* owner, const struct ax_object_path* path,
                         struct ax_object_info* out) {
  if (owner != &context || !path || path->root >= AX_OBJECT_ROOT_COUNT || path->depth ||
      path->indices || !out || out->size != sizeof(*out)) {
    ++bad_arguments;
    return AX_E_ARGUMENT;
  }
  if (read_status == AX_E_IO)
    return read_status;
  *out = information;
  return read_status;
}
static ax_status copy_number(unsigned index, struct ax_object_number* out) {
  ++reads;
  if (reads == fail_read)
    return AX_E_IO;
  if (!out || out->size != sizeof(*out) || index >= CAS_OBJECT_ELEMENTS) {
    ++bad_arguments;
    return AX_E_ARGUMENT;
  }
  *out = values[index];
  return AX_OK;
}
static ax_status number(void* owner, const struct ax_object_path* path,
                        struct ax_object_number* out) {
  unsigned list = information.kind == AX_OBJECT_LIST;
  if (owner != &context || !path || path->root >= AX_OBJECT_ROOT_COUNT || path->depth != list ||
      (list ? !path->indices : path->indices != NULL)) {
    ++bad_arguments;
    return AX_E_ARGUMENT;
  }
  return copy_number(list ? path->indices[0] : 0, out);
}
static ax_status matrix_number(void* owner, const struct ax_object_path* path, ax_u32 row,
                               ax_u32 column, struct ax_object_number* out) {
  if (owner != &context || !path || path->root >= AX_OBJECT_ROOT_COUNT || path->depth ||
      path->indices || row >= information.rows || column >= information.columns) {
    ++bad_arguments;
    return AX_E_ARGUMENT;
  }
  return copy_number(row * information.columns + column, out);
}
static struct ax_objects_api table = {sizeof(table), root, inspect, number, matrix_number, NULL};
static ax_status query(void* owner, ax_u32 id, ax_u32 version, struct ax_service* out) {
  if (owner != &context || id != AX_SERVICE_ORIGINAL_OBJECTS || version != 1 || !out ||
      out->size != sizeof(*out)) {
    ++bad_arguments;
    return AX_E_ARGUMENT;
  }
  if (query_shape == 1)
    return AX_E_UNAVAILABLE;
  *out = (struct ax_service){sizeof(*out),  id,     version, AX_SERVICE_UI_THREAD,
                             sizeof(table), &table, owner};
  if (query_shape == 2)
    --out->size;
  if (query_shape == 3)
    ++out->id;
  if (query_shape == 4)
    ++out->version;
  if (query_shape == 5)
    out->flags = 0;
  if (query_shape == 6)
    --out->table_bytes;
  if (query_shape == 7)
    out->table = NULL;
  if (query_shape == 8)
    out->context = NULL;
  return AX_OK;
}
static void integer(unsigned index, ax_u32 value) {
  values[index] =
      (struct ax_object_number){.size = sizeof(values[index]), .kind = AX_VALUE_INTEGER};
  if (!value)
    return;
  char reversed[10];
  unsigned count = 0;
  do {
    reversed[count++] = (char)(value % 10u);
    value /= 10u;
  } while (value);
  values[index].real.sign = 1;
  values[index].real.exponent = (ax_i32)count - 1;
  for (unsigned i = 0; i < count; ++i)
    values[index].real.digits[i] = (ax_u8)reversed[count - i - 1u];
}
int cas_objects_test(void) {
  struct ax_api api = {.magic = AX_API_MAGIC,
                       .major = 1,
                       .minor = 8,
                       .size = sizeof(api),
                       .capabilities = AX_CAP_SYSTEM_SERVICES,
                       .context = &context,
                       .query_service = query};
  struct cas_object_provider provider = {.table = &table, .context = &context},
                             unchanged = provider;
  for (query_shape = 1; query_shape <= 8; ++query_shape) {
    CHECK(cas_objects_open(&api, &provider) == (query_shape == 1 ? AX_E_UNAVAILABLE : AX_E_ABI));
    CHECK(!memcmp(&provider, &unchanged, sizeof(provider)));
  }
  query_shape = 0;
  api.minor = 7;
  CHECK(cas_objects_open(&api, &provider) == AX_E_UNAVAILABLE);
  api.minor = 8;
  api.capabilities = 0;
  CHECK(cas_objects_open(&api, &provider) == AX_E_UNAVAILABLE);
  api.capabilities = AX_CAP_SYSTEM_SERVICES;
  table.size = sizeof(table) - 1;
  CHECK(cas_objects_open(&api, &provider) == AX_E_ABI);
  table.size = sizeof(table) + 1;
  CHECK(cas_objects_open(&api, &provider) == AX_E_ABI);
  table.size = sizeof(table);
  table.matrix_number = NULL;
  CHECK(cas_objects_open(&api, &provider) == AX_E_ABI);
  table.matrix_number = matrix_number;
  CHECK(!cas_objects_open(&api, &provider));
  for (unsigned i = 0; i < AX_OBJECT_ROOT_COUNT; ++i) {
    struct ax_object_root item;
    CHECK(!cas_objects_root(&provider, i, &item) && item.id == i && item.name[0] == 'A');
  }
  struct ax_object_root saved_root = {sizeof(saved_root), 999, {'X', 0, 0, 0}},
                        result_root = saved_root;
  for (root_bad = 1; root_bad <= 2; ++root_bad) {
    CHECK(cas_objects_root(&provider, 0, &result_root) == AX_E_ABI);
    CHECK(!memcmp(&saved_root, &result_root, sizeof(result_root)));
  }
  root_bad = 0;
  CHECK(cas_objects_root(&provider, AX_OBJECT_ROOT_COUNT, &result_root) == AX_E_ARGUMENT);
  information = (struct ax_object_info){.size = sizeof(information), .kind = AX_VALUE_INTEGER};
  struct {
    char out[CAS_OBJECT_LITERAL_BYTES];
    unsigned guard;
  } output = {.out = "unchanged", .guard = 0xabcdef01};
  enum cas_object_issue problem;
  integer(0, 314159);
  CHECK(!cas_objects_literal(&provider, 25, output.out, sizeof(output.out), &problem));
  CHECK(problem == CAS_OBJECT_NONE && !strcmp(output.out, "314159"));
  integer(0, 0);
  CHECK(!cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem));
  CHECK(!strcmp(output.out, "0"));
  integer(0, 1);
  values[0].real.exponent = -1;
  CHECK(!cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem));
  CHECK(!strcmp(output.out, "(1/10^1)"));
  values[0].real.exponent = INT32_MIN;
  CHECK(!cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem));
  CHECK(!strcmp(output.out, "(1/10^2147483648)"));
  values[0].real.exponent = INT32_MAX;
  CHECK(!cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem));
  CHECK(!strcmp(output.out, "(1*10^2147483647)"));
  integer(0, 1);
  information.kind = AX_OBJECT_COMPLEX;
  values[0].kind = AX_OBJECT_COMPLEX;
  values[0].imaginary.sign = -1;
  values[0].imaginary.digits[0] = 2;
  CHECK(!cas_objects_literal(&provider, 27, output.out, sizeof(output.out), &problem));
  CHECK(!strcmp(output.out, "(1+(-2)*sqrt(-1))"));
  information.kind = AX_OBJECT_LIST;
  information.count = 3;
  for (unsigned i = 0; i < 3; ++i)
    integer(i, 2u << i);
  reads = 0;
  CHECK(!cas_objects_literal(&provider, AX_OBJECT_ROOT_LIST + 9, output.out, sizeof(output.out),
                             &problem));
  CHECK(reads == 3 && !strcmp(output.out, "list(2,4,8)"));
  information.count = 1;
  reads = 0;
  CHECK(!cas_objects_literal(&provider, AX_OBJECT_ROOT_LIST, output.out, sizeof(output.out),
                             &problem));
  CHECK(reads == 1 && !strcmp(output.out, "list(2)"));
  information.count = 0;
  reads = 0;
  CHECK(!cas_objects_literal(&provider, AX_OBJECT_ROOT_LIST, output.out, sizeof(output.out),
                             &problem));
  CHECK(!reads && !strcmp(output.out, "list()"));
  information.kind = AX_OBJECT_MATRIX;
  information.rows = information.columns = information.count = 1;
  reads = 0;
  CHECK(!cas_objects_literal(&provider, AX_OBJECT_ROOT_MATRIX, output.out, sizeof(output.out),
                             &problem));
  CHECK(reads == 1 && !strcmp(output.out, "matrix(vector(2))"));
  information.rows = 2;
  information.columns = 3;
  information.count = 6;
  for (unsigned i = 0; i < 6; ++i)
    integer(i, i + 1);
  reads = 0;
  CHECK(!cas_objects_literal(&provider, AX_OBJECT_ROOT_MATRIX, output.out, sizeof(output.out),
                             &problem));
  CHECK(reads == 6 && !strcmp(output.out, "((1,2,3),(4,5,6))"));
  char before[CAS_OBJECT_LITERAL_BYTES];
  for (unsigned i = 0; i < sizeof(before); ++i)
    before[i] = output.out[i];
  struct ax_object_number original[CAS_OBJECT_ELEMENTS];
  for (unsigned i = 0; i < CAS_OBJECT_ELEMENTS; ++i)
    original[i] = values[i];
  for (fail_read = 1; fail_read <= 6; ++fail_read) {
    reads = 0;
    CHECK(cas_objects_literal(&provider, AX_OBJECT_ROOT_MATRIX, output.out, sizeof(output.out),
                              &problem) == AX_E_IO);
    CHECK(!memcmp(output.out, before, sizeof(before)) && !memcmp(values, original, sizeof(values)));
  }
  fail_read = 0;
  for (unsigned capacity = 1; capacity < strlen(before) + 1u; ++capacity) {
    CHECK(cas_objects_literal(&provider, AX_OBJECT_ROOT_MATRIX, output.out, capacity, &problem) ==
          AX_E_RANGE);
    CHECK(problem == CAS_OBJECT_CAPACITY && !memcmp(output.out, before, sizeof(before)));
  }
  for (unsigned bad = 0; bad < 6; ++bad) {
    information.kind = bad == 0 ? AX_OBJECT_LIST : AX_OBJECT_MATRIX;
    information.count = bad == 0 ? 17 : 2;
    information.rows = bad == 1 ? 0 : bad == 2 ? UINT32_MAX : 2;
    information.columns = bad == 3 ? 0 : bad == 4 ? UINT32_MAX : 2;
    reads = 0;
    CHECK(cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem) ==
          AX_E_RANGE);
    CHECK(problem == CAS_OBJECT_SHAPE && !reads && !memcmp(output.out, before, sizeof(before)));
  }
  information = (struct ax_object_info){
      .size = sizeof(information), .kind = AX_OBJECT_LIST, .state = AX_OBJECT_LAZY};
  read_status = AX_E_UNAVAILABLE;
  CHECK(cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem) ==
        AX_E_UNAVAILABLE);
  CHECK(problem == CAS_OBJECT_LAZY && !memcmp(output.out, before, sizeof(before)));
  read_status = AX_E_NOT_FOUND;
  information.state = AX_OBJECT_MISSING;
  CHECK(cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem) ==
        AX_E_NOT_FOUND);
  CHECK(problem == CAS_OBJECT_ABSENT && !memcmp(output.out, before, sizeof(before)));
  read_status = AX_OK;
  information.state = AX_OBJECT_READY;
  information.count = 2;
  values[1].kind = AX_OBJECT_LIST;
  CHECK(cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem) == AX_E_TYPE);
  CHECK(!memcmp(output.out, before, sizeof(before)));
  information.kind = AX_VALUE_INTEGER;
  integer(0, 12);
  for (unsigned malformed = 0; malformed < 4; ++malformed) {
    struct ax_object_number good = values[0];
    if (malformed == 0)
      values[0].real.digits[2] = 10;
    if (malformed == 1)
      values[0].real.reserved = 1;
    if (malformed == 2)
      values[0].real.sign = 0;
    if (malformed == 3)
      values[0].size = 1;
    CHECK(cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem) == AX_E_TYPE);
    CHECK(!memcmp(output.out, before, sizeof(before)));
    values[0] = good;
  }
  information.kind = AX_OBJECT_LIST;
  information.count = CAS_OBJECT_ELEMENTS;
  for (unsigned i = 0; i < CAS_OBJECT_ELEMENTS; ++i) {
    integer(i, 1234567890u);
    values[i].real.exponent = -20;
  }
  CHECK(cas_objects_literal(&provider, 0, output.out, sizeof(output.out), &problem) == AX_E_RANGE);
  CHECK(problem == CAS_OBJECT_CAPACITY && !memcmp(output.out, before, sizeof(before)));
  CHECK(output.guard == 0xabcdef01 && !bad_arguments);
  return cas_objects_backing_test();
}
