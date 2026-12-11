#include "ax_stock_file_proof.h"
#include "stock_journal_native.h"
#include "stock_file_scope_internal.h"
#include "ax_archive_directory_native.h"
#include "ax_archive_binding.h"
#include "stock_profile.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

enum call_kind { STATE, FIRST, RAW, NAME, OPEN, HANDLE, READ, CLOSE, KINDS };
enum fault_kind {
  NONE,
  ERROR,
  SHORT,
  CURSOR,
  TOKEN,
  MODE,
  SIZE,
  EOF_STATUS,
  TRAILING,
  RAW_CHANGED,
  PADDING,
  EOF_TOUCHED
};
static struct fixture {
  struct ax_stock_journal* parent;
  struct ax_stock_fs_borrow* child;
  struct ax_stock_file_reader* reader;
  struct ax_stock_journal replacement;
  uint32_t fs, directory_live, file_live, position, last_status, length, sfn, lfn, units;
  uint32_t calls[KINDS], fault_at, reenter_at, fault_call, reenter_call, reenter, closes[2];
  uint32_t gives, cache, media, raw_zero;
  uint32_t scoped, scope_fault, cwd_calls, native_first_calls, native_close_calls;
  uint32_t token_base, dynamic_owner;
  uint8_t pool[8][44];
  enum fault_kind fault;
  uint8_t slots[25][32], data[3072];
  uint16_t name[256];
} disk;
static uint32_t next_scoped;

