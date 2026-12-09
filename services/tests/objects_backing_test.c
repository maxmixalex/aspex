#include "objects.h"
#include "ax_transfer.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

static struct ax_service_scope owner;
static ax_u32 roots[AX_OBJECT_ROOT_COUNT], header = 0x00010306u;
static ax_u32 allocated, released, opened, closed, io_reads, io_writes, syncs;
static ax_u32 length = 68, position, mutate, live;
static int fail_allocate, fail_open, fail_size, fail_close, host_owned;
static ax_status storage_error;
static ax_u8 data[128];
static ax_u16 actual_name[32];

static ax_status root_address(ax_u32 ordinal, ax_u32* address) {
  assert(ordinal < AX_OBJECT_ROOT_COUNT);
  *address = roots[ordinal];
  return AX_OK;
}
static ax_status read_header(ax_u32 address, void* output, ax_u32 count) {
  if (address != 0x1000 || count != 4)
    return AX_E_FIRMWARE;
  for (ax_u32 i = 0; i < 4; ++i)
    ((ax_u8*)output)[i] = (ax_u8)(header >> (8u * i));
  return AX_OK;
}
const struct ax_object_backend ax_stock_objects = {root_address, read_header};
ax_status ax_storage_status(void* context, struct ax_storage_status* output) {
  assert(context == &owner);
  *output = (struct ax_storage_status){.host_owned = (ax_u32)host_owned};
  return storage_error;
}
static void* allocate(ax_u32 bytes) {
  if (fail_allocate)
    return NULL;
  struct expected_owner {
    struct ax_scope_file file;
    struct ax_object_identity identity;
  };
  assert(bytes == sizeof(struct expected_owner));
  void* result = malloc(bytes);
  assert(result);
  ++allocated;
  return result;
}
static void release(void* pointer) {
  assert(pointer && released < allocated);
  ++released;
  free(pointer);
}
static ax_i32 open_file(const ax_u16* name, const char* mode) {
  assert(!strcmp(mode, "r") && !live);
  for (ax_u32 i = 0;; ++i) {
    assert(i < sizeof(actual_name) / sizeof(actual_name[0]));
    actual_name[i] = name[i];
    if (!name[i])
      break;
  }
  if (fail_open)
    return -1;
  ++opened;
  live = 1;
  position = 0;
  if (mutate == 1)
    roots[56] += 4;
  return 7;
}
static ax_i32 read_file(ax_i32 handle, void* output, ax_u32 bytes) {
  assert(handle == 7 && live);
  ++io_reads;
  if (bytes > length - position)
    bytes = length - position;
  assert(bytes <= sizeof(data) - position);
  for (ax_u32 i = 0; i < bytes; ++i)
    ((ax_u8*)output)[i] = data[position + i];
  position += bytes;
  if (mutate == 2)
    header ^= 0x200u;
  return (ax_i32)bytes;
}
static ax_i32 write_file(ax_i32 handle, const void* input, ax_u32 bytes) {
  (void)handle;
  (void)input;
  (void)bytes;
  ++io_writes;
  return -1;
}
static ax_i32 close_file(ax_i32 handle) {
  assert(handle == 7 && live);
  ++closed;
  live = 0;
  return fail_close ? -1 : 0;
}
static ax_i32 seek_file(ax_i32 handle, ax_i32 offset, ax_u32 origin) {
  assert(handle == 7 && live && origin == AX_SEEK_SET && offset >= 0 && (ax_u32)offset <= length);
  position = (ax_u32)offset;
  if (mutate == 3)
    header ^= 0x10000u;
  return 0;
}
static ax_i32 size_file(ax_i32 handle) {
  assert(handle == 7 && live);
  if (mutate == 4)
    header ^= 0x10000u;
  return fail_size ? -1 : (ax_i32)length;
}
static ax_i32 sync_file(void) {
  ++syncs;
  return 0;
}
static const struct ax_resource_backend backend = {allocate,   release,    open_file, read_file,
                                                   write_file, close_file, NULL,      NULL,
                                                   sync_file,  seek_file,  size_file};
