/* Real FatFs semantic-tree recomputation and exclusive read-lease faults.
 * Synthetic RAM media only: this is not original-OS or physical execution. */
#include "ax_msc_tree.h"
#include "ax_exchange_inspect.h"
#include "ax_sha256.h"
#include "private.h"
#include "ff.h"
#include "diskio.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SECTORS 8192u
#define MEDIA_BYTES (AX_EXCHANGE_HEADER_BYTES + SECTORS * 512u)
#define CAPTURE "/System/Maintenance/0000000d-0102030405060708090a0b0c0d0e0f10/control"

static ax_u8 *media, *saved;
static struct ax_exchange* volume;
static struct ax_msc_tree_request request;
static unsigned live, used, peak, writes, reads, syncs, allocations;
static unsigned fail_allocate, fail_read, fail_sync;
static unsigned fault_name, fault_close, fault_directory_close, fault_short_read;
static unsigned observer_reenter, observer_fail, observer_mutate, observer_calls;
static unsigned observer_change_offset, sync_reenter;
static unsigned before_writes, baseline_used;
static FILE* emitted;
static void reentrant_checks(void);

static void* allocate(ax_u32 bytes) {
  allocations++;
  if (fail_allocate && !--fail_allocate)
    return 0;
  ax_u32* block = malloc(bytes + 16u);
  if (!block)
    return 0;
  block[0] = bytes;
  live++;
  used += bytes;
  if (used > peak)
    peak = used;
  return block + 4;
}
static void release(void* pointer) {
  assert(pointer && live);
  ax_u32* block = (ax_u32*)pointer - 4;
  used -= block[0];
  live--;
  free(block);
}
static ax_status read_at(void* context, ax_u32 offset, void* output, ax_u32 bytes) {
  (void)context;
  assert(offset <= MEDIA_BYTES && bytes <= MEDIA_BYTES - offset);
  reads++;
  if (fail_read && !--fail_read)
    return AX_E_IO;
  axl_copy(output, media + offset, bytes);
  return AX_OK;
}
static ax_status write_at(void* context, ax_u32 offset, const void* input, ax_u32 bytes) {
  (void)context;
  assert(offset <= MEDIA_BYTES && bytes <= MEDIA_BYTES - offset);
  writes++;
  axl_copy(media + offset, input, bytes);
  return AX_OK;
}
static ax_status sync_at(void* context) {
  (void)context;
  syncs++;
  if (sync_reenter) {
    sync_reenter--;
    reentrant_checks();
  }
  return fail_sync && !--fail_sync ? AX_E_IO : AX_OK;
}
static ax_u32 size_at(void* context) {
  (void)context;
  return MEDIA_BYTES;
}
static const struct ax_exchange_backend backend = {0,       read_at,  write_at, sync_at,
                                                   size_at, allocate, release};

FRESULT __real_f_readdir(DIR*, FILINFO*);
FRESULT __wrap_f_readdir(DIR* directory, FILINFO* info) {
  FRESULT result = __real_f_readdir(directory, info);
  if (result != FR_OK || !info || !info->fname[0])
    return result;
  if (fault_name == 1) {
    info->fname[0] = (char)0xc0;
    info->fname[1] = (char)0x80;
    info->fname[2] = 0;
  } else if (fault_name == 2) {
    for (unsigned i = 0; i < sizeof info->fname; ++i)
      info->fname[i] = 'a';
  } else if (fault_name == 3 && directory->blk_ofs != 0xffffffffu) {
    info->fname[0] = 'Q';
    info->fname[1] = 0;
  } else if (fault_name == 4 && info->fname[0] == 'b' && !info->fname[1]) {
    info->fname[0] = 'a';
  } else if ((fault_name == 5 || fault_name == 6) && info->fname[0] == 'A' && !info->fname[1]) {
    info->fsize = fault_name == 5 ? SECTORS * 512u + 1u : SECTORS * 512u - 1u;
  }
  return result;
}
FRESULT __real_f_closedir(DIR*);
FRESULT __wrap_f_closedir(DIR* directory) {
  FRESULT result = __real_f_closedir(directory);
  if (fault_directory_close && !--fault_directory_close)
    return FR_DISK_ERR;
  return result;
}
FRESULT __real_f_close(FIL*);
FRESULT __wrap_f_close(FIL* file) {
  FRESULT result = __real_f_close(file);
  if (fault_close && !--fault_close)
    return FR_DISK_ERR;
  return result;
}
FRESULT __real_f_read(FIL*, void*, UINT, UINT*);
FRESULT __wrap_f_read(FIL* file, void* output, UINT bytes, UINT* read) {
  FRESULT result = __real_f_read(file, output, bytes, read);
  if (fault_short_read && result == FR_OK && *read) {
    fault_short_read = 0;
    (*read)--;
  }
  return result;
}