static void fill(void* output, int value, size_t bytes) {
  uint8_t* p = output;
  for (size_t i = 0; i < bytes; ++i)
    p[i] = (uint8_t)value;
}
static void copy(void* output, const void* input, size_t bytes) {
  uint8_t* a = output;
  const uint8_t* b = input;
  for (size_t i = 0; i < bytes; ++i)
    a[i] = b[i];
}
static int different(const void* a, const void* b, size_t bytes) {
  const uint8_t *x = a, *y = b;
  for (size_t i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 1;
  return 0;
}
static void put(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (8u * i));
}
static uint32_t slot_sector(uint32_t index) {
  return (disk.token_base ? disk.token_base : 900u) + (index / 16u) * (disk.scoped ? 37u : 1u);
}
static uint32_t file_locator_index(void) {
  return disk.sfn -
         (disk.scoped && (!disk.dynamic_owner || disk.pool[0][4]) && disk.scope_fault != 10 ? 1u
                                                                                            : 0u);
}
static void reserved(void) {
  assert(disk.parent);
  if (disk.dynamic_owner && disk.parent->borrower)
    disk.child = disk.parent->borrower;
  assert(disk.child);
  assert(disk.parent->borrower == disk.child && disk.parent->busy == 1 &&
         disk.parent->journal.busy == 1 && disk.parent->owner.busy == 1);
  assert(disk.child->busy == 1 && disk.fs == 1);
}
static int hit(enum call_kind kind) {
  ++disk.calls[kind];
  if (disk.reenter && disk.reenter_call == (uint32_t)kind && disk.calls[kind] == disk.reenter_at) {
    uint32_t action = disk.reenter;
    disk.reenter = 0;
    if (action == 1)
      assert(ax_stock_file_reader_end(disk.reader) == AX_REMOVAL_E_BUSY);
    else if (action == 2)
      disk.child->parent = &disk.replacement;
    else if (action == 3) {
      ++disk.child->epoch;
      ++disk.parent->borrow_epoch;
    } else if (action == 4)
      disk.reader->parent = &disk.replacement;
    else if (action == 5)
      ++disk.reader->epoch;
    else
      disk.reader->child = 0;
  }
  return disk.fault && disk.fault_call == (uint32_t)kind && disk.calls[kind] == disk.fault_at;
}
int32_t ax_sj_state(struct ax_stock_journal_state* state) {
  *state =
      (struct ax_stock_journal_state){disk.scoped ? AX_STOCK(MAIN_THREAD) : 0x1000u,
                                      0,
                                      0x1f84c,
                                      disk.fs,
                                      disk.fs ? (disk.scoped ? AX_STOCK(MAIN_THREAD) : 0x1000u) : 0,
                                      0,
                                      0};
  return hit(STATE) ? -1 : 0;
}
int32_t ax_sj_fs_take(void) {
  assert(!disk.fs);
  disk.fs = 1;
  return 0;
}
int32_t ax_sj_fs_give(void) {
  assert(disk.fs == 1 && !disk.directory_live && !disk.file_live && !disk.parent->borrower);
  disk.fs = 0;
  ++disk.gives;
  return 0;
}
int32_t ax_sj_cwd(void) {
  return 0;
}
int32_t ax_sj_first(void* output) {
  reserved();
  assert(disk.reader->busy == 1 && disk.child->directory_open_attempted == 1 &&
         !disk.directory_live);
  fill(output, 0, 40);
  disk.directory_live = 1;
  if (disk.scoped) {
    copy(disk.pool[3], disk.pool[0], 44);
    disk.pool[3][2] = 0x11;
  }
  return hit(FIRST) ? -1 : 3;
}
uint64_t ax_sj_raw_slot(int32_t descriptor, uint32_t index, uint8_t raw[32]) {
  reserved();
  assert(descriptor == 3 && disk.directory_live);
  if (index >= 25)
    return UINT64_C(0x8000000000000000);
  int fault = hit(RAW);
  if (fault && disk.fault == ERROR)
    return UINT64_C(0x8000000000000000);
  copy(raw, disk.slots[index], fault && disk.fault == SHORT ? 16u : 32u);
  if (!raw[0])
    ++disk.raw_zero;
  return (uint64_t)((index % 16u) * 32u) << 32 | slot_sector(index);
}
int32_t ax_sj_name(int32_t descriptor, uint32_t index, uint16_t name[AX_SJ_NAME_UNITS]) {
  reserved();
  assert(descriptor == 3 && index == disk.sfn && disk.lfn);
  int fault = hit(NAME);
  for (uint32_t i = 0; i < disk.lfn * 13u + 1u; ++i)
    name[i] = i < disk.units ? disk.name[i] : 0;
  if (fault)
    name[0] ^= 1;
  return (int32_t)(disk.lfn * 26u);
}
int32_t ax_sj_open(const uint16_t* name, const char* mode) {
  reserved();
  assert(disk.child->file_open_attempted == 1 && !disk.file_live && disk.directory_live);
  assert(mode[0] == 'r' && !mode[1] && !different(name, disk.name, (disk.units + 1u) * 2u));
  disk.file_live = 1;
  if (disk.scoped) {
    fill(disk.pool[4], 0, 44);
    disk.pool[4][0] = disk.pool[4][2] = 1;
    put(disk.pool[4] + 4, disk.length ? 2u : 0u);
    put(disk.pool[4] + 28, slot_sector(file_locator_index()));
    put(disk.pool[4] + 32, (file_locator_index() % 16u) * 32u);
    put(disk.pool[4] + 40, disk.length);
  }
  if (disk.scoped && disk.scope_fault == 11)
    disk.slots[disk.sfn - 1u][12] ^= 1u;
  return hit(OPEN) ? -1 : 4;
}
int32_t ax_sj_handle(int32_t descriptor, uint8_t record[44]) {
  reserved();
  assert((descriptor == 3 && disk.directory_live) || (descriptor == 4 && disk.file_live));
  int fault = hit(HANDLE);
  if (fault && disk.fault == ERROR)
    return -1;
  fill(record, 0, 44);
  record[0] = 1;
  record[2] = descriptor == 3 ? 0x10 : 1;
  if (descriptor == 3) {
    if (disk.scoped)
      copy(record, disk.pool[3], 44);
    return 0;
  }
  put(record + 4, disk.length ? 2 : 0);
  put(record + 8, disk.position);
  put(record + 12, disk.length ? 2 + disk.position / 2048u : 0);
  put(record + 16, 2000 + disk.position / 512u);
  put(record + 20, disk.position % 512u);
  record[24] = (uint8_t)(disk.position / 512u % 4u);
  put(record + 28, slot_sector(file_locator_index()));
  put(record + 32, (file_locator_index() % 16u) * 32u);
  put(record + 36, disk.last_status);
  put(record + 40, disk.length);
  if (fault && disk.fault == CURSOR)
    put(record + 8, disk.position + 1);
  if (fault && disk.fault == TOKEN)
    record[28] ^= 1;
  if (fault && disk.fault == MODE)
    record[2] = 3;
  if (fault && disk.fault == SIZE)
    record[40] ^= 1;
  if (fault && disk.fault == PADDING)
    record[25] ^= 1;
  return 0;
}
int32_t ax_sj_read(int32_t descriptor, void* output, uint32_t bytes) {
  reserved();
  assert(descriptor == 4 && disk.file_live && bytes && bytes <= AX_STOCK_FILE_CHUNK);
  int fault = hit(READ);
  if (fault && disk.fault == ERROR)
    return -1;
  uint32_t count = disk.length - disk.position;
  if (count > bytes)
    count = bytes;
  if (fault && disk.fault == SHORT && count)
    --count;
  if (!count && fault && disk.fault == TRAILING) {
    ((uint8_t*)output)[0] = 0x4a;
    ++disk.position;
    return 1;
  }
  if (count)
    copy(output, disk.data + disk.position, count);
  disk.position += count;
  if (fault && disk.fault == CURSOR)
    ++disk.position;
  if (!count)
    disk.last_status = fault && disk.fault == EOF_STATUS ? 0 : 0xf0305008u;
  if (!count && fault && disk.fault == EOF_TOUCHED)
    ((uint8_t*)output)[0] = 0;
  if (fault && disk.fault == RAW_CHANGED)
    disk.slots[disk.sfn][26] ^= 1;
  if (disk.scoped) {
    if (disk.scope_fault == 3)
      disk.pool[5][10] ^= 1;
    if (disk.scope_fault == 4)
      put(disk.pool[0] + 4, 112);
    if (disk.scope_fault == 8)
      disk.pool[4][25] ^= 1;
  }
  return (int32_t)count;
}
int32_t ax_sj_close(int32_t descriptor) {
  reserved();
  if (descriptor == 4) {
    assert(disk.file_live && disk.child->file_close_attempted == 1);
    ++disk.closes[0];
  } else {
    assert(descriptor == 3 && disk.directory_live && disk.child->directory_close_attempted == 1);
    ++disk.closes[1];
  }
  if (hit(CLOSE))
    return -1;
  if (descriptor == 4)
    disk.file_live = 0;
  else
    disk.directory_live = 0;
  if (disk.scoped)
    disk.pool[descriptor][0] = 0;
  return 0;
}

