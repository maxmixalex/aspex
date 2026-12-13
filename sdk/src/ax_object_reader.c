#include "ax_object_reader.h"
#include "aspex_object_encoding.h"

struct node {
  struct ax_object_info info;
  ax_u32 offset, bytes, stride;
};
static ax_status failed(struct ax_object_reader* reader, ax_status status) {
  if (!reader->error)
    reader->error = status;
  return reader->error;
}
static ax_status current(struct ax_object_reader* reader) {
  if (!reader || !reader->api || reader->backing.file <= 0)
    return AX_E_HANDLE;
  if (reader->error)
    return reader->error;
  ax_i32 bytes = reader->api->file_size(reader->api->context, reader->backing.file);
  return bytes < 0                                ? failed(reader, bytes)
         : (ax_u32)bytes == reader->backing.bytes ? AX_OK
                                                  : failed(reader, AX_E_DIRTY);
}
static ax_status read_bytes(struct ax_object_reader* reader, ax_u32 offset, void* output,
                            ax_u32 bytes) {
  if (offset > reader->backing.bytes || bytes > reader->backing.bytes - offset)
    return failed(reader, AX_E_FIRMWARE);
  ax_u8* out = output;
  while (bytes) {
    if (offset < reader->cache_offset || offset - reader->cache_offset >= reader->cache_bytes) {
      const struct ax_api* api = reader->api;
      ax_u32 count = reader->backing.bytes - offset;
      if (count > sizeof(reader->cache))
        count = sizeof(reader->cache);
      ax_i32 status =
          api->file_seek(api->context, reader->backing.file, (ax_i32)offset, AX_SEEK_SET);
      if (status < 0 || (ax_u32)status != offset)
        return failed(reader, status < 0 ? status : AX_E_IO);
      status = api->file_read(api->context, reader->backing.file, reader->cache, count);
      if (status < 0 || (ax_u32)status != count)
        return failed(reader, status < 0 ? status : AX_E_IO);
      reader->cache_offset = offset;
      reader->cache_bytes = count;
    }
    ax_u32 first = offset - reader->cache_offset;
    ax_u32 count = reader->cache_bytes - first;
    if (count > bytes)
      count = bytes;
    for (ax_u32 i = 0; i < count; ++i)
      out[i] = reader->cache[first + i];
    out += count;
    offset += count;
    bytes -= count;
  }
  return AX_OK;
}
static ax_status node_at(struct ax_object_reader* reader, ax_u32 offset, struct node* node) {
  ax_u8 header[16];
  ax_status status = read_bytes(reader, offset, header, 4);
  if (status)
    return status;
  *node = (struct node){.info = {.size = sizeof(node->info), .kind = header[0]}, .offset = offset};
  switch (node->info.kind) {
  case AX_VALUE_REAL:
    node->bytes = 16;
    break;
  case AX_VALUE_INTEGER:
    node->bytes = 8;
    break;
  case AX_OBJECT_COMPLEX:
    node->bytes = 32;
    break;
  case AX_VALUE_STRING:
  case AX_OBJECT_LIST:
    status = read_bytes(reader, offset, header, 8);
    if (status)
      return status;
    node->info.count = ax_object_encoding_u16(header + 4);
    node->bytes = 8u + node->info.count * (node->info.kind == AX_OBJECT_LIST ? 4u : 2u);
    break;
  case AX_OBJECT_MATRIX:
    status = read_bytes(reader, offset, header, sizeof(header));
    if (status)
      return status;
    node->info.rows = ax_object_encoding_u32(header + 8);
    node->info.columns = ax_object_encoding_u32(header + 12);
    node->stride = header[1] & 16u ? 16u : 8u;
    if (node->info.columns && node->info.rows > 0xffffffffu / node->info.columns)
      return failed(reader, AX_E_FIRMWARE);
    node->info.count = node->info.rows * node->info.columns;
    if (node->info.count > (0x7fffffffu - 16u) / node->stride)
      return failed(reader, AX_E_FIRMWARE);
    node->bytes = 16u + node->info.count * node->stride;
    break;
  default:
    return failed(reader, AX_E_TYPE);
  }
  if (node->bytes > reader->backing.bytes - offset)
    return failed(reader, AX_E_FIRMWARE);
  if (node->info.kind == AX_VALUE_STRING) {
    status = read_bytes(reader, offset + node->bytes - 2u, header, 2);
    if (!status && ax_object_encoding_u16(header))
      status = failed(reader, AX_E_FIRMWARE);
  }
  return status;
}
/* The wire stores children last-to-first. The bounded counter stack describes
 * serialized subtrees, never the stale pointer array in their headers. */
