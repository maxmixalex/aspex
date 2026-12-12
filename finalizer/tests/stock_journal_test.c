#include "ax_stock_journal.h"
#include "ax_archive_v2.h"
#include "stock_journal_native.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

/* A byte-addressed filesystem boundary fixture, not a simulated calculator.
 * The real codec -> journal -> owner -> stock adapter runs unchanged. Cache
 * and durable files are distinct so readable bytes cannot fake a media flush. */
enum fault {
  NONE,
  FIRST,
  RAW,
  NAME,
  OPEN,
  HANDLE,
  READ,
  WRITE_SHORT,
  FILE_CLOSE,
  DIR_CLOSE,
  CACHE,
  MEDIA,
  SEEK,
  TAKE,
  GIVE
};
static struct {
  uint8_t data[2][513], durable[2][513];
  uint32_t present[2], size[2], durable_present[2], durable_size[2];
  uint32_t fs, directory, file, slot, position, mode, poison_owner;
  uint32_t calls[16], fail_at, manager, nand, mismatch, alias, lfn, lowercase, readonly, duplicate;
  uint32_t canonical, lfn_bad, name_bad, extra_count;
  uint8_t extra[24][32];
  uint32_t write_calls, truncate_calls, read_eof, raw_zero, syncs, reenter;
  enum fault fault;
  struct ax_stock_journal* adapter;
} disk;
static const uint8_t transaction[16] = {1, 2, 3, 4};
/* Model the exact byte extent of each fixture buffer, including short I/O.
 * Both sides are checked before any byte changes; Annex K is not required. */