/* The real directory capture engine runs against this single native FS.
 * Only the original call boundary is replaced; no success attestation exists. */
int32_t ax_archive_directory_native_state(struct ax_archive_directory_state* s) {
  reserved();
  *s = (struct ax_archive_directory_state){0};
  s->fs.thread = AX_STOCK(MAIN_THREAD);
  s->fs.thread_magic = 0x54485244u;
  s->fs.fs_pointer = AX_STOCK(FS_MUTEX);
  s->fs.fs_magic = 0x4d555445u;
  s->fs.fs_count = disk.fs;
  s->fs.fs_owner = s->fs.thread;
  s->fs.nand_magic = 0x4d555445u;
  s->table = AX_ARCHIVE_BINDING_TABLE;
  s->count = 8;
  if (disk.file_live) {
    put(disk.pool[4] + 8, disk.position);
    put(disk.pool[4] + 12, disk.length ? 2 + disk.position / 2048u : 0);
    put(disk.pool[4] + 16, 2000 + disk.position / 512u);
    put(disk.pool[4] + 20, disk.position % 512u);
    disk.pool[4][24] = (uint8_t)(disk.position / 512u % 4u);
    put(disk.pool[4] + 36, disk.last_status);
  }
  copy(s->handles, disk.pool, sizeof disk.pool);
  return 0;
}
int32_t ax_archive_directory_native_cwd(const char* path) {
  reserved();
  ++disk.cwd_calls;
  uint32_t root = !path[3];
  assert(path[0] == 'A' && path[1] == ':' && path[2] == '/');
  assert(disk.child->scope_live == 1);
  put(disk.pool[0] + 4, root ? 0u : 111u);
  put(disk.pool[0] + 12, root ? 0u : 111u);
  if ((disk.scope_fault == 1 && !root) || (disk.scope_fault == 5 && root))
    return -9;
  if (disk.scope_fault == 6 && root)
    disk.pool[5][10] ^= 1;
  return 0;
}
int32_t ax_archive_directory_native_first(void* entry) {
  reserved();
  assert(!disk.pool[6][0]);
  ++disk.native_first_calls;
  fill(entry, 0, 40);
  copy(disk.pool[6], disk.pool[0], 44);
  disk.pool[6][2] = 0x11;
  return disk.scope_fault == 2 ? -10 : 6;
}
int32_t ax_archive_directory_native_close(int32_t descriptor) {
  reserved();
  assert(descriptor == 6 && disk.pool[6][0]);
  ++disk.native_close_calls;
  disk.pool[6][0] = 0;
  return 0;
}
int32_t ax_archive_directory_native_slot(int32_t descriptor, uint32_t index,
                                         struct ax_archive_v2_slot* slot) {
  reserved();
  assert(descriptor == 6 && disk.pool[6][0] && index < 2);
  *slot = (struct ax_archive_v2_slot){.index = index,
                                      .role = AX_ARCHIVE_V2_SFN,
                                      .token_low = slot_sector(index),
                                      .token_high = index * 32u};
  copy(slot->raw, disk.slots[index], 32);
  ++disk.pool[6][24];
  return 0;
}

int32_t ax_sj_write(int32_t h, const void* p, uint32_t n) {
  (void)h;
  (void)p;
  (void)n;
  assert(0);
  return -1;
}
int32_t ax_sj_seek_start(int32_t h) {
  (void)h;
  assert(0);
  return -1;
}
int32_t ax_sj_cache_flush(void) {
  assert(!disk.parent->borrower);
  ++disk.cache;
  return 0;
}
int32_t ax_sj_media_flush(void) {
  assert(!disk.parent->borrower);
  ++disk.media;
  return 0;
}