static const struct ax_objects_api_v2* begin(void) {
  assert(!live && allocated == released);
  fail_allocate = fail_open = fail_size = fail_close = host_owned = 0;
  storage_error = AX_OK;
  mutate = 0;
  header = 0x00010306u;
  roots[56] = 0x1000;
  length = 68;
  ax_resource_scope_begin(&owner, 42, &backend);
  struct ax_service one = {.size = sizeof(one)}, two = {.size = sizeof(two)};
  assert(ax_objects_query(&owner, &one) == AX_OK);
  assert(ax_objects_backing_query(&owner, &two) == AX_OK);
  assert(one.version == 1 && one.table_bytes == sizeof(struct ax_objects_api));
  assert(two.version == 2 && two.table_bytes == sizeof(struct ax_objects_api_v2));
  assert(!memcmp(one.table, two.table, sizeof(struct ax_objects_api)));
  return two.table;
}
static struct ax_object_backing open_backing(const struct ax_objects_api_v2* api) {
  struct ax_object_backing result = {.size = sizeof(result)};
  ax_u32 before = header;
  assert(api->open_backing(&owner, 56, &result) == AX_OK);
  assert(result.root == 56 && result.format == AX_OBJECT_BACKING_REV19148 && result.bytes == 68);
  assert(result.file > 0 && owner.files && owner.files->token == result.file);
  assert(header == before && roots[56] == 0x1000);
  static const char expected[] = "A:/L9.hplist";
  for (ax_u32 i = 0; i < sizeof(expected); ++i)
    assert(actual_name[i] == (ax_u8)expected[i]);
  return result;
}
int main(void) {
  for (ax_u32 i = 0; i < sizeof(data); ++i)
    data[i] = (ax_u8)i;
  const struct ax_objects_api_v2* api = begin();
  struct ax_object_backing b = open_backing(api);
  ax_u8 buffer[128];
  owner.child_scopes = 1;
  assert(ax_app_file_read(&owner, b.file, buffer, 4) == AX_E_BUSY && !io_reads);
  assert(ax_app_file_seek(&owner, b.file, 1, AX_SEEK_SET) == AX_E_BUSY);
  assert(ax_app_file_size(&owner, b.file) == AX_E_BUSY);
  owner.child_scopes = 0;
  assert(ax_app_file_write(&owner, b.file, data, 10) == AX_E_HANDLE && !io_writes);
  assert(ax_app_file_size(&owner, b.file) == 68);
  assert(ax_app_file_read(&owner, b.file, buffer, 13) == 13 && !memcmp(buffer, data, 13));
  assert(ax_app_file_seek(&owner, b.file, -8, AX_SEEK_END) == 60);
  assert(ax_app_file_read(&owner, b.file, buffer, 32) == 8 && !memcmp(buffer, data + 60, 8));
  assert(ax_app_file_close(&owner, b.file) == AX_OK && !owner.files && !syncs);
  assert(ax_app_file_close(&owner, b.file) == AX_E_HANDLE);
  assert(ax_services_end(&owner) == AX_OK);
  for (ax_u32 ordinal = AX_OBJECT_ROOT_LIST; ordinal < AX_OBJECT_ROOT_ANS; ++ordinal) {
    api = begin();
    roots[ordinal] = 0x1000;
    b = (struct ax_object_backing){.size = sizeof(b)};
    assert(api->open_backing(&owner, ordinal, &b) == AX_OK && b.root == ordinal);
    char expected[] = "A:/L0.hplist";
    expected[4] = (char)('0' + ordinal - AX_OBJECT_ROOT_LIST);
    for (ax_u32 i = 0; i < sizeof(expected); ++i)
      assert(actual_name[i] == (ax_u8)expected[i]);
    assert(ax_app_file_close(&owner, b.file) == AX_OK);
    assert(ax_services_end(&owner) == AX_OK && allocated == released);
  }
  api = begin();
  for (ax_u32 ordinal = 0; ordinal <= AX_OBJECT_ROOT_COUNT; ++ordinal) {
    if (ordinal >= AX_OBJECT_ROOT_LIST && ordinal < AX_OBJECT_ROOT_ANS)
      continue;
    struct ax_object_backing unchanged = {sizeof(unchanged), 909, 909, 909, 909};
    b = unchanged;
    ax_u32 before = opened;
    assert(api->open_backing(&owner, ordinal, &b) == AX_E_ARGUMENT);
    assert(!memcmp(&b, &unchanged, sizeof(b)) && opened == before && !owner.files);
  }
  assert(ax_services_end(&owner) == AX_OK);
  for (ax_u32 fault = 0; fault < 8; ++fault) {
    api = begin();
    b = open_backing(api);
    if (fault == 0)
      roots[56] += 4;
    else if (fault == 1)
      header &= ~0x200u;
    else if (fault == 2)
      length += 4;
    else if (fault == 3)
      mutate = 2;
    else if (fault == 4)
      mutate = 3;
    else if (fault == 5)
      mutate = 4;
    else if (fault == 6)
      header ^= 0x10000u;
    else
      fail_size = 1;
    ax_i32 status = fault == 4 ? ax_app_file_seek(&owner, b.file, 1, AX_SEEK_SET)
                               : ax_app_file_read(&owner, b.file, buffer, 4);
    assert(status == (fault == 7 ? AX_E_IO : AX_E_DIRTY));
    roots[56] = 0x1000;
    header = 0x00010306u;
    length = 68;
    mutate = 0;
    fail_size = 0;
    assert(ax_app_file_read(&owner, b.file, NULL, 0) == status);
    assert(ax_app_file_size(&owner, b.file) == status);
    assert(ax_services_end(&owner) == AX_OK && !owner.files && !live);
  }
  for (ax_u32 fault = 0; fault < 9; ++fault) {
    api = begin();
    struct ax_object_backing unchanged = {sizeof(unchanged), 909, 909, 909, 909};
    b = unchanged;
    ax_status expected = AX_E_UNAVAILABLE;
    if (fault == 0)
      header &= ~0x200u;
    else if (fault == 1) {
      roots[56] = 0;
      expected = AX_E_NOT_FOUND;
    } else if (fault == 2)
      header = 0x00010300u;
    else if (fault == 3) {
      fail_allocate = 1;
      expected = AX_E_RESOURCE;
    } else if (fault == 4) {
      fail_open = 1;
      expected = AX_E_IO;
    } else if (fault == 5) {
      fail_size = 1;
      expected = AX_E_IO;
    } else if (fault == 6) {
      mutate = 1;
      expected = AX_E_DIRTY;
    } else if (fault == 7) {
      owner.path_volume = &owner;
      host_owned = 1;
      expected = AX_E_BUSY;
    } else {
      owner.child_scopes = 1;
      expected = AX_E_BUSY;
    }
    assert(api->open_backing(&owner, 56, &b) == expected && !memcmp(&b, &unchanged, sizeof(b)));
    assert(!owner.files && !live && allocated == released);
    owner.path_volume = NULL;
    owner.child_scopes = 0;
    assert(ax_services_end(&owner) == AX_OK);
  }
  api = begin();
  b = open_backing(api);
  fail_close = 1;
  assert(ax_app_file_close(&owner, b.file) == AX_E_IO && !owner.files && !live);
  assert(ax_app_file_close(&owner, b.file) == AX_E_HANDLE && allocated == released);
  assert(ax_services_end(&owner) == AX_OK);
  api = begin();
  fail_size = fail_close = 1;
  b.size = sizeof(b);
  assert(api->open_backing(&owner, 56, &b) == AX_E_IO && owner.cleanup_error == AX_E_IO);
  assert(!owner.files && !live && ax_services_end(&owner) == AX_E_IO);
  assert(allocated == released && opened == closed && io_reads && !io_writes && !syncs);
  return 0;
}
