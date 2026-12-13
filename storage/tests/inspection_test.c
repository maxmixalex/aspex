#include "ax_exchange_inspect.h"
#include "ff.h"
#include "diskio.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void copy(void* out, const void* in, ax_u32 bytes) {
  ax_u8* a = out;
  const ax_u8* b = in;
  while (bytes--)
    *a++ = *b++;
}
static void put(ax_u8* p, ax_u32 value) {
  for (ax_u32 i = 0; i < 4; ++i)
    p[i] = (ax_u8)(value >> (8u * i));
}
static ax_u32 word(const ax_u8* p) {
  return p[0] | ((ax_u32)p[1] << 8) | ((ax_u32)p[2] << 16) | ((ax_u32)p[3] << 24);
}
static void checksum(ax_u8* bytes) {
  ax_u32 crc = 0xffffffffu;
  for (ax_u32 i = 0; i < 508; ++i) {
    crc ^= bytes[i];
    for (ax_u32 bit = 0; bit < 8; ++bit)
      crc = (crc >> 1) ^ ((0u - (crc & 1u)) & 0xedb88320u);
  }
  put(bytes + 508, ~crc);
}
static void selector(ax_u8* bytes, ax_u32 generation, ax_u32 bank) {
  for (ax_u32 i = 0; i < 512; ++i)
    bytes[i] = 0;
  put(bytes, 0x33534c41u);
  put(bytes + 4, 1);
  put(bytes + 8, generation);
  put(bytes + 12, bank);
  checksum(bytes);
}
static void header(ax_u8* bytes, ax_u32 generation, ax_u32 flags, ax_u32 limit) {
  for (ax_u32 i = 0; i < 512; ++i)
    bytes[i] = 0;
  put(bytes, 0x32535841u);
  put(bytes + 4, 2);
  put(bytes + 8, 32);
  put(bytes + 12, generation);
  put(bytes + 16, 8192);
  put(bytes + 20, flags);
  put(bytes + 24, limit);
  put(bytes + 28, flags & 2u ? 123u : 0);
  checksum(bytes);
}
static void formats(void) {
  ax_u8 slots[2][512] = {{0}};
  struct ax_exchange_inspect_pair report;
  assert(ax_exchange_inspect_selectors((const ax_u8(*)[512])slots, &report) == 0);
  assert(report.legacy_zero && report.bank == 0 && report.selected == 0xffffffffu);
  selector(slots[0], 12, 1);
  assert(ax_exchange_inspect_selectors((const ax_u8(*)[512])slots, &report) != 0);
  assert(report.reason == AX_INSPECT_SINGLE_RECORD && report.slot[1].state == AX_INSPECT_SLOT_ZERO);
  selector(slots[1], 11, 1);
  assert(ax_exchange_inspect_selectors((const ax_u8(*)[512])slots, &report) == 0);
  assert(report.generation == 12 && report.selected == 0 && report.bank == 1);
  selector(slots[1], 11, 0);
  assert(ax_exchange_inspect_selectors((const ax_u8(*)[512])slots, &report) != 0);
  assert(report.reason == AX_INSPECT_BANK_CONFLICT);
  for (ax_u32 i = 0; i < 5; ++i) {
    static const ax_u32 generations[] = {0, 12, 14, 0x8000000cu, 0xffffffffu};
    selector(slots[1], generations[i], 1);
    assert(ax_exchange_inspect_selectors((const ax_u8(*)[512])slots, &report) != 0);
    assert(report.reason == AX_INSPECT_GENERATION);
  }
  selector(slots[0], 0xffffffffu, 1);
  selector(slots[1], 0, 1);
  assert(ax_exchange_inspect_selectors((const ax_u8(*)[512])slots, &report) != 0);
  selector(slots[0], 12, 1);
  selector(slots[1], 11, 1);
  slots[1][16] = 1;
  checksum(slots[1]);
  assert(ax_exchange_inspect_selectors((const ax_u8(*)[512])slots, &report) != 0);
  assert(report.reason == AX_INSPECT_SINGLE_RECORD);

  ax_u32 size = 4096u + 8192u * 512u;
  header(slots[0], 12, 0, 8192);
  header(slots[1], 11, 1, 8192);
  assert(ax_exchange_inspect_headers((const ax_u8(*)[512])slots, size, &report) == 0);
  assert(report.generation == 12 && report.slot[1].flags == 1);
  for (ax_u32 i = 0; i < 2; ++i) {
    header(slots[0], 12, i ? 2 : 1, i ? 8200 : 8192);
    assert(ax_exchange_inspect_headers((const ax_u8(*)[512])slots, size, &report) == AX_E_DIRTY);
    assert(report.reason == (i ? AX_INSPECT_GROWING : AX_INSPECT_DIRTY));
  }
  header(slots[0], 12, 0, 8200);
  header(slots[1], 11, 2, 8200);
  assert(ax_exchange_inspect_headers((const ax_u8(*)[512])slots, size, &report) != 0);
  assert(report.reason == AX_INSPECT_GEOMETRY_CONFLICT);
  header(slots[1], 11, 0, 8200);
  assert(ax_exchange_inspect_headers((const ax_u8(*)[512])slots, size + 512, &report) == 0);
  assert(ax_exchange_inspect_headers((const ax_u8(*)[512])slots, size + 513, &report) != 0);
  assert(ax_exchange_inspect_headers((const ax_u8(*)[512])slots, 0xffffffffu, &report) != 0);
  for (ax_u32 i = 0; i < 2; ++i) {
    header(slots[i], 12 - i, 0, 8192);
    put(slots[i] + 4, 1);
    put(slots[i] + 24, 0);
    checksum(slots[i]);
  }
  assert(ax_exchange_inspect_headers((const ax_u8(*)[512])slots, size, &report) == 0);
  assert(ax_exchange_inspect_headers((const ax_u8(*)[512])slots, size + 512, &report) != 0);
  slots[1][40] = 1;
  checksum(slots[1]);
  assert(ax_exchange_inspect_headers((const ax_u8(*)[512])slots, size, &report) != 0);
  assert(report.reason == AX_INSPECT_SINGLE_RECORD);
}

