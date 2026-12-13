/* Execute the actual optional producer logic with only original ABI calls
 * replaced. The real wire codecs and maintenance validator remain linked. */
#include <assert.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define ASPEX_STOCK_PROFILE_H
#define AX_STOCK(role) (mock_##role)
static uint8_t mock_FUNCTION_DEFAULTS[400];
static int mock_FILE_OPEN(const uint16_t*, const char*);
static int mock_FILE_READ(int, void*, uint32_t);
static int mock_FILE_CLOSE(int);
static int mock_FILE_FIND_NEXT(int, void*);
static uint64_t mock_RAW_DIRECTORY_SLOT(int, uint32_t, void*);
static _Noreturn void test_uncertain(int32_t);
#include "producer-under-test.c"
#include "archive_tree.h"
static uint8_t handles[8][44];
static uint32_t cwd, lease, cursors[8], file_offset, opens, closes, fault, empty_reads;
static struct ax_msc_archive_begin begin_data;
static struct ax_archive_tree_writer validator;
static struct ax_diagnostic_context transport_data;
static jmp_buf failed;
static FILE* output;
static void put(uint8_t* p, uint32_t n) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(n >> (i * 8));
}
static void raw(uint32_t cluster, uint32_t index, uint8_t* p) {
  clear(p, 32);
  const char* name = 0;
  uint32_t first = 0, bytes = 0, attribute = 0;
  if (!cluster && index == 0) {
    name = "RECYCLER   ";
    first = 111;
    attribute = 0x17;
  } else if (!cluster && index == 1) {
    name = "EMPTY      ";
    first = 115;
    attribute = 0x10;
  } else if (!cluster && index == 2) {
    name = "ASPEXUSBDAT";
    first = 200;
    bytes = begin_data.backing_bytes;
    attribute = 0x20;
  } else if (cluster && index < 2) {
    name = index ? "..         " : ".          ";
    first = index ? (cluster == 112 ? 111 : 0) : cluster;
    attribute = 0x10;
  } else if (cluster == 111 && index == 2) {
    name = "CHILD      ";
    first = 112;
    attribute = 0x10;
  } else if (cluster == 112 && index == 2) {
    name = "KEEP    DAT";
    first = 113;
    bytes = 37;
    attribute = 7;
  } else if (cluster == 115 && index >= 2 && index < 95) {
    p[0] = 0xe5;
    return;
  }
  if (!name)
    return;
  tree_copy(p, name, 11);
  p[11] = (uint8_t)attribute;
  p[26] = (uint8_t)first;
  p[27] = (uint8_t)(first >> 8);
  put(p + 28, bytes);
}
static uint32_t token(uint32_t cluster, uint32_t index) {
  return 4 * cluster + index + 1;
}
static void observed(uint32_t cluster, uint32_t index, struct original_entry* e) {
  uint8_t p[32];
  raw(cluster, index, p);
  clear(e, sizeof *e);
  e->attributes = p[11];
  e->size = tree_word(p + 28);
  e->next = index + 1;
  uint32_t at = 0;
  for (uint32_t i = 0; i < 8 && p[i] != ' '; ++i)
    e->alias[at++] = p[i];
  if (p[8] != ' ') {
    e->alias[at++] = '.';
    for (uint32_t i = 8; i < 11 && p[i] != ' '; ++i)
      e->alias[at++] = p[i];
  }
  e->location[0] = token(cluster, index);
  e->location[1] = 17;
}
static int available(void) {
  for (int i = 2; i < 8; ++i)
    if (!handles[i][0])
      return i;
  return -1;
}
static int ax_uninstall_findfirst(void* entry, const char* pattern) {
  assert(lease == 1 && !strcmp(pattern, "*.*"));
  int fd = available();
  assert(fd >= 2);
  clear(handles[fd], 44);
  handles[fd][0] = 1;
  handles[fd][2] = 0x11;
  put(handles[fd] + 4, cwd);
  put(handles[fd] + 12, cwd);
  cursors[fd] = cwd ? 2 : 0;
  observed(cwd, cursors[fd]++, entry);
  return fd;
}
static int mock_FILE_FIND_NEXT(int fd, void* entry) {
  assert(lease == 1 && fd >= 2 && fd < 8 && handles[fd][0] && handles[fd][2] == 0x11);
  if (fault == 4)
    return -1;
  uint32_t cluster = tree_word(handles[fd] + 4), index = cursors[fd]++;
  uint8_t p[32];
  raw(cluster, index, p);
  if (!p[0])
    return (int32_t)AX_ARCHIVE_V2_DIRECTORY_END;
  observed(cluster, index, entry);
  return 0;
}
static uint64_t mock_RAW_DIRECTORY_SLOT(int fd, uint32_t index, void* output_data) {
  assert(lease == 1 && fd >= 2 && fd < 8 && handles[fd][0] && handles[fd][2] == 0x11);
  uint32_t cluster = tree_word(handles[fd] + 4);
  raw(cluster, index, output_data);
  put(handles[fd] + 8, (index + 1) * 32);
  put(handles[fd] + 20, (index + 1) * 32);
  handles[fd][24] = (uint8_t)(index / 16);
  return (uint64_t)17 << 32 | token(cluster, index);
}
static int mock_FILE_OPEN(const uint16_t* name, const char* mode) {
  assert(lease == 1 && cwd == 112 && !strcmp(mode, "r"));
  static const uint16_t expected[] = {'K', 'E', 'E', 'P', '.', 'D', 'A', 'T', 0};
  assert(equal(name, expected, sizeof expected));
  int fd = available();
  assert(fd >= 2);
  ++opens;
  file_offset = 0;
  clear(handles[fd], 44);
  handles[fd][0] = 1;
  handles[fd][2] = 1;
  put(handles[fd] + 4, 113);
  put(handles[fd] + 12, 113);
  put(handles[fd] + 28, token(112, 1));
  put(handles[fd] + 32, 17);
  put(handles[fd] + 40, 37);
  return fd;
}
static int mock_FILE_READ(int fd, void* data, uint32_t count) {
  assert(lease == 1 && cwd == 0 && handles[fd][0] && handles[fd][2] == 1);
  if (fault == 1)
    handles[7][0] = 1;
  uint32_t n = 37 - file_offset;
  if (n > count)
    n = count;
  for (uint32_t i = 0; i < n; ++i)
    ((uint8_t*)data)[i] = (uint8_t)((file_offset + i) * 7u);
  file_offset += n;
  put(handles[fd] + 8, file_offset);
  put(handles[fd] + 20, file_offset);
  return (int)n;
}
static int mock_FILE_CLOSE(int fd) {
  assert(lease == 1 && cwd == 0 && fd >= 2 && fd < 8 && handles[fd][0]);
  ++closes;
  if (fault == 2 && handles[fd][2] == 1)
    return -1;
  handles[fd][0] = 0;
  return 0;
}
int32_t ax_archive_directory_capture_locked(const char* path, uint32_t cluster, uint32_t parent,
                                            struct ax_archive_directory_snapshot* s) {
  assert(lease == 1);
  assert((!cluster && !parent && !strcmp(path, "A:/")) ||
         (cluster == 111 && !parent && !strcmp(path, "A:/RECYCLER")) ||
         (cluster == 112 && parent == 111 && !strcmp(path, "A:/RECYCLER/CHILD")));
  if (fault == 3 && opens && !cluster)
    return -1;
  cwd = cluster;
  clear(handles[0], 44);
  handles[0][0] = 1;
  put(handles[0] + 4, cluster);
  *s = (struct ax_archive_directory_snapshot){0};
  s->phase = 4;
  s->revision = AX_TARGET_REVISION;
  s->thread = s->fs_owner = 0xa3c4;
  s->first_cluster = cluster;
  s->parent_cluster = parent;
  tree_copy(s->handle, handles[0], 44);
  if (cluster)
    for (uint32_t i = 0; i < 2; ++i) {
      s->dots[i].index = i;
      s->dots[i].role = AX_ARCHIVE_V2_SFN;
      s->dots[i].token_low = token(cluster, i);
      s->dots[i].token_high = 17;
      raw(cluster, i, s->dots[i].raw);
    }
  return 0;
}
int32_t ax_archive_directory_state_locked(struct ax_archive_directory_state* s) {
  assert(lease == 1);
  *s = (struct ax_archive_directory_state){0};
  s->table = AX_ARCHIVE_BINDING_TABLE;
  s->count = 8;
  s->fs.thread = s->fs.fs_owner = 0xa3c4;
  tree_copy(s->handles, handles, sizeof handles);
  return 0;
}
int32_t ax_archive_directory_native_cwd(const char* path) {
  assert(lease == 1);
  if (!strcmp(path, "A:/"))
    cwd = 0;
  else if (!strcmp(path, "A:/RECYCLER"))
    cwd = 111;
  else if (!strcmp(path, "A:/RECYCLER/CHILD"))
    cwd = 112;
  else {
    assert(!strcmp(path, "A:/EMPTY"));
    cwd = 115;
  }
  clear(handles[0], 44);
  handles[0][0] = 1;
  handles[0][2] = cwd ? 0x13 : 0;
  put(handles[0] + 4, cwd);
  return 0;
}
int32_t ax_archive_cache_geometry_locked(const struct ax_archive_directory_state* scope,
                                         struct ax_archive_cache_geometry* geometry) {
  assert(lease == 1 && equal(scope->handles, handles, sizeof handles));
  *geometry = (struct ax_archive_cache_geometry){AX_TARGET_REVISION, 512, 8, 65536, 16, 16};
  return 0;
}
int32_t ax_archive_cache_storage_locked(const struct ax_archive_directory_state* scope,
                                        const void* data, uint32_t count) {
  assert(lease == 1 && equal(scope->handles, handles, sizeof handles) && data && count);
  return 0;
}
int32_t ax_archive_cache_next_locked(struct ax_archive_cache_owner* owner,
                                     const struct ax_archive_directory_state* scope,
                                     uint32_t cluster, uint32_t* next) {
  assert(lease == 1 && equal(scope->handles, handles, sizeof handles) && !owner->live);
  assert(cluster == 111 || cluster == 112 || cluster == 115 || cluster == 173);
  *next = cluster == 115 ? 173 : AX_ARCHIVE_EMPTY_EOF;
  owner->attempted = owner->release_attempted = 1;
  return 0;
}
int32_t ax_archive_cache_slot_locked(struct ax_archive_cache_owner* owner,
                                     const struct ax_archive_directory_state* scope,
                                     uint32_t cluster, uint32_t local, uint32_t index,
                                     struct ax_archive_v2_slot* slot) {
  assert(lease == 1 && equal(scope->handles, handles, sizeof handles) && !owner->live);
  assert(cluster == cwd && local == index);
  if (fault == 6 && cwd == 115) {
    owner->live = owner->poisoned = 1;
    return -1;
  }
  *slot = (struct ax_archive_v2_slot){0};
  slot->index = index;
  slot->role = AX_ARCHIVE_V2_SFN;
  slot->token_low = token(cluster, index);
  slot->token_high = 17;
  raw(cluster, index, slot->raw);
  if (cwd == 115) {
    ++empty_reads;
    if (fault == 7 && empty_reads > 192 && index == 2)
      slot->raw[0] = 'X';
    if (fault == 8 && index == 0)
      handles[7][0] = 1;
  }
  owner->attempted = owner->release_attempted = 1;
  return 0;
}
int32_t ax_archive_fs_acquire(struct ax_archive_fs_owner* s) {
  assert(!lease && !s->initialized);
  lease = 1;
  s->initialized = s->owned = s->take_attempted = 1;
  return 0;
}
int32_t ax_archive_fs_release(struct ax_archive_fs_owner* s) {
  assert(lease == 1 && cwd == 0 && s->owned);
  lease = 0;
  s->owned = 0;
  s->released = s->give_attempted = 1;
  return 0;
}
uint32_t ax_archive_fs_uncertain(const struct ax_archive_fs_owner* s) {
  return s->uncertain;
}
int32_t ax_archive_fs_capture(struct ax_archive_fs_owner* owner, int32_t directory, uint32_t slot,
                              int32_t descriptor, struct ax_archive_binding_snapshot* s) {
  assert(lease == 1 && owner->owned);
  *s = (struct ax_archive_binding_snapshot){0};
  s->directory = directory;
  s->descriptor = descriptor;
  s->table = AX_ARCHIVE_BINDING_TABLE;
  s->count = 8;
  s->address = s->table + (uint32_t)descriptor * 44;
  s->thread = s->fs_owner = 0xa3c4;
  s->fs_pointer = 0x1f84c;
  s->fs_magic = 0x4d555445;
  s->fs_count = 1;
  s->slot.index = slot;
  s->slot.role = AX_ARCHIVE_V2_SFN;
  uint64_t t = mock_RAW_DIRECTORY_SLOT(directory, slot, s->slot.raw);
  s->slot.token_low = (uint32_t)t;
  s->slot.token_high = (uint32_t)(t >> 32);
  tree_copy(s->handle, handles[descriptor], 44);
  return 0;
}
static _Noreturn void test_uncertain(int32_t status) {
  assert(status);
  longjmp(failed, 1);
}
static ax_status capture(void* context, const struct ax_uninstall_chunk* f) {
  assert(context == &validator && lease == 0 && cwd == 0);
  if (fault == 5 && f->type == 1)
    return AX_E_IO;
  assert(ax_archive_tree_accept(&validator, &begin_data, f));
  assert(fwrite(f, 1, AX_MSC_ARCHIVE_FRAME_BYTES + f->bytes, output) ==
         AX_MSC_ARCHIVE_FRAME_BYTES + f->bytes);
  return 0;
}
int main(int argc, char** argv) {
  assert(argc == 4);
  fault = (uint32_t)strtoul(argv[3], 0, 10);
  FILE* input = fopen(argv[1], "rb");
  assert(input);
  assert(fread(&begin_data, 1, sizeof begin_data, input) == sizeof begin_data);
  assert(!fclose(input));
  output = fopen(argv[2], "wb");
  assert(output);
  clear(handles, sizeof handles);
  handles[0][0] = 1;
  handles[2][0] = 1;
  handles[2][2] = 1;
  put(handles[2] + 4, 200);
  put(handles[2] + 12, 200);
  put(handles[2] + 40, begin_data.backing_bytes);
  for (uint32_t i = 0; i < 400; ++i)
    mock_FUNCTION_DEFAULTS[i] = (uint8_t)i;
  for (uint32_t i = 0; i < 256; ++i)
    crc_table[i] = crc_byte(0, (uint8_t)i);
  transport_data.context = &validator;
  transport_data.emit = capture;
  transport_data.startup = &begin_data.context;
  transport = &transport_data;
  backing = &begin_data;
  int aborted = setjmp(failed);
  if (!aborted) {
    assert(export_tree_files() == 0);
    assert(!fault);
  } else {
    assert(fault);
    assert(!validator.ended);
    assert(tree_nodes[0].live);
  }
  if (!fault) {
    assert(!lease && !cwd && opens == 1 && closes == 4 && validator.ended && validator.files == 5);
    for (uint32_t i = 3; i < 8; ++i)
      assert(!handles[i][0]);
    assert(handles[2][0]);
  }
  assert(!fclose(output));
  printf("producer ownership and stream %u PASS\n", fault);
  return 0;
}