static void reentrant_checks(void) {
  struct ax_exchange_status state;
  struct ax_exchange_info info;
  struct ax_exchange_file* file = 0;
  struct ax_exchange_dir* directory = 0;
  struct ax_exchange_read_access access = {0};
  unsigned old_reads = reads, old_writes = writes, old_syncs = syncs;
  assert(ax_exchange_get_status(volume, &state) == AX_OK);
  assert(state.free_sectors == 0xffffffffu);
  assert(reads == old_reads && writes == old_writes && syncs == old_syncs);
  assert(ax_exchange_close(volume) == AX_E_BUSY);
  assert(ax_exchange_sync(volume) == AX_E_BUSY);
  assert(ax_exchange_host_begin(volume) == AX_E_BUSY);
  assert(ax_exchange_resize_prepare(volume, SECTORS * 2u) == AX_E_BUSY);
  assert(ax_exchange_resize_abort(volume) == AX_E_BUSY);
  assert(ax_exchange_resize_commit(volume) == AX_E_BUSY);
  assert(ax_exchange_copy(volume, &backend, SECTORS * 2u) == AX_E_BUSY);
  assert(ax_exchange_stat(volume, "/", &info) == AX_E_BUSY);
  assert(ax_exchange_mkdir(volume, "/blocked") == AX_E_BUSY);
  assert(ax_exchange_unlink(volume, "/b") == AX_E_BUSY);
  assert(ax_exchange_rename(volume, "/b", "/new") == AX_E_BUSY);
  assert(ax_exchange_file_open(volume, "/b", AX_EXCHANGE_OPEN_READ, &file) == AX_E_BUSY);
  assert(ax_exchange_dir_open(volume, "/", &directory) == AX_E_BUSY);
  assert(ax_exchange_read_begin(volume, &access) == AX_E_BUSY);
  assert(!file && !directory);
  assert(disk_status(0) & STA_PROTECT);
  ax_u8 bytes[512] = {0};
  assert(disk_write(0, bytes, 0, 1) == RES_WRPRT);
  assert(disk_ioctl(0, CTRL_SYNC, 0) == RES_WRPRT);
  FRESULT direct_write = f_mkdir("0:/blocked");
  /* The pre-mount sync callback can run before FatFs is registered at all. */
  assert(direct_write == FR_WRITE_PROTECTED || direct_write == FR_NOT_ENABLED);
  void* lfn = ff_memalloc(512);
  assert(lfn && !ff_memalloc(512) && !ff_memalloc(16));
  assert(ax_exchange_read_end(volume, &access) == AX_E_BUSY);
  ff_memfree(lfn);
  assert(ax_exchange_read_end(volume, &access) == AX_E_BUSY);
  assert(!ff_memalloc(16));
  assert(writes == old_writes && syncs == old_syncs);
}
static ax_status observe(void* context, const void* bytes, ax_u32 count) {
  (void)context;
  assert(count && count <= 512);
  observer_calls++;
  if (observer_reenter) {
    observer_reenter = 0;
    reentrant_checks();
  }
  if (observer_mutate) {
    observer_mutate = 0;
    request.context.sequence = 0;
    request.expected[0] = 0;
  }
  if (observer_change_offset) {
    media[observer_change_offset] ^= 1;
    observer_change_offset = 0;
  }
  if (observer_fail)
    return AX_E_CANCELLED;
  return !emitted || fwrite(bytes, 1, count, emitted) == count ? AX_OK : AX_E_IO;
}
static void mkdir_at(const char* path) {
  assert(ax_exchange_mkdir(volume, path) == AX_OK);
}
static void put(const char* path, const void* bytes, ax_u32 count) {
  struct ax_exchange_file* file = 0;
  assert(ax_exchange_file_open(volume, path,
                               AX_EXCHANGE_OPEN_WRITE | AX_EXCHANGE_OPEN_CREATE |
                                   AX_EXCHANGE_OPEN_EXCLUSIVE,
                               &file) == AX_OK);
  ax_u32 wrote = 0;
  assert(ax_exchange_file_write(file, bytes, count, &wrote) == AX_OK && wrote == count);
  assert(ax_exchange_file_close(file) == AX_OK);
}
static void fixture(int full) {
  assert(ax_exchange_format(&backend, SECTORS) == AX_OK);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  if (!full)
    return;
  if (full == 5) {
    mkdir_at("/many");
    for (unsigned i = 0; i < 1025; ++i) {
      char path[] = "/many/f0000";
      unsigned value = i;
      for (unsigned digit = 0; digit < 4; ++digit) {
        path[10u - digit] = (char)('0' + value % 10u);
        value /= 10u;
      }
      put(path, "", 0);
    }
    return;
  }
  if (full >= 2) {
    char path[1400] = {0};
    unsigned at = 0, depth = full == 2 ? 128u : full == 4 ? 129u : 16u;
    unsigned component = full == 3 ? 80u : 1u;
    for (unsigned level = 0; level < depth; ++level) {
      path[at++] = '/';
      for (unsigned i = 0; i < component; ++i)
        path[at++] = 'd';
      path[at] = 0;
      mkdir_at(path);
    }
    return;
  }
  mkdir_at("/Documents");
  mkdir_at("/Documents/empty");
  static const ax_u8 ordinary[] = "hello\0ordinary";
  put("/Documents/\xc3\xbf", ordinary, sizeof ordinary - 1u);
  ax_u8 data[1024] = {0};
  for (unsigned i = 0; i < 512; ++i)
    data[i] = (ax_u8)i;
  data[512] = 'x';
  put("/Documents/\xc4\x80", data, 513);
  put("/Documents/\xf0\x90\x80\x80", "surrogate", 9);
  char name[267] = "/Documents/";
  for (unsigned i = 11; i < sizeof name - 1u; ++i)
    name[i] = 'x';
  name[sizeof name - 1u] = 0;
  put(name, "long", 4);
  put("/A", "a", 1);
  put("/b", "", 0);
  mkdir_at("/System");
  mkdir_at("/System/Maintenance");
  mkdir_at("/System/Maintenance/0000000d-0102030405060708090a0b0c0d0e0f10");
  mkdir_at(CAPTURE);
  axl_zero(data, sizeof data);
  put(CAPTURE "/request0.axc", data, 512);
  put(CAPTURE "/authorization1.axc", data, 1024);
  put(CAPTURE "/tree.axt", "covered", 7);
}
static void request_for(FILE* source, int full) {
  request = (struct ax_msc_tree_request){0};
  request.context.sequence = 13;
  request.context.sectors = SECTORS;
  for (unsigned i = 0; i < 16; ++i)
    request.context.nonce[i] = (ax_u8)(i + 1);
  for (unsigned i = 0; i < 32; ++i)
    request.context.native_sha256[i] = (ax_u8)(i + 1);
  if (full == 1) {
    request.slot_count = 2;
    request.slots[0] = (struct ax_msc_tree_slot){1, 0, 512};
    request.slots[1] = (struct ax_msc_tree_slot){2, 1, 1024};
  }
  assert(fread(request.expected, 1, 192, source) == 192);
  request.observe = observe;
}
static ax_status verify(struct ax_msc_tree_report* report) {
  struct ax_msc_tree_request original = request;
  unsigned old_live = live, old_used = used, old_writes = writes;
  ax_status status = ax_msc_tree_verify(volume, &request, report);
  request = original;
  assert(used == old_used && live == old_live && writes == old_writes);
  assert(!memcmp(media, saved, MEDIA_BYTES));
  assert(report->complete == (status == AX_OK));
  return status;
}
static ax_u32 payload_offset(const char* path) {
  FIL file = {0};
  assert(f_open(&file, path, FA_READ) == FR_OK);
  assert(f_size(&file) && file.obj.sclust >= 2);
  ax_u32 sector = file.obj.fs->database + (file.obj.sclust - 2u) * file.obj.fs->csize;
  assert(f_close(&file) == FR_OK);
  assert(sector < SECTORS);
  return AX_EXCHANGE_HEADER_BYTES + sector * 512u;
}
static void changed_source(void) {
  struct ax_msc_tree_report report;
  unsigned offset = payload_offset("/Documents/\xc3\xbf");
  unsigned old_live = live, old_used = used, old_writes = writes;
  observer_change_offset = offset;
  assert(ax_msc_tree_verify(volume, &request, &report) == AX_E_TYPE);
  assert(!observer_change_offset && !report.complete);
  assert(live == old_live && used == old_used && writes == old_writes);
  media[offset] ^= 1;
  assert(!memcmp(media, saved, MEDIA_BYTES));

  /* Only the contents of an exact, predeclared, existing control leaf may
   * change; the ordinary tree.axt alongside it is still hashed. */
  offset = payload_offset(CAPTURE "/request0.axc");
  media[offset] ^= 1;
  assert(ax_msc_tree_verify(volume, &request, &report) == AX_OK && report.complete);
  media[offset] ^= 1;
  assert(live == old_live && used == old_used && writes == old_writes);
  assert(!memcmp(media, saved, MEDIA_BYTES));
  offset = payload_offset(CAPTURE "/tree.axt");
  media[offset] ^= 1;
  assert(ax_msc_tree_verify(volume, &request, &report) == AX_E_TYPE && !report.complete);
  media[offset] ^= 1;
  assert(live == old_live && used == old_used && writes == old_writes);
  assert(!memcmp(media, saved, MEDIA_BYTES));
}
static void ownership_failures(int full) {
  struct ax_msc_tree_report report;
  struct ax_exchange_read_access access;
  assert(ax_exchange_read_begin(volume, &access) == AX_OK);
  struct ax_exchange_read_access copied = access;
  assert(ax_exchange_read_begin(volume, &access) == AX_E_BUSY);
  assert(!memcmp(&access, &copied, sizeof access));
  assert(ax_exchange_read_end(volume, &copied) == AX_E_BUSY);
  void* lfn = ff_memalloc(512);
  assert(lfn && ax_exchange_read_end(volume, &access) == AX_E_BUSY);
  ff_memfree(lfn);
  assert(ax_exchange_read_end(volume, &access) == AX_OK);
  struct ax_exchange_dir* directory = 0;
  assert(ax_exchange_dir_open(volume, "/", &directory) == AX_OK);
  assert(verify(&report) == AX_E_BUSY);
  assert(ax_exchange_dir_close(directory) == AX_OK);
  if (full == 1) {
    struct ax_exchange_file* file = 0;
    assert(ax_exchange_file_open(volume, "/A", AX_EXCHANGE_OPEN_READ, &file) == AX_OK);
    assert(verify(&report) == AX_E_BUSY);
    assert(ax_exchange_file_close(file) == AX_OK);
  }
  assert(ax_exchange_host_begin(volume) == AX_OK);
  axl_copy(saved, media, MEDIA_BYTES);
  assert(verify(&report) == AX_E_BUSY);
  assert(ax_exchange_host_eject(volume) == AX_OK);
  axl_copy(saved, media, MEDIA_BYTES);
  assert(verify(&report) == AX_E_BUSY);
  assert(ax_exchange_host_end(volume) == AX_OK);
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);
  axl_copy(saved, media, MEDIA_BYTES);
  assert(verify(&report) == AX_E_DIRTY);
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_eject(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);
  axl_copy(saved, media, MEDIA_BYTES);
}
static void failures(int full) {
  struct ax_msc_tree_report report;
  unsigned original_allocations = allocations, original_reads = reads;
  request.expected[0] ^= 1;
  assert(verify(&report) == AX_E_TYPE);
  assert(allocations == original_allocations && reads == original_reads);
  request.expected[0] ^= 1;
  static const unsigned rejected_words[] = {8,  12, 16, 20, 24, 28, 32, 36,  40,
                                            44, 48, 52, 60, 68, 72, 88, 120, 184};
  for (unsigned i = 0; i < sizeof rejected_words / sizeof *rejected_words; ++i) {
    struct ax_msc_tree_request correct = request;
    request.expected[rejected_words[i]] ^= 1u;
    axl_w32(request.expected + 188, ~axl_crc(~0u, request.expected, 188));
    assert(verify(&report) != AX_OK);
    request = correct;
  }
  struct ax_msc_tree_request correct = request;
  unsigned old_observers = observer_calls;
  request.expected[152] ^= 1u;
  axl_w32(request.expected + 188, ~axl_crc(~0u, request.expected, 188));
  assert(verify(&report) == AX_E_TYPE && observer_calls == old_observers);
  request = correct;
  request.slot_count = 7;
  assert(verify(&report) != AX_OK);
  request = correct;
  request.slots[5].role = 1;
  assert(verify(&report) == AX_E_ARGUMENT);
  request = correct;
  axl_w32(request.expected + 56, SECTORS * 512u + 1u);
  axl_w32(request.expected + 188, ~axl_crc(~0u, request.expected, 188));
  assert(verify(&report) == AX_E_RANGE);
  request = correct;
  ownership_failures(full);
  sync_reenter = 2;
  assert(verify(&report) == AX_OK && !sync_reenter);
  if (full == 1)
    changed_source();
  for (unsigned i = 1; i <= 2; ++i) {
    fail_allocate = i;
    assert(verify(&report) == AX_E_RESOURCE);
  }
  fail_allocate = 0;
  fail_sync = 1;
  assert(verify(&report) == AX_E_IO);
  fail_sync = 2;
  assert(verify(&report) == AX_E_IO);
  fail_sync = 0;
  /* An empty, already cached root need not perform a physical read. Reopen
   * first so this is a real failing backend mount read, not a dormant fault. */
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  fail_read = 1;
  assert(verify(&report) != AX_OK);
  fail_read = 0;
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  fault_directory_close = 1;
  assert(verify(&report) == AX_E_IO);
  fault_directory_close = 0;
  if (full == 1) {
    for (unsigned i = 1; i <= 4; ++i) {
      fault_name = i;
      assert(verify(&report) == AX_E_TYPE);
    }
    for (unsigned i = 5; i <= 6; ++i) {
      fault_name = i;
      assert(verify(&report) == AX_E_RANGE);
    }
    fault_name = 0;
    fault_close = 1;
    assert(verify(&report) == AX_E_IO);
    fault_close = 0;
    fault_short_read = 1;
    assert(verify(&report) == AX_E_IO);
    fault_short_read = 0;
  }
  observer_fail = 1;
  assert(verify(&report) == AX_E_CANCELLED);
  observer_fail = 0;
  assert(ax_exchange_close(volume) == AX_OK);
  assert(!live && !used);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  media[AX_EXCHANGE_HEADER_BYTES] ^= 0xffu;
  /* Remove all plausible boot signatures so readonly mount deterministically
   * fails; the fixture byte is restored only after checking no backend write. */
  ax_u8 old_signature = media[AX_EXCHANGE_HEADER_BYTES + 510];
  media[AX_EXCHANGE_HEADER_BYTES + 510] = 0;
  unsigned old_writes = writes;
  assert(ax_msc_tree_verify(volume, &request, &report) != AX_OK);
  assert(writes == old_writes && !report.complete && live == 1);
  media[AX_EXCHANGE_HEADER_BYTES] ^= 0xffu;
  media[AX_EXCHANGE_HEADER_BYTES + 510] = old_signature;
  assert(ax_exchange_close(volume) == AX_OK);
  assert(!live && !used);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  assert(verify(&report) == AX_OK);
}
static void save_stats(const char* path, const struct ax_msc_tree_report* report,
                       ax_status status) {
  FILE* stats = fopen(path, "w");
  assert(stats);
  /* Fixed format and integer-only fixture data; host libc has no Annex K. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  assert(fprintf(stats,
                 "{\"complete\":%s,\"status\":%d,\"workspace_bytes\":%u,\"lfn_bytes\":%u,"
                 "\"additional_peak_bytes\":%u,\"directory_steps\":%u,"
                 "\"sector_reads\":%u,\"file_read_bytes\":%u,\"source_writes\":0,"
                 "\"physical_device\":false}\n",
                 status == AX_OK ? "true" : "false", status, report->workspace_bytes,
                 report->lfn_bytes, peak - baseline_used, report->directory_steps,
                 report->sector_reads, report->file_read_bytes) > 0);
  assert(fclose(stats) == 0);
}
int main(int argc, char** argv) {
  assert(argc == 5 || (argc == 6 && strcmp(argv[5], "readonly") == 0));
  int readonly = argc == 6;
  assert(argv[1][0] >= '0' && argv[1][0] <= '5' && !argv[1][1]);
  int full = argv[1][0] - '0';
  media = calloc(1, MEDIA_BYTES);
  saved = malloc(MEDIA_BYTES);
  assert(media && saved);
  fixture(full);
  FILE* source = fopen(argv[2], "rb");
  assert(source);
  request_for(source, full);
  assert(fclose(source) == 0);
  if (readonly) {
    unsigned old_writes = writes;
    assert(ax_exchange_close(volume) == AX_OK);
    struct ax_exchange_inspect_report inspection;
    assert(ax_exchange_open_readonly(&backend, &inspection, &volume) == AX_OK);
    assert(writes == old_writes);
  }
  axl_copy(saved, media, MEDIA_BYTES);
  baseline_used = used;
  peak = used;
  before_writes = writes;
  emitted = fopen(argv[3], "wb");
  assert(emitted);
  observer_reenter = readonly ? 0u : 1u;
  observer_mutate = 1;
  struct ax_msc_tree_report report;
  ax_status result = verify(&report);
  if (result && full < 4) {
    /* Fixed format and bounded integer diagnostics; host libc has no Annex K. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    fprintf(stderr, "native tree status %d, steps %u, read bytes %u\n", result,
            report.directory_steps, report.file_read_bytes);
  }
  if (full >= 4)
    assert(result == AX_E_RANGE && !observer_calls && writes == before_writes);
  else
    assert(result == AX_OK && observer_calls && writes == before_writes);
  assert(fclose(emitted) == 0);
  emitted = 0;
  save_stats(argv[4], &report, result);
  if (full < 4 && !readonly)
    failures(full);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(!live && !used);
  free(saved);
  free(media);
  return 0;
}