struct medium {
  ax_u8* bytes;
  ax_u32 size, reads, writes, syncs, fail_read, fail_sync, mutate_sync, inspect, reentries;
  struct ax_exchange_backend backend;
};
static ax_u32 live, allocations, fail_allocation;
static struct medium* current;
static void probe(void) {
  if (!current || !current->inspect)
    return;
  struct ax_exchange* untouched = (void*)&current;
  struct ax_exchange_inspect_report report;
  assert(ax_exchange_open_readonly(&current->backend, &report, &untouched) == AX_E_BUSY);
  assert(untouched == (void*)&current);
  assert(ax_exchange_open(&current->backend, &untouched) == AX_E_BUSY);
  assert(ax_exchange_format(&current->backend, 8192) == AX_E_BUSY);
  ++current->reentries;
}
static ax_status read_at(void* opaque, ax_u32 offset, void* out, ax_u32 bytes) {
  struct medium* m = opaque;
  probe();
  if (++m->reads == m->fail_read || offset > m->size || bytes > m->size - offset)
    return AX_E_IO;
  copy(out, m->bytes + offset, bytes);
  return AX_OK;
}
static ax_status write_at(void* opaque, ax_u32 offset, const void* input, ax_u32 bytes) {
  struct medium* m = opaque;
  ++m->writes;
  assert(!m->inspect);
  if (offset > m->size || bytes > m->size - offset)
    return AX_E_IO;
  copy(m->bytes + offset, input, bytes);
  return AX_OK;
}
static ax_status sync_at(void* opaque) {
  struct medium* m = opaque;
  probe();
  if (++m->syncs == m->fail_sync)
    return AX_E_IO;
  if (m->mutate_sync)
    m->bytes[0] ^= 1;
  return AX_OK;
}
static ax_u32 size_at(void* opaque) {
  probe();
  return ((struct medium*)opaque)->size;
}
static void* allocate(ax_u32 bytes) {
  probe();
  if (++allocations == fail_allocation)
    return 0;
  void* memory = malloc(bytes);
  if (memory)
    ++live;
  return memory;
}
static void release(void* memory) {
  probe();
  assert(memory && live);
  --live;
  free(memory);
}
static void forbidden(struct ax_exchange* volume, const struct ax_exchange_backend* backend) {
  assert(disk_status(0) & STA_PROTECT);
  ax_u8 block[512] = {0};
  assert(disk_write(0, block, 0, 1) == RES_WRPRT);
  assert(disk_ioctl(0, CTRL_SYNC, 0) == RES_WRPRT);
  struct ax_exchange_file* file;
  struct ax_exchange_dir* directory;
  struct ax_exchange_info info;
  assert(ax_exchange_file_open(volume, "/x", AX_PATH_READ, &file) == AX_E_READ_ONLY);
  assert(ax_exchange_dir_open(volume, "/", &directory) == AX_E_READ_ONLY);
  assert(ax_exchange_stat(volume, "/x", &info) == AX_E_READ_ONLY);
  assert(ax_exchange_mkdir(volume, "/y") == AX_E_READ_ONLY);
  assert(ax_exchange_unlink(volume, "/x") == AX_E_READ_ONLY);
  assert(ax_exchange_rename(volume, "/x", "/y") == AX_E_READ_ONLY);
  assert(ax_exchange_prepare_primary(volume) == AX_E_READ_ONLY);
  assert(ax_exchange_host_begin(volume) == AX_E_READ_ONLY);
  assert(ax_exchange_host_write(volume, 0, block, 1) != AX_OK);
  assert(ax_exchange_host_eject(volume) != AX_OK);
  assert(ax_exchange_host_end(volume) != AX_OK);
  assert(ax_exchange_resize_prepare(volume, 16384) == AX_E_READ_ONLY);
  assert(ax_exchange_resize_commit(volume) == AX_E_READ_ONLY);
  assert(ax_exchange_resize_abort(volume) == AX_E_READ_ONLY);
  assert(ax_exchange_copy(volume, backend, 16384) == AX_E_READ_ONLY);
  struct ax_exchange_status status;
  assert(ax_exchange_get_status(volume, &status) == AX_OK);
  assert((status.owner == AX_EXCHANGE_OWNER_INSPECTION ||
          (status.owner == AX_EXCHANGE_OWNER_RECOVERY && status.dirty)) &&
         status.free_sectors == 0xffffffffu);
}
static ax_status run(struct medium* m) {
  struct ax_exchange_inspect_report report;
  struct ax_exchange* volume = 0;
  ax_status status = ax_exchange_open_readonly(&m->backend, &report, &volume);
  if (status)
    return status;
  forbidden(volume, &m->backend);
  assert(ax_exchange_sync(volume) == AX_E_READ_ONLY);
  struct ax_exchange_read_access access;
  status = ax_exchange_read_begin(volume, &access);
  if (!status) {
    assert(ax_exchange_close(volume) == AX_E_BUSY);
    forbidden(volume, &m->backend);
    FIL file;
    FRESULT result = f_open(&file, "0:/x", FA_READ);
    if (result == FR_OK) {
      char bytes[16] = {0};
      UINT read = 0;
      result = f_read(&file, bytes, sizeof bytes, &read);
      if (result == FR_OK)
        assert(read == 7 && memcmp(bytes, "payload", 7) == 0);
      if (f_close(&file) != FR_OK)
        result = FR_DISK_ERR;
    }
    if (result != FR_OK)
      status = AX_E_IO;
    if (ax_exchange_read_end(volume, &access))
      status = AX_E_IO;
  }
  forbidden(volume, &m->backend);
  if (ax_exchange_close(volume))
    status = AX_E_IO;
  assert(!live && !m->writes);
  return status;
}
int main(void) {
  formats();
  struct medium m = {.size = 4096u + 8192u * 512u};
  current = &m;
  m.bytes = calloc(1, m.size);
  assert(m.bytes);
  m.backend =
      (struct ax_exchange_backend){&m, read_at, write_at, sync_at, size_at, allocate, release};
  assert(ax_exchange_format(&m.backend, 8192) == AX_OK);
  struct ax_exchange* ordinary;
  assert(ax_exchange_open(&m.backend, &ordinary) == AX_OK);
  struct ax_exchange_file* file;
  assert(ax_exchange_file_open(ordinary, "/x", AX_PATH_WRITE | AX_PATH_CREATE, &file) == AX_OK);
  ax_u32 written;
  assert(ax_exchange_file_write(file, "payload", 7, &written) == AX_OK && written == 7);
  assert(ax_exchange_file_close(file) == AX_OK);
  struct ax_exchange_inspect_report report;
  struct ax_exchange* absent = 0;
  ax_u32 before = m.reads;
  assert(ax_exchange_open_readonly(&m.backend, &report, &absent) == AX_E_BUSY);
  assert(m.reads == before && !absent);
  assert(ax_exchange_close(ordinary) == AX_OK);
  assert(!live);
  m.writes = m.reads = m.syncs = 0;
  m.inspect = 1;
  assert(run(&m) == AX_OK);
  ax_u32 reads = m.reads, syncs = m.syncs;
  assert(reads > 4 && syncs >= 4 && m.reentries);
  for (ax_u32 fail = 1; fail <= reads; ++fail) {
    m.reads = m.syncs = 0;
    m.fail_read = fail;
    assert(run(&m) != AX_OK);
    assert(!live && !m.writes);
  }
  m.fail_read = 0;
  for (ax_u32 fail = 1; fail <= syncs; ++fail) {
    m.reads = m.syncs = 0;
    m.fail_sync = fail;
    assert(run(&m) != AX_OK);
    assert(!live && !m.writes);
  }
  m.fail_sync = 0;
  for (ax_u32 fail = 1; fail <= 2; ++fail) {
    allocations = 0;
    fail_allocation = fail;
    assert(run(&m) == AX_E_RESOURCE);
    assert(!live && !m.writes);
  }
  fail_allocation = 0;
  m.mutate_sync = 1;
  assert(ax_exchange_open_readonly(&m.backend, &report, &absent) == AX_E_IO);
  assert(report.reason == AX_INSPECT_CHANGED && !live && !m.writes);
  m.mutate_sync = 0;
  m.bytes[0] ^= 1;
  ax_u8 saved_boot[512];
  copy(saved_boot, m.bytes + 4096, 512);
  m.bytes[4096] ^= 0xff;
  assert(run(&m) != AX_OK && !live && !m.writes);
  copy(m.bytes + 4096, saved_boot, 512);
  /* Invalid/growing header inspection must not repair any byte. */
  ax_u8 saved_headers[2][512];
  copy(saved_headers[0], m.bytes, 512);
  copy(saved_headers[1], m.bytes + 2048, 512);
  ax_u32 latest = word(saved_headers[0] + 12) > word(saved_headers[1] + 12) ? 0u : 1u;
  put(m.bytes + latest * 2048 + 20, 2);
  put(m.bytes + latest * 2048 + 24, 8200);
  put(m.bytes + latest * 2048 + 28, 123);
  checksum(m.bytes + latest * 2048);
  assert(ax_exchange_open_readonly(&m.backend, &report, &absent) == AX_E_DIRTY);
  assert(report.reason == AX_INSPECT_GROWING && !m.writes);
  copy(m.bytes, saved_headers[0], 512);
  copy(m.bytes + 2048, saved_headers[1], 512);
  assert(run(&m) == AX_OK);
  free(m.bytes);
  printf(
      "inspection: %u read and %u sync cuts, parser/reentry/FatFs lifecycle; zero source writes\n",
      reads, syncs);
  return 0;
}