static ax_status skip_tree(struct ax_object_reader* reader, ax_u32* offset, ax_u32 depth,
                           ax_u32* visited) {
  ax_u32 remaining[AX_OBJECT_READER_MAX_DEPTH + 1u] = {1};
  ax_u32 level = 0;
  for (;;) {
    if (!remaining[level]) {
      if (!level)
        return AX_OK;
      --level;
      continue;
    }
    --remaining[level];
    if (*visited == reader->limits.max_nodes)
      return failed(reader, AX_E_RANGE);
    ++*visited;
    struct node node;
    ax_status status = node_at(reader, *offset, &node);
    if (status)
      return status;
    *offset += node.bytes;
    if (node.info.kind == AX_OBJECT_LIST && node.info.count) {
      if (level + depth == reader->limits.max_depth)
        return failed(reader, AX_E_RANGE);
      remaining[++level] = node.info.count;
    }
  }
}
static ax_status locate(struct ax_object_reader* reader, const struct ax_object_path* path,
                        struct node* node) {
  ax_status status = current(reader);
  if (status)
    return status;
  if (!path || path->root != reader->backing.root || (path->depth && !path->indices))
    return AX_E_ARGUMENT;
  if (path->depth > reader->limits.max_depth)
    return AX_E_RANGE;
  ax_u32 offset = 0, visited = 0;
  for (ax_u32 depth = 0;; ++depth) {
    if (visited++ == reader->limits.max_nodes)
      return failed(reader, AX_E_RANGE);
    status = node_at(reader, offset, node);
    if (status || depth == path->depth)
      return status;
    if (node->info.kind != AX_OBJECT_LIST)
      return AX_E_TYPE;
    if (path->indices[depth] >= node->info.count)
      return AX_E_RANGE;
    ax_u32 skip = node->info.count - 1u - path->indices[depth];
    offset += node->bytes;
    while (skip--) {
      status = skip_tree(reader, &offset, depth + 1u, &visited);
      if (status)
        return status;
    }
  }
}
ax_status ax_object_reader_close(struct ax_object_reader* reader) {
  if (!reader || !reader->api || reader->backing.file <= 0)
    return AX_E_HANDLE;
  ax_status status = reader->api->file_close(reader->api->context, reader->backing.file);
  *reader = (struct ax_object_reader){0};
  return status;
}
ax_status ax_object_reader_open(struct ax_object_reader* reader, const struct ax_api* api,
                                ax_u32 root, const struct ax_object_reader_limits* limits) {
  if (!reader || !api || !limits || root < AX_OBJECT_ROOT_LIST || root >= AX_OBJECT_ROOT_ANS ||
      !limits->max_bytes || limits->max_bytes > 0x7fffffffu || !limits->max_nodes ||
      !limits->max_depth || limits->max_depth > AX_OBJECT_READER_MAX_DEPTH)
    return AX_E_ARGUMENT;
  if (reader->api || reader->backing.file)
    return AX_E_BUSY;
  const ax_u32 capabilities = AX_CAP_APP_FILES | AX_CAP_FILE_SEEK | AX_CAP_SYSTEM_SERVICES;
  if (api->magic != AX_API_MAGIC || api->major != AX_ABI_MAJOR || api->minor < 8 ||
      api->size < AX_API_V1_8_BYTES || (api->capabilities & capabilities) != capabilities ||
      !api->file_read || !api->file_seek || !api->file_size || !api->file_close)
    return AX_E_ABI;
  struct ax_service service = {.size = sizeof(service)};
  ax_status status =
      aspex_query_service(api, AX_SERVICE_ORIGINAL_OBJECTS, AX_OBJECTS_BACKING_VERSION, &service);
  if (status)
    return status;
  if (service.size < sizeof(service) || service.id != AX_SERVICE_ORIGINAL_OBJECTS ||
      service.version != AX_OBJECTS_BACKING_VERSION || !(service.flags & AX_SERVICE_UI_THREAD) ||
      (service.flags & ~(AX_SERVICE_UI_THREAD | AX_SERVICE_EXPERIMENTAL)) || !service.context ||
      service.context != api->context || !service.table ||
      service.table_bytes < sizeof(struct ax_objects_api_v2))
    return AX_E_ABI;
  const struct ax_objects_api_v2* objects = service.table;
  if (objects->copy.size < sizeof(objects->copy) || !objects->open_backing)
    return AX_E_ABI;
  struct ax_object_backing backing = {.size = sizeof(backing)};
  status = objects->open_backing(service.context, root, &backing);
  if (status)
    return status;
  if (backing.file <= 0)
    return AX_E_ABI;
  *reader = (struct ax_object_reader){.api = api, .backing = backing, .limits = *limits};
  if (backing.size < sizeof(backing) || backing.format != AX_OBJECT_BACKING_REV19148 ||
      backing.root != root || backing.bytes < 8)
    status = AX_E_ABI;
  else if (backing.bytes > limits->max_bytes)
    status = AX_E_RANGE;
  else {
    ax_u32 offset = 0, visited = 0;
    struct node root_node;
    status = current(reader);
    if (!status)
      status = node_at(reader, 0, &root_node);
    if (!status && root_node.info.kind != AX_OBJECT_LIST)
      status = AX_E_FIRMWARE;
    if (!status)
      status = skip_tree(reader, &offset, 0, &visited);
    if (!status && offset != backing.bytes)
      status = AX_E_FIRMWARE;
    if (!status)
      status = current(reader);
  }
  if (status) {
    ax_status closed = ax_object_reader_close(reader);
    return closed ? closed : status;
  }
  return AX_OK;
}
ax_status ax_object_reader_inspect(struct ax_object_reader* reader,
                                   const struct ax_object_path* path,
                                   struct ax_object_info* output) {
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  struct node node;
  ax_status status = locate(reader, path, &node);
  if (!status)
    status = current(reader);
  if (!status)
    *output = node.info;
  return status;
}
ax_status ax_object_reader_number(struct ax_object_reader* reader,
                                  const struct ax_object_path* path,
                                  struct ax_object_number* output) {
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  struct node node;
  ax_status status = locate(reader, path, &node);
  if (status)
    return status;
  if (node.info.kind != AX_VALUE_REAL && node.info.kind != AX_VALUE_INTEGER &&
      node.info.kind != AX_OBJECT_COMPLEX)
    return AX_E_TYPE;
  ax_u8 data[32];
  status = read_bytes(reader, node.offset, data, node.bytes);
  struct ax_object_number result = {.size = sizeof(result), .kind = node.info.kind};
  if (!status) {
    if (node.info.kind == AX_VALUE_INTEGER)
      ax_object_decode_integer(data, &result.real);
    else
      status = ax_object_decode_decimal(data, 0, &result.real);
    if (status)
      status = failed(reader, status);
  }
  if (!status && node.info.kind == AX_OBJECT_COMPLEX) {
    status = ax_object_decode_decimal(data + 16, 0, &result.imaginary);
    if (status)
      status = failed(reader, status);
  }
  if (!status)
    status = current(reader);
  if (!status)
    *output = result;
  return status;
}
ax_status ax_object_reader_matrix_number(struct ax_object_reader* reader,
                                         const struct ax_object_path* path, ax_u32 row,
                                         ax_u32 column, struct ax_object_number* output) {
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  struct node node;
  ax_status status = locate(reader, path, &node);
  if (status)
    return status;
  if (node.info.kind != AX_OBJECT_MATRIX)
    return AX_E_TYPE;
  if (row >= node.info.rows || column >= node.info.columns)
    return AX_E_RANGE;
  ax_u8 data[16];
  status = read_bytes(reader, node.offset + 16u + (row * node.info.columns + column) * node.stride,
                      data, node.stride);
  struct ax_object_number result = {.size = sizeof(result),
                                    .kind = node.stride == 16 ? AX_OBJECT_COMPLEX : AX_VALUE_REAL};
  if (!status) {
    status = ax_object_decode_decimal(data, 1, &result.real);
    if (status)
      status = failed(reader, status);
  }
  if (!status && node.stride == 16) {
    status = ax_object_decode_decimal(data + 8, 1, &result.imaginary);
    if (status)
      status = failed(reader, status);
  }
  if (!status)
    status = current(reader);
  if (!status)
    *output = result;
  return status;
}
ax_status ax_object_reader_string(struct ax_object_reader* reader,
                                  const struct ax_object_path* path, ax_u32 first, ax_u16* output,
                                  ax_u32 capacity, ax_u32* copied) {
  if (!copied || (capacity && !output) || capacity > AX_OBJECT_READER_STRING_UNITS)
    return AX_E_ARGUMENT;
  struct node node;
  ax_status status = locate(reader, path, &node);
  if (status)
    return status;
  if (node.info.kind != AX_VALUE_STRING)
    return AX_E_TYPE;
  if (first > node.info.count)
    return AX_E_RANGE;
  ax_u32 count = node.info.count - first;
  if (count > capacity)
    count = capacity;
  ax_u8 data[2u * AX_OBJECT_READER_STRING_UNITS];
  status = read_bytes(reader, node.offset + 6u + first * 2u, data, count * 2u);
  if (!status)
    status = current(reader);
  if (!status) {
    for (ax_u32 i = 0; i < count; ++i)
      output[i] = (ax_u16)ax_object_encoding_u16(data + i * 2u);
    *copied = count;
  }
  return status;
}