static void bytes_fill(void* output, size_t capacity, uint8_t value, size_t count) {
  assert(output && count <= capacity);
  uint8_t* out = output;
  for (size_t i = 0; i < count; ++i)
    out[i] = value;
}
static void bytes_copy(void* output, size_t capacity, const void* input, size_t input_bytes,
                       size_t count) {
  assert(output && input && count <= capacity && count <= input_bytes);
  uint8_t* out = output;
  const uint8_t* in = input;
  for (size_t i = 0; i < count; ++i)
    out[i] = in[i];
}
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void put(uint8_t* p, uint32_t n) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(n >> (i * 8));
}
static int hit(enum fault kind) {
  ++disk.calls[kind];
  if (disk.reenter && disk.adapter) {
    disk.reenter = 0;
    struct ax_removal_snapshot pair;
    assert(ax_removal_inspect(&disk.adapter->journal, &pair) == AX_REMOVAL_E_BUSY);
    disk.reenter = 1;
  }
  return disk.fault == kind && disk.calls[kind] == disk.fail_at;
}
int32_t ax_sj_state(struct ax_stock_journal_state* out) {
  *out = (struct ax_stock_journal_state){
      0x1000, disk.manager, 0x1f84c, disk.fs, disk.fs ? 0x1000u : 0u, disk.nand, 0x1000};
  return 0;
}
int32_t ax_sj_fs_take(void) {
  assert(!disk.fs);
  disk.fs = 1;
  return hit(TAKE) ? -1 : 0;
}
int32_t ax_sj_fs_give(void) {
  assert(disk.fs == 1 && !disk.file && !disk.directory && !disk.poison_owner);
  if (hit(GIVE))
    return -1;
  disk.fs = 0;
  return 0;
}
int32_t ax_sj_cwd(void) {
  assert(disk.fs == 1);
  return 0;
}
int32_t ax_sj_first(void* entry) {
  assert(disk.fs == 1 && !disk.directory);
  bytes_fill(entry, 40, 0, 40);
  disk.directory = 1;
  return hit(FIRST) ? -1 : 7;
}
static int at_index(uint32_t index) {
  if (index == 0)
    return -1; /* An unrelated original file keeps find-first unambiguous. */
  if (index <= disk.extra_count)
    return -4;
  index -= disk.extra_count;
  if (disk.lfn) {
    if (index == 1)
      return -3;
    --index;
  }
  uint32_t current = 1;
  for (uint32_t slot = 0; slot < 2; ++slot) {
    if (!disk.present[slot])
      continue;
    if (disk.canonical) {
      if (index == current)
        return (int)slot + 10;
      ++current;
    }
    if (index == current)
      return (int)slot;
    ++current;
  }
  if (disk.duplicate && index == current)
    return 0;
  return -2;
}
uint64_t ax_sj_raw_slot(int32_t handle, uint32_t index, uint8_t raw[32]) {
  assert(handle == 7 && disk.directory && disk.fs == 1);
  if (hit(RAW))
    return UINT64_C(0x8000000000000000);
  bytes_fill(raw, 32, 0, 32);
  int slot = at_index(index);
  if (slot == -4) {
    bytes_copy(raw, 32, disk.extra[index - 1u], 32, 32);
  } else if (slot == -3) {
    raw[0] = 0x41;
    raw[11] = 0x0f;
  } else if (slot >= 10) {
    uint8_t short_name[11] = {'A', 'X', 'U', 'R', '0', ' ', ' ', ' ', 'D', 'A', 'T'};
    short_name[4] += (uint8_t)(slot - 10);
    if (disk.alias)
      short_name[0] = 'B';
    if (disk.lowercase)
      short_name[0] = 'a';
    uint8_t checksum = 0;
    for (uint32_t i = 0; i < 11; ++i)
      checksum = (uint8_t)(((checksum & 1u) ? 0x80u : 0u) + (checksum >> 1) + short_name[i]);
    bytes_fill(raw, 32, 0xff, 32);
    raw[0] = 0x41;
    raw[11] = 0x0f;
    raw[12] = raw[26] = raw[27] = 0;
    raw[13] = checksum;
    static const uint8_t offsets[] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22};
    const char* name = slot == 10 ? "AXUR0.DAT" : "AXUR1.DAT";
    for (uint32_t i = 0; i < 10; ++i) {
      raw[offsets[i]] = (uint8_t)name[i];
      raw[offsets[i] + 1u] = 0;
    }
    if (disk.lfn_bad == 1)
      raw[0] = 0x42;
    if (disk.lfn_bad == 2)
      raw[13] ^= 1;
    if (disk.lfn_bad == 3)
      raw[12] = 1;
    if (disk.lfn_bad == 4)
      raw[26] = 1;
    if (disk.lfn_bad == 5)
      raw[24] = raw[25] = 0;
    if (disk.lfn_bad == 6)
      raw[1] = 'a';
  } else if (slot == -2) {
    ++disk.raw_zero;
  } else if (slot == -1) {
    bytes_copy(raw, 32, "USER    TXT", sizeof "USER    TXT", 11);
    raw[11] = 0x20;
  } else {
    bytes_copy(raw, 32, "AXUR0   DAT", sizeof "AXUR0   DAT", 11);
    raw[4] += (uint8_t)slot;
    raw[11] = disk.readonly ? 0x21 : 0x20;
    raw[26] = (uint8_t)(slot + 2);
    put(raw + 28, disk.size[slot]);
    if (disk.lowercase)
      raw[0] = 'a';
    if (disk.alias)
      raw[0] = 'B';
  }
  return (uint64_t)(index * 32u) << 32 | (500u + index);
}
int32_t ax_sj_name(int32_t handle, uint32_t index, uint16_t name[AX_SJ_NAME_UNITS]) {
  assert(handle == 7 && disk.directory && disk.fs == 1);
  if (hit(NAME))
    return -1;
  /* Exact observed original semantics: preceding LFN slots only, byte
   * count rounded to 13 UTF-16 units per slot, then one extra NUL. This
   * seam deliberately provides no SFN fallback or LFN validation. */
  static const uint8_t offsets[] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  uint32_t used = 0;
  while (index) {
    uint8_t raw[32];
    uint64_t token = ax_sj_raw_slot(handle, --index, raw);
    if (token & UINT64_C(0x8000000000000000))
      return -1;
    if ((!used && raw[0] != 1 && raw[0] != 0x41) || raw[11] != 0x0f)
      break;
    for (uint32_t i = 0; i < 13; ++i) {
      assert(used + 1u < AX_SJ_NAME_UNITS);
      uint16_t unit = (uint16_t)raw[offsets[i]] | (uint16_t)raw[offsets[i] + 1u] << 8;
      name[used++] = unit == 0xffffu ? 0 : unit;
    }
  }
  name[used] = 0;
  if (disk.name_bad == 1)
    name[0] ^= 1;
  if (disk.name_bad == 2)
    name[used] = 1;
  return disk.name_bad == 3 ? (int32_t)used : (int32_t)(2u * used);
}
static uint32_t index_of(uint32_t slot) {
  return 1u + disk.extra_count + disk.lfn + disk.canonical +
         (slot && disk.present[0]) * (1u + disk.canonical);
}
int32_t ax_sj_open(const uint16_t* name, const char* mode) {
  assert(disk.fs == 1 && !disk.file && !disk.directory);
  const char* expected = "AXUR0.DAT";
  for (uint32_t i = 0; i < 10; ++i)
    assert(name[i] == (i == 4 ? name[4] : (uint8_t)expected[i]));
  assert(name[4] == '0' || name[4] == '1');
  disk.slot = name[4] - '0';
  disk.mode = !strcmp(mode, "r") ? 1 : !strcmp(mode, "r+") ? 3 : 2;
  assert(!strcmp(mode, "r") || !strcmp(mode, "r+") || !strcmp(mode, "w"));
  disk.position = 0;
  disk.file = 1;
  if (hit(OPEN)) {
    disk.poison_owner = 1;
    return -17;
  }
  if (disk.mode == 2) {
    assert(!disk.present[disk.slot]); /* Existing files must never see w. */
    ++disk.truncate_calls;
    disk.present[disk.slot] = 1;
    disk.size[disk.slot] = 0;
  } else
    assert(disk.present[disk.slot]);
  return 9;
}
int32_t ax_sj_handle(int32_t handle, uint8_t record[44]) {
  assert(handle == 9 && disk.file && disk.fs == 1);
  bytes_fill(record, 44, 0, 44);
  record[0] = 1;
  record[2] = (uint8_t)disk.mode;
  put(record + 4, disk.slot + 2);
  put(record + 12, disk.slot + 2);
  put(record + 28, 500 + index_of(disk.slot));
  put(record + 32, 32 * index_of(disk.slot));
  put(record + 40, disk.size[disk.slot]);
  if (hit(HANDLE))
    record[28] ^= 1;
  return 0;
}
int32_t ax_sj_read(int32_t handle, void* output, uint32_t bytes) {
  assert(handle == 9 && disk.file && disk.fs == 1 && disk.mode != 2);
  if (hit(READ))
    return -1;
  assert(disk.slot < 2 && disk.position <= disk.size[disk.slot]);
  assert(disk.size[disk.slot] <= sizeof disk.data[disk.slot]);
  uint32_t count = disk.size[disk.slot] - disk.position;
  if (count > bytes)
    count = bytes;
  bytes_copy(output, bytes, disk.data[disk.slot] + disk.position,
             sizeof disk.data[disk.slot] - disk.position, count);
  disk.position += count;
  if (!count)
    ++disk.read_eof;
  return (int32_t)count;
}
int32_t ax_sj_write(int32_t handle, const void* input, uint32_t bytes) {
  assert(handle == 9 && disk.file && disk.fs == 1 && disk.mode != 1 && bytes == 512);
  assert(!disk.position);
  ++disk.write_calls;
  uint32_t count = hit(WRITE_SHORT) ? 127 : bytes;
  assert(disk.slot < 2);
  bytes_copy(disk.data[disk.slot], sizeof disk.data[disk.slot], input, bytes, count);
  disk.position = count;
  if (count > disk.size[disk.slot])
    disk.size[disk.slot] = count;
  return (int32_t)count;
}
int32_t ax_sj_seek_start(int32_t handle) {
  assert(handle == 9 && disk.file && disk.fs == 1 && disk.mode == 3);
  if (hit(SEEK))
    return -1;
  disk.position = 0;
  return 0;
}
int32_t ax_sj_close(int32_t handle) {
  assert(disk.fs == 1);
  if (handle == 7) {
    assert(disk.directory);
    if (hit(DIR_CLOSE))
      return -1;
    disk.directory = 0;
  } else {
    assert(handle == 9 && disk.file);
    if (hit(FILE_CLOSE))
      return -1;
    disk.file = 0;
  }
  return 0;
}
int32_t ax_sj_cache_flush(void) {
  assert(disk.fs == 1 && !disk.file && !disk.directory);
  return hit(CACHE) ? -1 : 0;
}
int32_t ax_sj_media_flush(void) {
  assert(disk.fs == 1 && !disk.file && !disk.directory);
  if (hit(MEDIA))
    return -1;
  bytes_copy(disk.durable, sizeof disk.durable, disk.data, sizeof disk.data, sizeof disk.data);
  bytes_copy(disk.durable_size, sizeof disk.durable_size, disk.size, sizeof disk.size,
             sizeof disk.size);
  bytes_copy(disk.durable_present, sizeof disk.durable_present, disk.present, sizeof disk.present,
             sizeof disk.present);
  ++disk.syncs;
  return 0;
}
static struct ax_removal_record initial(void) {
  struct ax_removal_record record = {
      .generation = 1, .phase = AX_REMOVAL_PREPARING, .operation = 1, .boot_sequence = 1};
  bytes_copy(record.transaction, sizeof record.transaction, transaction, sizeof transaction, 16);
  const uint32_t hashes[] = {AX_REMOVAL_ACTIVE_IDENTITY, AX_REMOVAL_FINALIZER_IMAGE,
                             AX_REMOVAL_ORIGINAL_IMAGE, AX_REMOVAL_STARTUP_WITNESS};
  for (uint32_t i = 0; i < 4; ++i)
    bytes_fill(record.hash[hashes[i]], sizeof record.hash[hashes[i]], (uint8_t)(i + 1), 32);
  assert(ax_removal_validate(&record) == 0);
  return record;
}
static void reset(void) {
  bytes_fill(&disk, sizeof disk, 0, sizeof disk);
  disk.fail_at = 1;
  disk.canonical = 1;
}
static void acquire(struct ax_stock_journal* adapter) {
  assert(ax_stock_journal_acquire(adapter, transaction) == 0);
  disk.adapter = adapter;
}
static void created(struct ax_stock_journal* adapter, struct ax_removal_snapshot* pair) {
  acquire(adapter);
  struct ax_removal_record record = initial();
  assert(ax_removal_start(&adapter->journal, &record, pair) == 0);
  assert(pair->state == AX_REMOVAL_PAIR_CHAIN && pair->selected == 1);
  assert(disk.write_calls == 2 && disk.truncate_calls == 2 && disk.raw_zero && disk.read_eof);
  assert(!memcmp(disk.durable, disk.data, sizeof disk.data));
}
static void reject_more(struct ax_stock_journal* adapter) {
  uint32_t writes = disk.write_calls, first = disk.calls[FIRST];
  struct ax_removal_snapshot again = {.state = 0xdead};
  assert(ax_removal_inspect(&adapter->journal, &again) != 0);
  assert(again.state == 0xdead && disk.write_calls == writes && disk.calls[FIRST] == first);
  assert(ax_stock_journal_release(adapter) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_journal_acquire(adapter, transaction) == AX_REMOVAL_E_RECOVERY);
  assert(adapter->lease_owned && disk.fs == 1);
}
static void normal_lifecycle(void) {
  reset();
  struct ax_stock_journal adapter = {0};
  struct ax_removal_snapshot pair, next;
  acquire(&adapter);
  assert(ax_removal_inspect(&adapter.journal, &pair) == 0);
  assert(pair.state == AX_REMOVAL_PAIR_EMPTY && !disk.calls[OPEN]);
  struct ax_removal_record record = initial();
  disk.reenter = 1;
  assert(ax_removal_start(&adapter.journal, &record, &pair) == 0);
  assert(ax_removal_decode(pair.slot[pair.selected].wire, 512, &record) == 0);
  record.generation++;
  record.status = -99;
  ax_removal_digest(pair.slot[pair.selected].wire, record.hash[AX_REMOVAL_PREVIOUS_RECORD]);
  assert(ax_removal_publish(&adapter.journal, &pair, &record, 0, &next) == 0);
  assert(next.selected == 0 && disk.truncate_calls == 2 && disk.write_calls == 3);
  assert(word(disk.durable[0] + 16) == 3 && word(disk.durable[1] + 16) == 2);
  disk.reenter = 0;
  assert(ax_stock_journal_quiescent(&adapter));
  assert(ax_stock_journal_release(&adapter) == 0 && !disk.fs && !adapter.lease_owned);
  /* Restart creates a new owner; the disk, rather than the previous RAM pair,
   * determines the next observed state. */
  disk.adapter = 0;
  bytes_copy(disk.data, sizeof disk.data, disk.durable, sizeof disk.durable, sizeof disk.data);
  struct ax_stock_journal restart = {0};
  acquire(&restart);
  assert(ax_removal_inspect(&restart.journal, &pair) == 0);
  assert(pair.state == AX_REMOVAL_PAIR_CHAIN && pair.selected == 0);
  assert(ax_stock_journal_release(&restart) == 0);
}
static void initial_single_continuation(void) {
  for (uint32_t bad = 0; bad < 3; ++bad) {
    reset();
    struct ax_stock_journal adapter = {0};
    struct ax_removal_snapshot pair;
    created(&adapter, &pair);
    assert(!ax_stock_journal_release(&adapter));
    disk.present[1] = disk.durable_present[1] = 0;
    disk.size[1] = disk.durable_size[1] = 0;
    if (bad == 2) {
      disk.present[1] = disk.durable_present[1] = 1;
      disk.size[1] = disk.durable_size[1] = 23;
    }
    adapter = (struct ax_stock_journal){0};
    acquire(&adapter);
    assert(!ax_removal_inspect(&adapter.journal, &pair));
    struct ax_removal_record first = initial();
    if (bad == 1)
      first.hash[AX_REMOVAL_ACTIVE_IDENTITY][0] ^= 1;
    uint32_t writes = disk.write_calls;
    int32_t status = ax_removal_finish_initial(&adapter.journal, &pair, &first, &pair);
    if (!bad) {
      assert(!status && pair.state == AX_REMOVAL_PAIR_CHAIN && pair.selected == 1);
      assert(disk.write_calls == writes + 1);
      assert(word(disk.durable[0] + 16) == 1 && word(disk.durable[1] + 16) == 2);
    } else
      assert(status && disk.write_calls == writes);
    assert(!ax_stock_journal_release(&adapter));
  }
}
static void acquisition_and_start_failures(void) {
  for (uint32_t i = 0; i < 2; ++i) {
    reset();
    disk.manager = i ? 0 : 1;
    disk.nand = i ? 1 : 0;
    struct ax_stock_journal adapter = {0};
    assert(ax_stock_journal_acquire(&adapter, transaction) == AX_REMOVAL_E_RECOVERY);
    assert(!disk.calls[TAKE] && !disk.write_calls);
  }
  const enum fault faults[] = {FIRST,       RAW,        NAME,      OPEN,  HANDLE, READ,
                               WRITE_SHORT, FILE_CLOSE, DIR_CLOSE, CACHE, MEDIA};
  for (uint32_t i = 0; i < sizeof faults / sizeof faults[0]; ++i) {
    reset();
    struct ax_stock_journal adapter = {0};
    acquire(&adapter);
    disk.fault = faults[i];
    struct ax_removal_snapshot pair = {.state = 0xdead};
    struct ax_removal_record record = initial();
    assert(ax_removal_start(&adapter.journal, &record, &pair) != 0);
    assert(pair.state == 0xdead && adapter.poisoned);
    reject_more(&adapter);
  }
}
static void namespace_conflicts(void) {
  for (uint32_t i = 0; i < 5; ++i) {
    reset();
    struct ax_stock_journal adapter = {0};
    struct ax_removal_snapshot pair;
    created(&adapter, &pair);
    switch (i) {
    case 0:
      disk.alias = 1;
      break; /* Different SFN, control-name LFN. */
    case 1:
      disk.lfn = 1;
      break;
    case 2:
      disk.lowercase = 1;
      break;
    case 3:
      disk.readonly = 1;
      break;
    default:
      disk.duplicate = 1;
      break;
    }
    uint32_t writes = disk.write_calls;
    assert(ax_removal_inspect(&adapter.journal, &pair) != 0);
    assert(disk.write_calls == writes);
    reject_more(&adapter);
  }
  for (uint32_t bad = 0; bad <= 6; ++bad) {
    reset();
    disk.canonical = 1;
    struct ax_stock_journal adapter = {0};
    struct ax_removal_snapshot pair;
    created(&adapter, &pair);
    disk.lfn_bad = bad;
    uint32_t writes = disk.write_calls;
    if (!bad) {
      assert(ax_removal_inspect(&adapter.journal, &pair) == 0);
      assert(ax_stock_journal_release(&adapter) == 0);
    } else {
      assert(ax_removal_inspect(&adapter.journal, &pair) != 0);
      reject_more(&adapter);
    }
    assert(disk.write_calls == writes);
  }
}
static void extra_long_name(uint32_t units) {
  assert(units && units <= 273);
  uint32_t count = (units + 12u) / 13u;
  assert(count + 1u <= 24);
  uint8_t raw[32] = {0};
  bytes_copy(raw, 32, "OTHER   TXT", sizeof "OTHER   TXT", 11);
  raw[11] = 0x20;
  uint8_t checksum = ax_archive_v2_lfn_checksum(raw);
  static const uint8_t offsets[] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  for (uint32_t i = 0; i < count; ++i) {
    uint8_t* entry = disk.extra[i];
    bytes_fill(entry, 32, 0xff, 32);
    uint32_t ordinal = count - i;
    entry[0] = (uint8_t)(ordinal | (i ? 0 : 0x40u));
    entry[11] = 0x0f;
    entry[12] = entry[26] = entry[27] = 0;
    entry[13] = checksum;
    for (uint32_t j = 0; j < 13; ++j) {
      uint32_t at = (ordinal - 1u) * 13u + j;
      uint16_t unit = at < units ? 'x' : at == units ? 0 : 0xffffu;
      entry[offsets[j]] = (uint8_t)unit;
      entry[offsets[j] + 1u] = (uint8_t)(unit >> 8);
    }
  }
  bytes_copy(disk.extra[count], 32, raw, 32, 32);
  disk.extra_count = count + 1u;
}
static void extra_directory(uint32_t long_name) {
  if (long_name)
    extra_long_name(9);
  else
    disk.extra_count = 1;
  uint8_t* raw = disk.extra[disk.extra_count - 1u];
  bytes_fill(raw, 32, 0, 32);
  bytes_copy(raw, 32, "KEEPDIR    ", sizeof "KEEPDIR    ", 11);
  raw[11] = 0x17; /* Ordinary retained hidden/system/read-only directory. */
  raw[26] = 7;
  if (long_name)
    disk.extra[0][13] = ax_archive_v2_lfn_checksum(raw);
}
static void directory_long_alias(const char* name) {
  static const uint8_t offsets[] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  size_t units = strlen(name);
  assert(units < 13);
  for (uint32_t i = 0; i < 13; ++i) {
    uint16_t unit = i < units ? (uint8_t)name[i] : i == units ? 0 : 0xffffu;
    disk.extra[0][offsets[i]] = (uint8_t)unit;
    disk.extra[0][offsets[i] + 1u] = (uint8_t)(unit >> 8);
  }
}
static void retained_directory_namespace(void) {
  /* Root-wide journal scans traverse these directories during initial
   * inspect, creation, complete readback, publication and a fresh owner. */
  for (uint32_t long_name = 0; long_name < 2; ++long_name) {
    reset();
    extra_directory(long_name);
    struct ax_stock_journal adapter = {0};
    struct ax_removal_snapshot pair, next;
    created(&adapter, &pair);
    struct ax_removal_record record;
    assert(!ax_removal_decode(pair.slot[pair.selected].wire, 512, &record));
    ++record.generation;
    ax_removal_digest(pair.slot[pair.selected].wire, record.hash[AX_REMOVAL_PREVIOUS_RECORD]);
    assert(!ax_removal_publish(&adapter.journal, &pair, &record, 0, &next));
    assert(next.state == AX_REMOVAL_PAIR_CHAIN && next.selected == 0);
    assert(!ax_stock_journal_release(&adapter));
    struct ax_stock_journal restart = {0};
    acquire(&restart);
    assert(!ax_removal_inspect(&restart.journal, &pair));
    assert(pair.state == AX_REMOVAL_PAIR_CHAIN && pair.selected == 0);
    assert(!ax_stock_journal_release(&restart));
  }
  /* Nonfiles never become AXUR controls. Invalid directory/LFN/volume
   * identities retain the same poisoned owner and unchanged output. */
  for (uint32_t bad = 0; bad < 19; ++bad) {
    reset();
    extra_directory(bad >= 4);
    uint8_t* raw = disk.extra[disk.extra_count - 1u];
    if (bad < 4) {
      bytes_copy(raw, 32, "AXUR0   DAT", sizeof "AXUR0   DAT", 11);
      raw[4] += (uint8_t)(bad & 1u);
      if (bad >= 2)
        raw[0] = 'a';
    } else if (bad < 8) {
      const char* aliases[] = {"AXUR0.DAT", "AXUR1.DAT", "aXUR0.DAT", "aXUR1.DAT"};
      directory_long_alias(aliases[bad - 4]);
    } else if (bad == 8)
      raw[11] = 0x08; /* A volume is never a directory or ordinary file. */
    else if (bad == 9)
      raw[11] = 0x18;
    else if (bad == 10)
      put(raw + 28, 1);
    else if (bad == 11)
      raw[26] = 0;
    else if (bad == 12)
      raw[11] |= 0x40;
    else if (bad == 13)
      disk.extra[0][13] ^= 1;
    else if (bad == 14)
      disk.extra[0][0] = 0x42;
    else if (bad == 15)
      disk.extra[0][12] = 1;
    else if (bad == 16)
      disk.extra[0][26] = 1;
    else if (bad == 17) {
      for (uint32_t j = disk.extra_count; j; --j)
        bytes_copy(disk.extra[j], 32, disk.extra[j - 1u], 32, 32);
      bytes_fill(disk.extra[0], 32, 0, 32);
      disk.extra[0][0] = 0xe5;
      disk.extra[0][11] = 0x0f;
      ++disk.extra_count;
    } else
      disk.name_bad = 1;
    struct ax_stock_journal adapter = {0};
    struct ax_removal_snapshot pair = {.state = 0xdead};
    acquire(&adapter);
    assert(ax_removal_inspect(&adapter.journal, &pair) == AX_REMOVAL_E_IO);
    assert(pair.state == 0xdead && !disk.calls[OPEN] && !disk.write_calls);
    assert(adapter.first_status == AX_REMOVAL_E_CONFLICT);
    assert(adapter.owner.first_status == AX_REMOVAL_E_CONFLICT);
    assert(adapter.directory_close_attempted && !adapter.directory_live);
    reject_more(&adapter);
  }
}
static void original_long_name_semantics(void) {
  /* An SFN-only namespace, including exact controls, requires no LongName. */
  reset();
  disk.canonical = 0;
  struct ax_stock_journal adapter = {0};
  struct ax_removal_snapshot pair;
  created(&adapter, &pair);
  assert(disk.calls[NAME] == 0);
  assert(ax_removal_inspect(&adapter.journal, &pair) == 0);
  assert(ax_stock_journal_release(&adapter) == 0);
  /* Every valid length boundary includes 20 slots / 522 output bytes. */
  const uint32_t lengths[] = {1, 13, 14, 247, 248, 255};
  for (uint32_t i = 0; i < sizeof lengths / sizeof lengths[0]; ++i) {
    reset();
    extra_long_name(lengths[i]);
    adapter = (struct ax_stock_journal){0};
    created(&adapter, &pair);
    assert(disk.calls[NAME] > 0);
    assert(ax_stock_journal_release(&adapter) == 0);
  }
  /* Malformed, excess and deleted outer LFN boundaries stop before native
   * LongName or any file open/write, rather than testing after an overflow. */
  for (uint32_t bad = 0; bad < 7; ++bad) {
    reset();
    extra_long_name(bad == 0 ? 273 : 14);
    if (bad == 1)
      disk.extra[0][0] = 0x43;
    if (bad == 2)
      disk.extra[0][13] ^= 1;
    if (bad == 3)
      disk.extra[0][12] = 1;
    if (bad == 4)
      disk.extra[0][26] = 1;
    if (bad == 5)
      disk.extra[0][5] = 0; /* Non-FFFF data after the name terminator. */
    if (bad == 6) {
      for (uint32_t j = disk.extra_count; j; --j)
        bytes_copy(disk.extra[j], 32, disk.extra[j - 1u], 32, 32);
      bytes_fill(disk.extra[0], 32, 0, 32);
      disk.extra[0][0] = 0xe5;
      disk.extra[0][11] = 0x0f;
      ++disk.extra_count;
    }
    adapter = (struct ax_stock_journal){0};
    acquire(&adapter);
    assert(ax_removal_inspect(&adapter.journal, &pair) != 0);
    assert(disk.calls[NAME] == 0 && disk.calls[OPEN] == 0 && disk.write_calls == 0);
    reject_more(&adapter);
  }
  for (uint32_t bad = 1; bad <= 3; ++bad) {
    reset();
    extra_long_name(255);
    disk.name_bad = bad;
    adapter = (struct ax_stock_journal){0};
    acquire(&adapter);
    assert(ax_removal_inspect(&adapter.journal, &pair) != 0);
    assert(disk.calls[NAME] == 1 && disk.calls[OPEN] == 0 && disk.write_calls == 0);
    reject_more(&adapter);
  }
}
static void unrelated_opaque_name(void) {
  for (uint32_t bad = 0; bad < 6; ++bad) {
    reset();
    disk.canonical = 0;
    extra_long_name(14);
    disk.extra[1][1] = disk.extra[1][2] = 0xff;
    if (bad == 1)
      disk.extra[0][13] ^= 1;
    if (bad == 2)
      disk.extra[1][3] = '/';
    if (bad == 3)
      disk.extra[0][1] = '.';
    if (bad == 4)
      disk.extra[0][5] = 0;
    if (bad == 5) {
      bytes_copy(disk.extra[2], 32, "AXUR0   DAT", sizeof "AXUR0   DAT", 11);
      disk.extra[0][13] = disk.extra[1][13] = ax_archive_v2_lfn_checksum(disk.extra[2]);
    }
    struct ax_stock_journal adapter = {0};
    struct ax_removal_snapshot pair;
    acquire(&adapter);
    int32_t status = ax_removal_inspect(&adapter.journal, &pair);
    assert(disk.calls[NAME] == 0 && disk.calls[OPEN] == 0 && disk.write_calls == 0);
    if (!bad) {
      assert(!status && pair.state == AX_REMOVAL_PAIR_EMPTY);
      assert(ax_stock_journal_release(&adapter) == 0);
    } else {
      assert(status);
      reject_more(&adapter);
    }
  }
}
static void update_faults_and_transaction_conflict(void) {
  const enum fault faults[] = {OPEN, HANDLE, READ, WRITE_SHORT, FILE_CLOSE, SEEK, CACHE, MEDIA};
  for (uint32_t i = 0; i < sizeof faults / sizeof faults[0] + 1u; ++i) {
    reset();
    struct ax_stock_journal adapter = {0};
    struct ax_removal_snapshot pair, next = {.state = 0xdead};
    created(&adapter, &pair);
    struct ax_removal_record record;
    assert(ax_removal_decode(pair.slot[pair.selected].wire, 512, &record) == 0);
    ++record.generation;
    ax_removal_digest(pair.slot[pair.selected].wire, record.hash[AX_REMOVAL_PREVIOUS_RECORD]);
    if (i < sizeof faults / sizeof faults[0]) {
      disk.fault = faults[i];
      disk.fail_at = disk.calls[disk.fault] + 1;
    } else {
      adapter.transaction[0] ^= 1; /* New owner cannot adopt another transaction. */
    }
    assert(ax_removal_publish(&adapter.journal, &pair, &record, 0, &next) != 0);
    assert(next.state == 0xdead && disk.truncate_calls == 2);
    assert(!memcmp(disk.durable[1], pair.slot[1].wire, 512));
    reject_more(&adapter);
  }
}
static void torn_restart_never_restarts_job(void) {
  reset();
  struct ax_stock_journal adapter = {0};
  struct ax_removal_snapshot pair;
  created(&adapter, &pair);
  assert(ax_stock_journal_release(&adapter) == 0);
  /* Independent restart with one incomplete record retains its predecessor;
   * neither a new start nor a publish can erase the damaged slot. */
  disk.size[1] = disk.durable_size[1] = 127;
  struct ax_stock_journal restart = {0};
  acquire(&restart);
  assert(ax_removal_inspect(&restart.journal, &pair) == 0);
  assert(pair.state == AX_REMOVAL_PAIR_CORRUPT);
  uint32_t writes = disk.write_calls;
  struct ax_removal_record record = initial();
  assert(ax_removal_start(&restart.journal, &record, &pair) == AX_REMOVAL_E_RECOVERY);
  assert(disk.write_calls == writes);
  assert(ax_stock_journal_release(&restart) == 0);
}
static void every_native_boundary_failure(void) {
  uint32_t limits[16];
  reset();
  struct ax_stock_journal normal = {0};
  struct ax_removal_snapshot pair;
  created(&normal, &pair);
  bytes_copy(limits, sizeof limits, disk.calls, sizeof disk.calls, sizeof limits);
  const enum fault faults[] = {FIRST,       RAW,        NAME,      OPEN,  HANDLE, READ,
                               WRITE_SHORT, FILE_CLOSE, DIR_CLOSE, CACHE, MEDIA};
  uint32_t checked = 0;
  for (uint32_t i = 0; i < sizeof faults / sizeof faults[0]; ++i) {
    for (uint32_t occurrence = 1; occurrence <= limits[faults[i]]; ++occurrence) {
      reset();
      struct ax_stock_journal adapter = {0};
      acquire(&adapter);
      disk.fault = faults[i];
      disk.fail_at = occurrence;
      struct ax_removal_record record = initial();
      struct ax_removal_snapshot output = {.state = 0xdead};
      assert(ax_removal_start(&adapter.journal, &record, &output) != 0);
      assert(output.state == 0xdead && adapter.poisoned);
      /* No failure can erase both on-media predecessors. A successfully
       * persisted first record remains exact even when later calls fail. */
      if (disk.durable_present[0]) {
        uint8_t expected[512];
        assert(ax_removal_encode(&record, expected) == 0);
        assert(disk.durable_size[0] == 512 && !memcmp(expected, disk.durable[0], 512));
      }
      reject_more(&adapter);
      ++checked;
    }
  }
  assert(checked > 100);
  printf("Injected failure at %u distinct original ABI boundaries.\n", checked);
}
int main(void) {
  normal_lifecycle();
  initial_single_continuation();
  acquisition_and_start_failures();
  namespace_conflicts();
  retained_directory_namespace();
  original_long_name_semantics();
  unrelated_opaque_name();
  update_faults_and_transaction_conflict();
  torn_restart_never_restarts_job();
  every_native_boundary_failure();
  puts("Original ABI boundary fixture passed; no calculator or original OS was executed.");
  return 0;
}
