/* SPDX-License-Identifier: GPL-2.0-or-later
 * Read-only original-object copies, serialized without binary floating point.
 * No allocator, original write, evaluator, file or callback survives a call.
 * A current lazy fixed list may use the optional bounded SDK reader without
 * loading it into the original OS. Commit only after every read and close.
 */
#include "objects.h"
#include "ax_object_reader.h"
#include <stdint.h>

ax_status cas_objects_open(const struct ax_api* api, struct cas_object_provider* output) {
  if (!output)
    return AX_E_ARGUMENT;
  struct ax_service service = {.size = sizeof(service)};
  ax_status status =
      aspex_query_service(api, AX_SERVICE_ORIGINAL_OBJECTS, AX_OBJECTS_VERSION, &service);
  if (status)
    return status;
  if (service.size < sizeof(service) || service.id != AX_SERVICE_ORIGINAL_OBJECTS ||
      service.version != AX_OBJECTS_VERSION || !(service.flags & AX_SERVICE_UI_THREAD) ||
      !service.table || service.table_bytes < sizeof(struct ax_objects_api) || !service.context)
    return AX_E_ABI;
  const struct ax_objects_api* table = service.table;
  if (table->size < sizeof(*table) || table->size > service.table_bytes || !table->root ||
      !table->inspect || !table->number || !table->matrix_number)
    return AX_E_ABI;
  *output = (struct cas_object_provider){table, service.context, api};
  return AX_OK;
}
ax_status cas_objects_root(const struct cas_object_provider* provider, ax_u32 ordinal,
                           struct ax_object_root* output) {
  if (!provider || !provider->table || !provider->context || !output ||
      ordinal >= AX_OBJECT_ROOT_COUNT)
    return AX_E_ARGUMENT;
  struct ax_object_root root = {.size = sizeof(root)};
  ax_status status = provider->table->root(provider->context, ordinal, &root);
  if (status)
    return status;
  if (root.size < sizeof(root) || root.id != ordinal || !root.name[0] ||
      (root.name[0] && root.name[1] && root.name[2] && root.name[3]))
    return AX_E_ABI;
  *output = root;
  return AX_OK;
}
ax_status cas_objects_inspect(const struct cas_object_provider* provider, ax_u32 ordinal,
                              struct ax_object_info* output) {
  if (!provider || !provider->table || !provider->context || !output ||
      ordinal >= AX_OBJECT_ROOT_COUNT)
    return AX_E_ARGUMENT;
  struct ax_object_path path = {ordinal, 0, NULL};
  struct ax_object_info info = {.size = sizeof(info)};
  ax_status status = provider->table->inspect(provider->context, &path, &info);
  if (info.size < sizeof(info) || info.state > AX_OBJECT_MISSING)
    return AX_E_ABI;
  if (!status || status == AX_E_UNAVAILABLE || status == AX_E_NOT_FOUND)
    *output = info;
  return status;
}
struct literal {
  char bytes[CAS_OBJECT_LITERAL_BYTES];
  size_t used;
  ax_status status;
};
static void emit(struct literal* literal, char value) {
  if (literal->used + 1u >= sizeof(literal->bytes)) {
    literal->status = AX_E_RANGE;
    return;
  }
  literal->bytes[literal->used++] = value;
}
static void word(struct literal* literal, const char* value) {
  while (*value)
    emit(literal, *value++);
}
static void unsigned_decimal(struct literal* literal, ax_u32 number) {
  char digits[10];
  unsigned used = 0;
  do {
    digits[used++] = (char)('0' + number % 10u);
    number /= 10u;
  } while (number);
  while (used)
    emit(literal, digits[--used]);
}
static ax_status decimal(struct literal* literal, const struct ax_decimal* value) {
  if (value->reserved || value->sign < -1 || value->sign > 1)
    return AX_E_TYPE;
  unsigned last = 0;
  for (unsigned i = 0; i < 15; ++i) {
    if (value->digits[i] > 9)
      return AX_E_TYPE;
    if (value->digits[i])
      last = i + 1;
  }
  if (!last) {
    if (value->sign)
      return AX_E_TYPE;
    emit(literal, '0');
    return literal->status;
  }
  if (!value->sign)
    return AX_E_TYPE;
  int64_t scale = (int64_t)value->exponent - (int64_t)(last - 1u);
  if (scale)
    emit(literal, '(');
  if (value->sign < 0)
    emit(literal, '-');
  for (unsigned i = 0; i < last; ++i)
    emit(literal, (char)('0' + value->digits[i]));
  if (scale) {
    word(literal, scale < 0 ? "/10^" : "*10^");
    unsigned_decimal(literal, (ax_u32)(scale < 0 ? -scale : scale));
    emit(literal, ')');
  }
  return literal->status;
}
static ax_status number(struct literal* literal, const struct ax_object_number* value) {
  if (value->size < sizeof(*value) ||
      (value->kind != AX_VALUE_INTEGER && value->kind != AX_VALUE_REAL &&
       value->kind != AX_OBJECT_COMPLEX))
    return AX_E_TYPE;
  unsigned complex = value->kind == AX_OBJECT_COMPLEX;
  if (!complex) {
    if (value->imaginary.sign || value->imaginary.exponent || value->imaginary.reserved)
      return AX_E_TYPE;
    for (unsigned i = 0; i < 15; ++i)
      if (value->imaginary.digits[i])
        return AX_E_TYPE;
  }
  if (complex)
    emit(literal, '(');
  ax_status status = decimal(literal, &value->real);
  if (status || !complex)
    return status;
  word(literal, "+(");
  status = decimal(literal, &value->imaginary);
  word(literal, ")*sqrt(-1))");
  return status ? status : literal->status;
}
static enum cas_object_issue issue(ax_status status, const struct ax_object_info* info) {
  if (status == AX_E_UNAVAILABLE && info->state == AX_OBJECT_LAZY)
    return CAS_OBJECT_LAZY;
  if (status == AX_E_NOT_FOUND)
    return CAS_OBJECT_ABSENT;
  return CAS_OBJECT_READ;
}
static int saved_reader_available(const struct ax_api* api) {
  const ax_u32 required = AX_CAP_APP_FILES | AX_CAP_FILE_SEEK | AX_CAP_SYSTEM_SERVICES;
  return api && (api->capabilities & required) == required && api->file_read && api->file_size &&
         api->file_seek && api->file_close;
}
static ax_status copy_literal(const struct cas_object_provider* provider, ax_u32 ordinal,
                              const struct ax_object_info* info, struct ax_object_reader* reader,
                              struct literal* literal, enum cas_object_issue* problem) {
  if (info->state != AX_OBJECT_READY)
    return AX_E_ABI;
  unsigned list = info->kind == AX_OBJECT_LIST, matrix = info->kind == AX_OBJECT_MATRIX;
  if (!list && !matrix && info->kind != AX_VALUE_INTEGER && info->kind != AX_VALUE_REAL &&
      info->kind != AX_OBJECT_COMPLEX) {
    *problem = CAS_OBJECT_KIND;
    return AX_E_TYPE;
  }
  if ((list && info->count > CAS_OBJECT_ELEMENTS) ||
      (matrix && (info->rows < 1 || info->columns < 1 || info->rows > CAS_OBJECT_ELEMENTS ||
                  info->columns > CAS_OBJECT_ELEMENTS / info->rows ||
                  info->count != info->rows * info->columns))) {
    *problem = CAS_OBJECT_SHAPE;
    return AX_E_RANGE;
  }
  struct ax_object_path path = {ordinal, 0, NULL};
  ax_u32 index = 0, count = list || matrix ? info->count : 1;
  if (list) {
    path.depth = 1;
    path.indices = &index;
  }
  int explicit_shape = matrix && (info->rows == 1 || info->columns == 1);
  if (list)
    word(literal, "list");
  else if (explicit_shape)
    word(literal, "matrix");
  if (list || matrix)
    emit(literal, '(');
  for (index = 0; index < count; ++index) {
    if (index)
      emit(literal, ',');
    if (matrix && index % info->columns == 0) {
      if (explicit_shape)
        word(literal, "vector");
      emit(literal, '(');
    }
    struct ax_object_number value = {.size = sizeof(value)};
    ax_status status =
        reader   ? ax_object_reader_number(reader, &path, &value)
        : matrix ? provider->table->matrix_number(provider->context, &path, index / info->columns,
                                                  index % info->columns, &value)
                 : provider->table->number(provider->context, &path, &value);
    if (status) {
      *problem = status == AX_E_TYPE ? CAS_OBJECT_KIND : CAS_OBJECT_READ;
      return status;
    }
    if (!list && !matrix && value.kind != info->kind)
      return AX_E_DIRTY;
    status = number(literal, &value);
    if (status) {
      *problem = status == AX_E_RANGE ? CAS_OBJECT_CAPACITY : CAS_OBJECT_READ;
      return status;
    }
    if (matrix && index % info->columns == info->columns - 1u)
      emit(literal, ')');
  }
  if (list || matrix)
    emit(literal, ')');
  if (literal->status)
    *problem = CAS_OBJECT_CAPACITY;
  return literal->status;
}
ax_status cas_objects_literal(const struct cas_object_provider* provider, ax_u32 ordinal,
                              char* output, size_t capacity, enum cas_object_issue* problem) {
  if (!output || !capacity || !problem)
    return AX_E_ARGUMENT;
  *problem = CAS_OBJECT_READ;
  struct ax_object_info info = {.size = sizeof(info)};
  ax_status status = cas_objects_inspect(provider, ordinal, &info);
  struct ax_object_reader reader = {0};
  const struct ax_object_path root = {ordinal, 0, NULL};
  if (status == AX_E_UNAVAILABLE && info.state == AX_OBJECT_LAZY &&
      saved_reader_available(provider->api) && ordinal >= AX_OBJECT_ROOT_LIST &&
      ordinal < AX_OBJECT_ROOT_ANS) {
    /* UI-only stack/cache; no allocation or retained provider callback. These
     * independent structural bounds precede the 16-number/256-character limit. */
    const struct ax_object_reader_limits limits = {4096, 33, 2};
    status = ax_object_reader_open(&reader, provider->api, ordinal, &limits);
    if (!status)
      status = ax_object_reader_inspect(&reader, &root, &info);
    if (!status && info.kind != AX_OBJECT_LIST)
      status = AX_E_ABI;
  }
  if (status)
    *problem = issue(status, &info);
  struct literal literal = {.used = 0, .status = AX_OK};
  if (!status)
    status = copy_literal(provider, ordinal, &info, reader.api ? &reader : NULL, &literal, problem);
  if (reader.api) {
    if (!status) {
      /* A cache hit must still validate the current root before publication. */
      struct ax_object_info final = {.size = sizeof(final)};
      status = ax_object_reader_inspect(&reader, &root, &final);
      if (!status &&
          (final.kind != info.kind || final.state != info.state || final.count != info.count))
        status = AX_E_DIRTY;
      if (status)
        *problem = CAS_OBJECT_READ;
    }
    /* Close consumes the scope token even on I/O failure. Never retry it or
     * publish an expression when the closing operation reported an error. */
    ax_status closed = ax_object_reader_close(&reader);
    if (closed) {
      status = closed;
      *problem = CAS_OBJECT_READ;
    }
  }
  if (status)
    return status;
  if (literal.used >= capacity) {
    *problem = CAS_OBJECT_CAPACITY;
    return AX_E_RANGE;
  }
  literal.bytes[literal.used] = 0;
  for (size_t i = 0; i <= literal.used; ++i)
    output[i] = literal.bytes[i];
  *problem = CAS_OBJECT_NONE;
  return AX_OK;
}