static void setup(struct ax_stock_journal* parent, struct ax_stock_fs_borrow* child,
                  struct ax_stock_file_reader* reader, uint32_t length, uint32_t units) {
  disk = (struct fixture){0};
  disk.scoped = next_scoped;
  next_scoped = 0;
  disk.parent = parent;
  disk.child = child;
  disk.reader = reader;
  disk.length = length;
  for (uint32_t i = 0; i < sizeof disk.data; ++i)
    disk.data[i] = (uint8_t)(i * 19u + 3u);
  const char* short_name = "TARGET.DAT";
  disk.units = units ? units : 10;
  for (uint32_t i = 0; i < disk.units; ++i)
    disk.name[i] = units ? (uint16_t)('A' + i % 26u) : (uint16_t)short_name[i];
  disk.lfn = units ? (units + 12u) / 13u : 0;
  disk.sfn = disk.lfn + 1u;
  copy(disk.slots[0], "OTHER   BIN", 11);
  disk.slots[0][11] = 0x20;
  uint8_t* sfn = disk.slots[disk.sfn];
  copy(sfn, "TARGET  DAT", 11);
  sfn[11] = 0x20;
  sfn[26] = length ? 2 : 0;
  put(sfn + 28, length);
  static const uint8_t positions[13] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  for (uint32_t index = 0; index < disk.lfn; ++index) {
    uint32_t ordinal = disk.lfn - index;
    uint8_t* raw = disk.slots[index + 1u];
    fill(raw, 0xff, 32);
    raw[0] = (uint8_t)(ordinal | (index ? 0 : 0x40));
    raw[11] = 15;
    raw[12] = raw[26] = raw[27] = 0;
    raw[13] = ax_archive_v2_lfn_checksum(sfn);
    for (uint32_t j = 0; j < 13; ++j) {
      uint32_t at = (ordinal - 1u) * 13u + j;
      uint16_t value = at < disk.units ? disk.name[at] : at == disk.units ? 0 : 0xffff;
      raw[positions[j]] = (uint8_t)value;
      raw[positions[j] + 1u] = (uint8_t)(value >> 8);
    }
  }
  const uint8_t transaction[16] = {1, 2, 3, 4};
  assert(ax_stock_journal_acquire(parent, transaction) == 0);
  assert(ax_stock_fs_borrow_begin(child, parent) == 0);
  assert(ax_stock_file_reader_init(reader, child) == 0);
}
static void scan_open(struct ax_stock_file_reader* r) {
  assert(ax_stock_file_scan_exact(r, disk.name, disk.units) == 0);
  assert(r->phase == AX_STOCK_FILE_PRESENT && disk.raw_zero && disk.directory_live);
  assert(ax_stock_file_open_bound(r) == 0 && r->phase == AX_STOCK_FILE_OPEN);
}
static void retained(const struct ax_stock_journal* p, const struct ax_stock_fs_borrow* b) {
  assert(p->borrower == b && p->lease_owned && p->busy == 1 && p->journal.busy == 1 &&
         p->owner.busy == 1);
  assert(!disk.gives && !disk.cache && !disk.media);
  assert(ax_stock_journal_release(disk.parent) == AX_REMOVAL_E_RECOVERY);
}
static void successes(void) {
  const uint32_t lengths[] = {0, 1, 512, 1024, 2049, 3072};
  for (uint32_t i = 0; i < sizeof lengths / sizeof lengths[0]; ++i) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0};
    struct ax_stock_file_digest result;
    setup(&p, &b, &r, lengths[i], i == 4 ? 255u : i == 5 ? 13u : 0u);
    scan_open(&r);
    assert(ax_stock_file_read_digest(&r, &result) == 0);
    uint8_t expected[32];
    struct ax_sha256 hash;
    ax_sha256_begin(&hash);
    ax_sha256_update(&hash, disk.data, lengths[i]);
    ax_sha256_end(&hash, expected);
    assert(result.bytes == lengths[i] && !different(result.sha256, expected, 32));
    assert(r.phase == AX_STOCK_FILE_SEALED && disk.closes[0] == 1 && disk.closes[1] == 1);
    retained(&p, &b);
    assert(ax_stock_file_reader_end(&r) == 0 && r.phase == AX_STOCK_FILE_ENDED);
    assert(ax_stock_fs_borrow_end(&b) == 0 && p.lease_owned && !disk.gives);
    assert(ax_stock_journal_release(&p) == 0 && disk.gives == 1 && disk.cache == 1 &&
           disk.media == 1);
  }
}
static void absence_and_abort(void) {
  for (uint32_t absent = 0; absent < 2; ++absent) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0};
    setup(&p, &b, &r, 17, 0);
    if (absent)
      disk.slots[disk.sfn][0] = 'X';
    assert(ax_stock_file_scan_exact(&r, disk.name, disk.units) == 0);
    assert(r.phase == (absent ? AX_STOCK_FILE_ABSENT : AX_STOCK_FILE_PRESENT));
    assert(ax_stock_file_reader_end(&r) == 0 && disk.closes[1] == 1 && !disk.calls[OPEN]);
    assert(ax_stock_fs_borrow_end(&b) == 0);
    assert(ax_stock_journal_release(&p) == 0);
  }
}
static void long_name_unit(uint32_t index, uint16_t value) {
  static const uint8_t positions[13] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  assert(index < disk.units && disk.lfn);
  disk.name[index] = value;
  uint8_t* slot = disk.slots[disk.lfn - index / 13u];
  slot[positions[index % 13u]] = (uint8_t)value;
  slot[positions[index % 13u] + 1u] = (uint8_t)(value >> 8);
}
static void unicode_and_owned_scope(void) {
  for (uint32_t kind = 0; kind < 4; ++kind) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0}, second = {0};
    struct ax_stock_file_digest result;
    setup(&p, &b, &r, 17, kind < 2 ? 2u : 0u);
    if (kind == 0) {
      /* Exact UTF16 names remain supported, including Chinese components. */
      long_name_unit(0, 0x4e2d);
      long_name_unit(1, 0x6587);
      scan_open(&r);
      assert(ax_stock_file_read_digest(&r, &result) == 0);
    } else if (kind == 1) {
      /* Only ASCII case folding is claimed. This ABSENT observation does not
       * establish whether the original lookup treats U+00E9/U+00C9 as aliases. */
      long_name_unit(0, 0x00e9);
      uint16_t query[2] = {0x00c9, disk.name[1]};
      assert(ax_stock_file_scan_exact(&r, query, 2) == 0 && r.phase == AX_STOCK_FILE_ABSENT);
      assert(!disk.calls[OPEN]);
    } else if (kind == 2) {
      assert(ax_stock_file_reader_init(&second, &b) == 0);
      assert(ax_stock_file_scan_exact(&r, disk.name, disk.units) == 0);
      uint32_t opens = disk.calls[FIRST];
      assert(ax_stock_file_scan_exact(&second, disk.name, disk.units) == AX_REMOVAL_E_RECOVERY);
      assert(disk.calls[FIRST] == opens && disk.closes[1] == 0);
      assert(ax_stock_file_reader_end(&second) < 0 && disk.closes[1] == 0);
      assert(ax_stock_file_reader_end(&r) < 0 && disk.closes[1] == 1);
      retained(&p, &b);
      continue;
    } else {
      scan_open(&r);
      assert(ax_stock_file_read_digest(&r, &r.candidate) == AX_REMOVAL_E_ARGUMENT);
      assert(!r.poisoned && !disk.calls[READ]);
      disk.fault = PADDING;
      disk.fault_call = HANDLE;
      disk.fault_at = disk.calls[HANDLE] + r.slot_count * 3u + 1u;
      fill(&result, 0xa5, sizeof result);
      struct ax_stock_file_digest unchanged = result;
      assert(ax_stock_file_read_digest(&r, &result) == AX_REMOVAL_E_CONFLICT);
      assert(!different(&result, &unchanged, sizeof result));
      assert(ax_stock_file_reader_end(&r) < 0 && disk.closes[0] == 1 && disk.closes[1] == 1);
      retained(&p, &b);
      continue;
    }
    assert(ax_stock_file_reader_end(&r) == 0);
    assert(ax_stock_fs_borrow_end(&b) == 0 && ax_stock_journal_release(&p) == 0);
  }
}
static void directory_faults(void) {
  for (uint32_t fault = 0; fault < 7; ++fault) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0};
    setup(&p, &b, &r, 17, fault < 3 ? 14u : 0u);
    if (fault == 0)
      disk.slots[1][13] ^= 1;
    if (fault == 1)
      disk.slots[0][0] = 0xe5, disk.slots[0][11] = 15;
    if (fault == 2)
      disk.slots[1][0] = 0x43;
    if (fault == 3)
      copy(disk.slots[disk.sfn + 1], disk.slots[disk.sfn], 32);
    if (fault == 4)
      disk.slots[disk.sfn][0] = 't';
    if (fault == 5)
      disk.fault = SHORT, disk.fault_call = RAW, disk.fault_at = disk.calls[RAW] + 1;
    if (fault == 6)
      disk.fault = ERROR, disk.fault_call = FIRST, disk.fault_at = 1;
    assert(ax_stock_file_scan_exact(&r, disk.name, disk.units) < 0);
    assert(r.poisoned && p.poisoned && b.poisoned && !disk.calls[OPEN]);
    if (fault < 3)
      assert(!disk.calls[NAME]);
    assert(ax_stock_file_reader_end(&r) < 0);
    assert(disk.closes[1] == (fault == 6 ? 0u : 1u));
    retained(&p, &b);
  }
}
static void open_faults(void) {
  for (uint32_t fault = 0; fault < 5; ++fault) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0};
    setup(&p, &b, &r, 17, 0);
    assert(ax_stock_file_scan_exact(&r, disk.name, disk.units) == 0);
    if (!fault)
      disk.fault = ERROR, disk.fault_call = OPEN, disk.fault_at = 1;
    else {
      /* Identity validation adds three directory samples per saved slot. */
      disk.fault_call = HANDLE;
      disk.fault_at = disk.calls[HANDLE] + r.slot_count * 3u + 1u;
      disk.fault = fault == 1 ? CURSOR : fault == 2 ? TOKEN : fault == 3 ? MODE : SIZE;
    }
    assert(ax_stock_file_open_bound(&r) < 0);
    assert(ax_stock_file_reader_end(&r) < 0);
    assert(disk.calls[OPEN] == 1 && disk.closes[0] == (fault ? 1u : 0u));
    assert(disk.closes[1] == (fault ? 1u : 0u));
    retained(&p, &b);
  }
}
static void read_faults(void) {
  const enum fault_kind faults[] = {ERROR,      SHORT,    CURSOR,     RAW_CHANGED,
                                    EOF_STATUS, TRAILING, EOF_TOUCHED};
  for (uint32_t fault = 0; fault < sizeof faults / sizeof faults[0]; ++fault) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0};
    struct ax_stock_file_digest result, expected;
    fill(&result, 0xa5, sizeof result);
    expected = result;
    setup(&p, &b, &r, 17, 0);
    scan_open(&r);
    disk.fault = faults[fault];
    disk.fault_call = READ;
    disk.fault_at = fault >= 4 ? 2u : 1u;
    assert(ax_stock_file_read_digest(&r, &result) < 0 &&
           !different(&result, &expected, sizeof result));
    assert(r.poisoned && p.poisoned && b.poisoned);
    int32_t first = r.first_status;
    assert(ax_stock_file_reader_end(&r) == first);
    assert(r.first_status == first && disk.closes[0] == 1 && disk.closes[1] == 1);
    assert(ax_stock_file_reader_end(&r) == first && disk.closes[0] == 1 && disk.closes[1] == 1);
    retained(&p, &b);
  }
}
static void uncertain_closes(void) {
  for (uint32_t attempt = 1; attempt <= 2; ++attempt) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0};
    struct ax_stock_file_digest result, expected;
    fill(&result, 0xa5, sizeof result);
    expected = result;
    setup(&p, &b, &r, 17, 0);
    scan_open(&r);
    disk.fault = ERROR;
    disk.fault_call = CLOSE;
    disk.fault_at = attempt;
    assert(ax_stock_file_read_digest(&r, &result) < 0 &&
           !different(&result, &expected, sizeof result));
    assert(b.close_uncertain && ax_stock_file_reader_end(&r) < 0);
    assert(disk.calls[CLOSE] == attempt);
    retained(&p, &b);
  }
}
static void callback_faults(void) {
  const enum call_kind kinds[] = {STATE, RAW, NAME, OPEN, HANDLE, READ, CLOSE};
  for (uint32_t action = 1; action <= 6; ++action) {
    for (uint32_t k = 0; k < sizeof kinds / sizeof kinds[0]; ++k) {
      struct ax_stock_journal p = {0};
      struct ax_stock_fs_borrow b = {0};
      struct ax_stock_file_reader r = {0};
      struct ax_stock_file_digest result, expected;
      fill(&result, 0xa5, sizeof result);
      expected = result;
      setup(&p, &b, &r, 17, 14);
      enum call_kind kind = kinds[k];
      if (kind == READ || kind == CLOSE)
        scan_open(&r);
      else if (kind == OPEN || kind == HANDLE)
        assert(ax_stock_file_scan_exact(&r, disk.name, disk.units) == 0);
      disk.reenter = action;
      disk.reenter_call = kind;
      disk.reenter_at = disk.calls[kind] + 1;
      int32_t status = kind == READ || kind == CLOSE ? ax_stock_file_read_digest(&r, &result)
                       : kind == OPEN || kind == HANDLE
                           ? ax_stock_file_open_bound(&r)
                           : ax_stock_file_scan_exact(&r, disk.name, disk.units);
      assert(status < 0 && !different(&result, &expected, sizeof result));
      assert(p.poisoned && b.poisoned && r.poisoned && !disk.replacement.poisoned);
      retained(&p, &b);
    }
  }
}
static void opaque_names(void) {
  for (uint32_t kind = 0; kind < 12; ++kind) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0};
    struct ax_stock_file_digest result;
    setup(&p, &b, &r, 17, 14);
    if (kind != 6)
      long_name_unit(1, 0xffffu);
    uint16_t opaque[256];
    copy(opaque, disk.name, sizeof opaque);
    if (kind == 1)
      disk.slots[1][13] ^= 1; /* Wrong checksum. */
    if (kind == 2)
      disk.slots[1][0] ^= 1; /* Wrong ordinal. */
    if (kind == 3)
      disk.slots[1][5] = disk.slots[1][6] = 0; /* Bad post-zero padding. */
    if (kind == 4)
      long_name_unit(3, '/');
    if (kind == 10) {
      long_name_unit(12, 0);
      long_name_unit(13, 0xffffu);
      disk.slots[1][3] = disk.slots[1][4] = 0xff; /* Redundant second LFN. */
    }
    if (kind == 11)
      long_name_unit(13, '.');
    /* The fixture's original open accepts only this exact SFN. The raw long
     * name remains unchanged and is never passed to its name resolver. */
    static const uint16_t alias[] = {'T', 'A', 'R', 'G', 'E', 'T', '.', 'D', 'A', 'T', 0};
    copy(disk.name, alias, sizeof alias);
    disk.units = 10;
    if (kind == 5)
      disk.name[0] = 't';
    const uint16_t missing[] = {'M', 'I', 'S', 'S', 'I', 'N', 'G', 0};
    const uint16_t* query = kind == 7 ? opaque : kind == 9 ? missing : disk.name;
    uint32_t units = kind == 7 ? 14 : kind == 9 ? 7 : disk.units;
    int32_t status = ax_stock_file_scan_exact(&r, query, units);
    if ((kind >= 1 && kind <= 7) || kind >= 10) {
      assert(status < 0 && !disk.calls[OPEN]);
      assert(ax_stock_file_reader_end(&r) < 0 || kind == 7);
      continue;
    }
    assert(!status && !disk.calls[NAME]);
    if (kind == 9) {
      assert(r.phase == AX_STOCK_FILE_ABSENT && !disk.calls[OPEN]);
      assert(!ax_stock_file_reader_end(&r));
      assert(!ax_stock_fs_borrow_end(&b));
      assert(!ax_stock_journal_release(&p));
      continue;
    }
    assert(r.phase == AX_STOCK_FILE_PRESENT && r.slot_count == 4);
    assert(!different(r.slots[1].raw, disk.slots[2], 32));
    assert(!different(r.slots[2].raw, disk.slots[1], 32));
    assert(!ax_stock_file_open_bound(&r));
    if (kind == 8)
      disk.slots[1][7] ^= 1;
    status = ax_stock_file_read_digest(&r, &result);
    if (kind == 8) {
      assert(status < 0);
      retained(&p, &b);
      continue;
    }
    assert(!status && result.bytes == 17 && disk.calls[OPEN] == 1 && !disk.calls[NAME]);
    assert(!ax_stock_file_reader_end(&r));
    assert(!ax_stock_fs_borrow_end(&b));
    assert(!ax_stock_journal_release(&p));
  }
}

