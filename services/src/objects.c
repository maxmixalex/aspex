#include "objects.h"

#ifdef ASPEX_EXPERIMENTAL_OBJECTS
static ax_u32 u16(const ax_u8* p) {
  return (ax_u32)p[0] | (ax_u32)p[1] << 8;
}
static ax_u32 u32(const ax_u8* p) {
  return u16(p) | u16(p + 2) << 16;
}
static void zero(void* output, ax_u32 bytes) {
  ax_u8* p = output;
  while (bytes--)
    *p++ = 0;
}
static ax_status read_at(ax_u32 address, ax_u32 offset, void* output, ax_u32 bytes) {
  if (!address || offset > 0xffffffffu - address || bytes > 0xffffffffu - address - offset)
    return AX_E_FIRMWARE;
  return ax_stock_objects.read(address + offset, output, bytes);
}
static ax_status foreground(void* context) {
  const struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  return scope->child_scopes ? AX_E_BUSY : AX_OK;
}
static ax_status root(void* context, ax_u32 index, struct ax_object_root* output) {
  ax_status status = foreground(context);
  if (status)
    return status;
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  if (index >= AX_OBJECT_ROOT_COUNT)
    return AX_E_NOT_FOUND;
  struct ax_object_root result;
  zero(&result, sizeof(result));
  result.size = sizeof(result);
  result.id = index;
  if (index < 27)
    result.name[0] = index == 26 ? 0x3b8 : (ax_u16)('A' + index);
  else if (index == AX_OBJECT_ROOT_ANS) {
    result.name[0] = 'A';
    result.name[1] = 'n';
    result.name[2] = 's';
  } else {
    result.name[0] = index < 37 ? 'Z' : index < 47 ? 'M' : 'L';
    result.name[1] = (ax_u16)('0' + (index - 27) % 10);
  }
  *output = result;
  return AX_OK;
}
static ax_status resolve(void* context, const struct ax_object_path* path, ax_u32* address,
                         struct ax_object_info* info) {
  ax_status status = foreground(context);
  if (status)
    return status;
  if (!path || path->root >= AX_OBJECT_ROOT_COUNT || (path->depth && !path->indices))
    return AX_E_ARGUMENT;
  zero(info, sizeof(*info));
  info->size = sizeof(*info);
  status = ax_stock_objects.root(path->root, address);
  if (status)
    return status;
  for (ax_u32 depth = 0;; ++depth) {
    if (!*address) {
      info->state = AX_OBJECT_MISSING;
      return AX_E_NOT_FOUND;
    }
    ax_u8 header[16];
    status = read_at(*address, 0, header, 4);
    if (status)
      return status;
    info->kind = header[0];
    /* Only the original fixed list slots use this lazy-cache marker. */
    if (!depth && path->root >= AX_OBJECT_ROOT_LIST && path->root < AX_OBJECT_ROOT_ANS &&
        (header[1] & 2u)) {
      info->kind = AX_OBJECT_LIST;
      info->state = AX_OBJECT_LAZY;
      return AX_E_UNAVAILABLE;
    }
    if (depth == path->depth)
      return AX_OK;
    if (header[0] != AX_OBJECT_LIST)
      return AX_E_TYPE;
    status = read_at(*address, 4, header, 2);
    if (status)
      return status;
    ax_u32 index = path->indices[depth];
    if (index >= u16(header))
      return AX_E_RANGE;
    status = read_at(*address, 8u + index * 4u, header, 4);
    if (status)
      return status;
    *address = u32(header);
  }
}
static ax_status shape(ax_u32 address, struct ax_object_info* info) {
  ax_u8 header[12];
  if (info->kind == AX_VALUE_STRING || info->kind == AX_OBJECT_LIST) {
    ax_status status = read_at(address, 4, header, 2);
    if (status)
      return status;
    info->count = u16(header);
  } else if (info->kind == AX_OBJECT_MATRIX) {
    ax_status status = read_at(address, 4, header, sizeof(header));
    if (status)
      return status;
    info->rows = u32(header + 4);
    info->columns = u32(header + 8);
    if (info->columns && info->rows > 0xffffffffu / info->columns)
      return AX_E_FIRMWARE;
    info->count = info->rows * info->columns;
  }
  return AX_OK;
}
static ax_status inspect(void* context, const struct ax_object_path* path,
                         struct ax_object_info* output) {
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  ax_u32 address;
  struct ax_object_info info;
  ax_status status = resolve(context, path, &address, &info);
  if ((status == AX_E_UNAVAILABLE || status == AX_E_NOT_FOUND) && info.state != AX_OBJECT_READY) {
    *output = info;
    return status;
  }
  if (!status)
    status = shape(address, &info);
  if (!status)
    *output = info;
  return status;
}
static ax_status decimal(const ax_u8* data, int packed, struct ax_decimal* output) {
  ax_u8 coefficient[8];
  zero(output, sizeof(*output));
  if (packed) {
    ax_u32 sign = data[7] >> 4;
    if (sign != 0 && sign != 9)
      return AX_E_TYPE;
    output->sign = sign ? -1 : 1;
    ax_u32 exponent = u16(data) & 0xfffu;
    output->exponent = exponent & 0x800u ? (ax_i32)exponent - 4096 : (ax_i32)exponent;
    for (ax_u32 i = 0; i < 8; ++i)
      coefficient[i] = data[i];
    coefficient[0] = 0;
    coefficient[1] &= 0xf0u;
    coefficient[7] &= 15u;
  } else {
    if (data[3] != 1 && data[3] != 255)
      return AX_E_TYPE;
    output->sign = data[3] == 1 ? 1 : -1;
    output->exponent = (ax_i32)u32(data + 4);
    for (ax_u32 i = 0; i < 8; ++i)
      coefficient[i] = data[i + 8];
    if (coefficient[7] & 0xf0u)
      return AX_E_TYPE;
  }
  ax_u32 nonzero = 0;
  for (ax_u32 i = 0; i < 15; ++i) {
    ax_u32 nibble = 14u - i;
    ax_u8 digit = (ax_u8)((coefficient[nibble / 2] >> ((nibble & 1u) * 4u)) & 15u);
    if (digit > 9)
      return AX_E_TYPE;
    output->digits[i] = digit;
    nonzero |= digit;
  }
  if (!nonzero) {
    output->sign = 0;
    output->exponent = 0;
  }
  return AX_OK;
}
static void integer(const ax_u8* data, struct ax_decimal* output) {
  ax_u8 magnitude[5];
  ax_u32 carry = data[7] >> 7;
  zero(output, sizeof(*output));
  output->sign = carry ? -1 : 1;
  for (ax_u32 i = 0; i < 5; ++i) {
    ax_u32 value = data[i + 3];
    if (output->sign < 0) {
      value = (value ^ 255u) + carry;
      carry = value >> 8;
    }
    magnitude[i] = (ax_u8)value;
  }
  for (ax_u32 bit = 40; bit--;) {
    carry = (magnitude[bit / 8] >> (bit & 7u)) & 1u;
    for (ax_u32 i = 15; i--;) {
      ax_u32 value = 2u * output->digits[i] + carry;
      carry = value >= 10;
      output->digits[i] = (ax_u8)(value - 10u * carry);
    }
  }
  ax_u32 first = 0;
  while (first < 15 && !output->digits[first])
    ++first;
  if (first == 15) {
    output->sign = 0;
    return;
  }
  output->exponent = 14 - (ax_i32)first;
  for (ax_u32 i = 0; i < 15; ++i)
    output->digits[i] = i + first < 15 ? output->digits[i + first] : 0;
}
static ax_status number(void* context, const struct ax_object_path* path,
                        struct ax_object_number* output) {
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  ax_u32 address;
  struct ax_object_info info;
  ax_status status = resolve(context, path, &address, &info);
  if (status)
    return status;
  ax_u32 bytes = info.kind == AX_VALUE_INTEGER    ? 8u
                 : info.kind == AX_VALUE_REAL     ? 16u
                 : info.kind == AX_OBJECT_COMPLEX ? 32u
                                                  : 0u;
  if (!bytes)
    return AX_E_TYPE;
  ax_u8 data[32];
  status = read_at(address, 0, data, bytes);
  if (status)
    return status;
  struct ax_object_number result;
  zero(&result, sizeof(result));
  result.size = sizeof(result);
  result.kind = info.kind;
  if (info.kind == AX_VALUE_INTEGER)
    integer(data, &result.real);
  else
    status = decimal(data, 0, &result.real);
  if (!status && info.kind == AX_OBJECT_COMPLEX)
    status = decimal(data + 16, 0, &result.imaginary);
  if (!status)
    *output = result;
  return status;
}
static ax_status matrix_number(void* context, const struct ax_object_path* path, ax_u32 row,
                               ax_u32 column, struct ax_object_number* output) {
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  ax_u32 address;
  struct ax_object_info info;
  ax_status status = resolve(context, path, &address, &info);
  if (status)
    return status;
  if (info.kind != AX_OBJECT_MATRIX)
    return AX_E_TYPE;
  status = shape(address, &info);
  if (status)
    return status;
  if (row >= info.rows || column >= info.columns)
    return AX_E_RANGE;
  ax_u8 data[16];
  status = read_at(address, 1, data, 1);
  if (status)
    return status;
  ax_u32 stride = data[0] & 16u ? 16u : 8u;
  if (info.count > (0xffffffffu - 16u) / stride)
    return AX_E_FIRMWARE;
  status = read_at(address, 16u + (row * info.columns + column) * stride, data, stride);
  if (status)
    return status;
  struct ax_object_number result;
  zero(&result, sizeof(result));
  result.size = sizeof(result);
  result.kind = stride == 16 ? AX_OBJECT_COMPLEX : AX_VALUE_REAL;
  status = decimal(data, 1, &result.real);
  if (!status && stride == 16)
    status = decimal(data + 8, 1, &result.imaginary);
  if (!status)
    *output = result;
  return status;
}
static ax_status string(void* context, const struct ax_object_path* path, ax_u32 first,
                        ax_u16* output, ax_u32 capacity, ax_u32* copied) {
  if (!copied || (capacity && !output))
    return AX_E_ARGUMENT;
  ax_u32 address;
  struct ax_object_info info;
  ax_status status = resolve(context, path, &address, &info);
  if (status)
    return status;
  if (info.kind != AX_VALUE_STRING)
    return AX_E_TYPE;
  status = shape(address, &info);
  if (status)
    return status;
  if (first > info.count)
    return AX_E_RANGE;
  ax_u8 end[2];
  status = read_at(address, 6u + info.count * 2u, end, 2);
  if (status)
    return status;
  if (u16(end))
    return AX_E_FIRMWARE;
  ax_u32 count = info.count - first;
  if (count > capacity)
    count = capacity;
  if (count)
    status = read_at(address, 6u + first * 2u, output, count * 2u);
  if (!status)
    *copied = count;
  return status;
}
static const struct ax_objects_api objects = {sizeof(objects), root,          inspect,
                                              number,          matrix_number, string};
ax_status ax_objects_query(void* context, struct ax_service* result) {
  ax_status status = foreground(context);
  if (status)
    return status;
  if (!result || result->size < sizeof(*result))
    return AX_E_ARGUMENT;
  *result = (struct ax_service){sizeof(*result),
                                AX_SERVICE_ORIGINAL_OBJECTS,
                                AX_OBJECTS_VERSION,
                                AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD,
                                sizeof(objects),
                                &objects,
                                context};
  return AX_OK;
}
#endif