static int32_t setup_scoped(struct ax_stock_journal* p, struct ax_stock_fs_borrow* b,
                            struct ax_stock_file_reader* r, uint32_t fault) {
  next_scoped = 1;
  setup(p, b, r, 3072, 0);
  assert(ax_stock_file_reader_end(r) == 0); /* No open resource to abandon. */
  *r = (struct ax_stock_file_reader){0};
  disk.scoped = 1;
  disk.scope_fault = fault;
  disk.pool[0][0] = 1;
  disk.pool[0][2] = 0x13;
  disk.pool[5][0] = 1; /* Unrelated original handle must remain byte-exact. */
  for (uint32_t i = 24; i >= 2; --i)
    copy(disk.slots[i], disk.slots[i - 2], 32);
  disk.sfn += 2;
  for (uint32_t i = 0; i < 2; ++i) {
    fill(disk.slots[i], 0, 32);
    fill(disk.slots[i], ' ', 11);
    disk.slots[i][0] = '.';
    if (i)
      disk.slots[i][1] = '.';
    disk.slots[i][11] = 0x10;
    disk.slots[i][26] = i ? 0 : 111;
  }
  return ax_stock_file_reader_init_scoped(r, b, "A:/RECYCLER", 111, 0);
}
static void scoped_reader_boundaries(void) {
  for (uint32_t fault = 0; fault <= 9; ++fault) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0};
    struct ax_stock_file_digest output;
    fill(&output, 0xa5, sizeof output);
    struct ax_stock_file_digest unchanged = output;
    int32_t status = setup_scoped(&p, &b, &r, fault);
    if (fault == 1 || fault == 2) {
      assert(status < 0 && b.scope_live && r.scope_active && r.poisoned);
      assert(!disk.native_close_calls && !disk.calls[FIRST] && !disk.calls[OPEN]);
      assert(ax_stock_fs_borrow_end(&b) == AX_REMOVAL_E_RECOVERY);
      retained(&p, &b);
      continue;
    }
    assert(!status && r.scope.phase == 4 && b.scope_live && disk.native_first_calls == 1 &&
           disk.native_close_calls == 1);
    if (fault == 7)
      disk.slots[0][26] ^= 1;
    if (fault == 9)
      disk.slots[disk.sfn][0] = 'X';
    status = ax_stock_file_scan_exact(&r, disk.name, disk.units);
    if (fault == 7) {
      assert(status < 0 && !disk.calls[OPEN] && b.scope_live);
      assert(ax_stock_file_reader_end(&r) < 0 && !disk.closes[1]);
      assert(ax_stock_fs_borrow_end(&b) == AX_REMOVAL_E_RECOVERY);
      retained(&p, &b);
      continue;
    }
    if (fault == 9) {
      assert(!status && r.phase == AX_STOCK_FILE_ABSENT && !b.scope_live && disk.cwd_calls == 2 &&
             !disk.calls[OPEN]);
      assert(!ax_stock_file_reader_end(&r) && !ax_stock_fs_borrow_end(&b) &&
             !ax_stock_journal_release(&p));
      continue;
    }
    assert(!status && r.observed_files == 2 && !r.observed_nonfiles);
    assert(!ax_stock_file_open_bound(&r));
    status = ax_stock_file_read_digest(&r, &output);
    if (!fault) {
      assert(!status && !b.scope_live && !r.scope_active && disk.cwd_calls == 2);
      struct ax_sha256 hash;
      uint8_t expected[32];
      ax_sha256_begin(&hash);
      ax_sha256_update(&hash, disk.data, disk.length);
      ax_sha256_end(&hash, expected);
      assert(output.bytes == disk.length && !different(output.sha256, expected, 32));
      assert(!ax_stock_file_reader_end(&r));
      assert(!ax_stock_fs_borrow_end(&b) && !ax_stock_journal_release(&p));
      assert(disk.gives == 1);
    } else {
      assert(status < 0 && !different(&output, &unchanged, sizeof output));
      assert(b.scope_live && r.scope_active && r.poisoned);
      if (fault == 3 || fault == 4 || fault == 8)
        assert(!disk.closes[0] && !disk.closes[1]);
      uint32_t cwd = disk.cwd_calls;
      assert(ax_stock_file_reader_end(&r) < 0 && disk.cwd_calls == cwd);
      assert(ax_stock_fs_borrow_end(&b) == AX_REMOVAL_E_RECOVERY);
      retained(&p, &b);
    }
  }
}

static void scoped_preceding_locator(void) {
  for (uint32_t fault = 0; fault < 4; ++fault) {
    struct ax_stock_journal p = {0};
    struct ax_stock_fs_borrow b = {0};
    struct ax_stock_file_reader r = {0};
    struct ax_stock_file_digest output;
    fill(&output, 0xa5, sizeof output);
    struct ax_stock_file_digest unchanged = output;
    assert(!setup_scoped(&p, &b, &r, fault == 1 ? 10 : fault == 3 ? 11 : 0));
    /* The target begins in a non-contiguous sector. Its predecessor is the
     * last slot in the preceding sector, not target.token - 32. */
    uint8_t target[32];
    copy(target, disk.slots[disk.sfn], sizeof target);
    for (uint32_t i = disk.sfn; i < 16; ++i) {
      fill(disk.slots[i], 0, 32);
      disk.slots[i][0] = 0xe5;
      disk.slots[i][11] = 0x20;
    }
    copy(disk.slots[16], target, sizeof target);
    fill(disk.slots[17], 0, 32);
    disk.sfn = 16;
    assert(slot_sector(15) == 900 && slot_sector(16) == 937);
    assert(!ax_stock_file_scan_exact(&r, disk.name, disk.units));
    if (fault == 2)
      r.slot_count = 1; /* No bound predecessor is never acceptable. */
    int32_t status = ax_stock_file_open_bound(&r);
    if (!status)
      status = ax_stock_file_read_digest(&r, &output);
    if (!fault) {
      assert(!status && output.bytes == disk.length && !b.scope_live);
      assert(!ax_stock_file_reader_end(&r) && !ax_stock_fs_borrow_end(&b) &&
             !ax_stock_journal_release(&p));
    } else {
      assert(status < 0 && !disk.calls[READ] && !different(&output, &unchanged, sizeof output));
      assert(b.scope_live && r.scope_active && r.poisoned);
      assert(ax_stock_file_reader_end(&r) < 0);
      assert(ax_stock_fs_borrow_end(&b) == AX_REMOVAL_E_RECOVERY);
      retained(&p, &b);
    }
  }
}

int main(void) {
  scoped_preceding_locator();
  scoped_reader_boundaries();
  opaque_names();
  successes();
  absence_and_abort();
  unicode_and_owned_scope();
  directory_faults();
  open_faults();
  read_faults();
  uncertain_closes();
  callback_faults();
  puts("Read-only stock file proof fixture passed");
  return 0;
}
