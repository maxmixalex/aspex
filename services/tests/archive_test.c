/* Production FAT archive writer with real FatFs and owned-resource cleanup.
 * Raw original enumeration and USB worker handoff have independent ARM gates. */
#include "ax_diagnostic.h"
#include "ax_exchange.h"
#include "ax_msc_archive.h"
#include "ax_uninstall.h"
#include "ax_sha256.h"
#include "ax_usb_msc.h"
#include "ax_storage_view.h"
#include "stock_services.h"
#include "private.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static ax_u8* media;
static const ax_u32 media_bytes = AX_EXCHANGE_HEADER_BYTES + 8192u * 512u;
static unsigned live, opened, transfers, syncs, view_draws;
static unsigned write_calls, largest_write, backend_reads, backend_writes;
static unsigned buffer_fault_kind, buffer_fault_bytes, buffer_fault_prefix;
static int buffer_fault_mode;
static int record_write_fault, record_write_large_only;
static unsigned injected_write_faults;
static int fail_allocate, fail_read, fail_write, fail_sync, corrupt_read;
static int fail_identity_busy, after_rename_fault;
static int quiet_owned, quiet_begin_busy, quiet_end_busy;
static unsigned quiet_begins, quiet_ends;
static struct ax_exchange* mounted;
static struct ax_service_scope scope;
static struct ax_diagnostic_context diagnostic;
static struct ax_boot_cold_context cold;
static const struct ax_msc_archive_begin* begin;
static struct ax_uninstall_chunk frame;
#define CAPTURE_PATH "/System/Maintenance/00000009-01000000000000000000000000000000"
static const char stream_path[] = CAPTURE_PATH "/native.axs";
static const char complete_path[] = CAPTURE_PATH "/complete.axc";
#define V3_CAPTURE_PATH "/System/Maintenance/00000009-02000000000000000000000000000000"
static const char v3_stream_path[] = V3_CAPTURE_PATH "/native.axs";
static const char v3_complete_path[] = V3_CAPTURE_PATH "/complete.axc";

static void* allocate(ax_u32 bytes) {
  if (fail_allocate)
    return 0;
  void* pointer = malloc(bytes);
  if (pointer)
    live++;
  return pointer;
}
static void release(void* pointer) {
  assert(pointer && live);
  live--;
  free(pointer);
}
static ax_status read_at(void* context, ax_u32 offset, void* data, ax_u32 bytes) {
  (void)context;
  assert(offset <= media_bytes && bytes <= media_bytes - offset);
  backend_reads++;
  if (fail_read)
    return AX_E_IO;
  axl_copy(data, media + offset, bytes);
  if (corrupt_read && bytes && offset >= AX_EXCHANGE_HEADER_BYTES)
    ((ax_u8*)data)[0] ^= 1;
  return AX_OK;
}
static ax_status write_at(void* context, ax_u32 offset, const void* data, ax_u32 bytes) {
  (void)context;
  assert(offset <= media_bytes && bytes <= media_bytes - offset);
  backend_writes++;
  if (fail_write)
    return AX_E_IO;
  axl_copy(media + offset, data, bytes);
  return AX_OK;
}
static ax_status sync_at(void* context) {
  (void)context;
  syncs++;
  return fail_sync ? AX_E_IO : AX_OK;
}
static ax_u32 size_at(void* context) {
  (void)context;
  return media_bytes;
}
static const struct ax_exchange_backend backend = {0,       read_at,  write_at, sync_at,
                                                   size_at, allocate, release};
static const struct ax_resource_backend resources = {.allocate = allocate, .release = release};
ax_status ax_exchange_stock_open(ax_u32 sectors, struct ax_exchange** out) {
  assert(!sectors && !mounted);
  opened++;
  ax_status status = ax_exchange_open(&backend, out);
  if (!status)
    mounted = *out;
  return status;
}
ax_status ax_usb_msc_quiet_begin(void) {
  assert(!quiet_owned);
  quiet_begins++;
  if (quiet_begin_busy) {
    quiet_owned = quiet_begin_busy == 2;
    return AX_E_BUSY;
  }
  quiet_owned = 1;
  return AX_OK;
}
ax_status ax_usb_msc_quiet_end(void) {
  assert(!mounted); /* FAT closes before restoring any original callback. */
  quiet_ends++;
  if (quiet_owned && quiet_end_busy) {
    quiet_end_busy--;
    return AX_E_BUSY;
  }
  quiet_owned = 0;
  return AX_OK;
}
ax_status ax_exchange_stock_close(struct ax_exchange* volume) {
  assert(volume == mounted);
  ax_status status = ax_exchange_close(volume);
  if (status != AX_E_BUSY)
    mounted = 0;
  return status;
}
ax_status ax_exchange_stock_identity(struct ax_exchange* volume,
                                     struct ax_exchange_stock_identity* out) {
  assert(volume == mounted);
  if (fail_identity_busy)
    return AX_E_BUSY;
  struct ax_exchange_status state;
  ax_status status = ax_exchange_get_status(volume, &state);
  if (status)
    return status;
  if (state.owner != AX_EXCHANGE_OWNER_DEVICE || state.dirty)
    return AX_E_DIRTY;
  if (state.open_files || state.open_directories)
    return AX_E_BUSY;
  *out = (struct ax_exchange_stock_identity){.backing_bytes = media_bytes,
                                             .sector_count = state.sector_count,
                                             .volume_generation = state.generation};
  const char* name = "ASPEXUSB.DAT";
  for (ax_u32 i = 0; name[i]; ++i)
    out->name[i] = (ax_u8)name[i];
  return AX_OK;
}
ax_status __real_ax_exchange_rename(struct ax_exchange*, const char*, const char*);
ax_status __real_ax_exchange_file_write(struct ax_exchange_file*, const void*, ax_u32, ax_u32*);
ax_status __wrap_ax_exchange_file_write(struct ax_exchange_file* file, const void* data,
                                        ax_u32 bytes, ax_u32* written) {
  assert(bytes <= 8192);
  write_calls++;
  if (bytes > largest_write)
    largest_write = bytes;
  ax_u32 requested = bytes;
  int inject =
      record_write_fault && (!record_write_large_only ||
                             bytes == AX_MSC_ARCHIVE_FRAME_BYTES + AX_MSC_ARCHIVE_PAYLOAD_BYTES);
  if (buffer_fault_kind == 8192 && bytes != 8192)
    inject = 0;
  if (inject) {
    if (buffer_fault_kind)
      assert(bytes == buffer_fault_bytes);
    assert(bytes > 1);
    assert(++injected_write_faults == 1);
    if (record_write_fault == 1)
      requested = 0;
    if (record_write_fault == 2)
      requested =
          bytes > AX_MSC_ARCHIVE_FRAME_BYTES + 17 ? AX_MSC_ARCHIVE_FRAME_BYTES + 17 : bytes - 1;
  }
  ax_status status = __real_ax_exchange_file_write(file, data, requested, written);
  if (!status && inject && record_write_fault == 3)
    *written = bytes + 1;
  return status;
}
ax_status __wrap_ax_exchange_rename(struct ax_exchange* volume, const char* source,
                                    const char* destination) {
  ax_status status = __real_ax_exchange_rename(volume, source, destination);
  if (!status && after_rename_fault) {
    assert(!strcmp(destination, complete_path));
    fail_sync = after_rename_fault == 1;
    corrupt_read = after_rename_fault == 2;
  }
  return status;
}
ax_status ax_storage_transfer(void* context) {
  assert(quiet_owned && context == &scope && scope.path_volume == mounted);
  struct ax_exchange_status state;
  assert(ax_exchange_get_status(mounted, &state) == AX_OK);
  assert(!state.open_files && !state.open_directories && !state.dirty);
  transfers++;
  assert(ax_exchange_host_begin(mounted) == AX_OK);
  assert(ax_exchange_host_eject(mounted) == AX_OK);
  return ax_exchange_host_end(mounted);
}
ax_status ax_storage_session(void* context, ax_u32 sectors,
                             const struct ax_storage_presenter* presenter) {
  assert(!sectors && presenter && presenter->size == sizeof(*presenter) && presenter->draw);
  const struct ax_storage_view view = {sizeof(view), AX_STORAGE_VIEW_USB, AX_STORAGE_VIEW_FULL, 0,
                                       0};
  presenter->draw(presenter->context, &view);
  return ax_storage_transfer(context);
}
static void presented(void* context, const struct ax_storage_view* view) {
  assert(context == &view_draws && view && view->size == sizeof(*view) &&
         view->phase == AX_STORAGE_VIEW_USB && view->flags == AX_STORAGE_VIEW_FULL);
  ++view_draws;
}
static void setup_version(ax_u32 version) {
  assert(!mounted && !live && !quiet_owned);
  fail_allocate = fail_read = fail_write = fail_sync = corrupt_read = 0;
  fail_identity_busy = after_rename_fault = 0;
  quiet_begin_busy = quiet_end_busy = 0;
  quiet_begins = quiet_ends = 0;
  opened = transfers = syncs = view_draws = 0;
  write_calls = largest_write = backend_reads = backend_writes = 0;
  buffer_fault_kind = buffer_fault_bytes = buffer_fault_prefix = 0;
  buffer_fault_mode = 0;
  record_write_fault = record_write_large_only = 0;
  injected_write_faults = 0;
  media = calloc(1, media_bytes);
  assert(media && ax_exchange_format(&backend, 8192) == AX_OK);
  ax_resource_scope_begin(&scope, AX_BOOT_MAINTENANCE_APP_ID, &resources);
  scope.paths = &ax_exchange_resources;
  cold = (struct ax_boot_cold_context){.magic = AX_BOOT_COLD_CONTEXT_MAGIC,
                                       .bytes = sizeof(cold),
                                       .format = 1,
                                       .origin = AX_BOOT_ORIGIN_PRIMARY_RESTORE,
                                       .mode = AX_BOOT_MAINTENANCE_ARCHIVE_ONLY,
                                       .sequence = 9,
                                       .helper_bytes = 4096,
                                       .helper_version = version,
                                       .intent_phase = AX_BOOT_MAINTENANCE_ENTERED};
  cold.nonce[0] = cold.helper_sha256[0] = 1;
  assert(ax_platform_archive_context(&scope, &cold, &diagnostic) == AX_OK);
  assert(diagnostic.startup == &cold && !opened && !mounted);
  assert(diagnostic.bytes ==
         (version >= 0x30002u ? sizeof(diagnostic) : AX_DIAGNOSTIC_CONTEXT_V1_BYTES));
  assert((diagnostic.transfer_view != 0) == (version >= 0x30002u));
  if (diagnostic.transfer_view) {
    const struct ax_storage_presenter presenter = {sizeof(presenter), &view_draws, presented};
    assert(diagnostic.transfer_view(diagnostic.context, &presenter) == AX_E_BUSY);
    assert(!view_draws);
  }
  assert(diagnostic.transfer(diagnostic.context) == AX_E_BUSY && !transfers);
}
static void setup(void) {
  setup_version(0x30000u);
}
static void cleanup(ax_status expected) {
  fail_read = fail_write = fail_sync = corrupt_read = 0;
  assert(ax_platform_archive_end(&diagnostic) == expected);
  assert(!diagnostic.context && !diagnostic.magic);
  assert(ax_services_end(&scope) == AX_OK && !mounted && !live && !quiet_owned);
  free(media);
  media = 0;
}
static void start(void) {
  assert(diagnostic.begin(diagnostic.context, &begin) == AX_OK && begin);
  assert(quiet_owned && quiet_begins == 1 && opened == 1 && mounted &&
         begin->backing_bytes == media_bytes && begin->sectors == 8192);
  assert(begin->name_bytes == 24 &&
         begin->crc32 == ~axl_crc(0xffffffffu, (const ax_u8*)begin, 252));
  const struct ax_msc_archive_begin* borrowed = begin;
  assert(diagnostic.begin(diagnostic.context, &begin) == AX_E_BUSY && !begin);
  /* The failed repeated call does not revoke the originally borrowed begin. */
  begin = borrowed;
  frame = (struct ax_uninstall_chunk){
      .magic = 0x31434d41, .type = 6, .size = 400, .bytes = 400, .attributes = 2};
  frame.magic += (diagnostic.format - 1u) * 0x01000000u;
  assert(diagnostic.emit(diagnostic.context, &frame) == AX_OK);
  frame = (struct ax_uninstall_chunk){
      .magic = 0x31434d41, .type = 7, .size = 96, .bytes = 96, .attributes = 1, .sequence = 1};
  frame.magic += (diagnostic.format - 1u) * 0x01000000u;
  axl_copy(frame.data, &cold, sizeof(cold));
  assert(diagnostic.emit(diagnostic.context, &frame) == AX_OK);
  frame.sequence = 2;
}
static void name_file(const char* name, ax_u32 bytes) {
  ax_u32 sequence = frame.sequence, index = frame.index;
  frame = (struct ax_uninstall_chunk){.magic = 0x31434d41,
                                      .type = 1,
                                      .index = index,
                                      .size = bytes,
                                      .attributes = 0x20,
                                      .sequence = sequence};
  for (ax_u32 i = 0; name[i]; ++i) {
    frame.name[i] = (ax_u8)name[i];
    frame.name_bytes += 2;
  }
}
static void exclusion(void) {
  name_file("ASPEXUSB.DAT", media_bytes);
  frame.type = 8;
  assert(diagnostic.emit(diagnostic.context, &frame) == AX_OK);
  frame.sequence++;
  frame.index++;
}
static void ordinary(void) {
  name_file("My note.hpnote", 4097);
  frame.bytes = 4096;
  for (ax_u32 i = 0; i < frame.bytes; ++i)
    frame.data[i] = (ax_u8)i;
  unsigned before = write_calls;
  assert(diagnostic.emit(diagnostic.context, &frame) == AX_OK);
  /* Bound synchronous commits for the large-record path; a 512-byte loop
   * previously committed ten times for this one 4 KiB original-file chunk. */
  assert(write_calls - before <= 2 && largest_write > AX_MSC_ARCHIVE_PAYLOAD_BYTES);
  frame.sequence++;
  frame.offset = 4096;
  frame.bytes = 1;
  frame.data[0] = 0xA5;
  assert(diagnostic.emit(diagnostic.context, &frame) == AX_OK);
  frame.sequence++;
  frame.index++;
  name_file("empty.hpprgm", 0);
  assert(diagnostic.emit(diagnostic.context, &frame) == AX_OK);
  frame.sequence++;
  frame.index++;
}
static void ending(void) {
  frame.type = 2;
  frame.size = frame.offset = frame.bytes = frame.name_bytes = frame.attributes = 0;
  axl_zero(frame.name, sizeof(frame.name));
  assert(diagnostic.emit(diagnostic.context, &frame) == AX_OK);
}
static void export_file(const char* path, const char* destination) {
  struct ax_exchange_file* file = 0;
  assert(ax_exchange_file_open(mounted, path, AX_PATH_READ, &file) == AX_OK);
  FILE* host = fopen(destination, "wb");
  assert(host);
  ax_u8 chunk[512];
  ax_u32 count;
  do {
    assert(ax_exchange_file_read(file, chunk, sizeof(chunk), &count) == AX_OK);
    assert(fwrite(chunk, 1, count, host) == count);
  } while (count);
  assert(!fclose(host) && ax_exchange_file_close(file) == AX_OK);
}
static ax_status replay_frames(const char* input) {
  FILE* source = fopen(input, "rb");
  assert(source);
  ax_status status = AX_OK;
  ax_u32 serialized = sizeof(*begin) + 2 * AX_MSC_ARCHIVE_FRAME_BYTES + 400 + 96;
  ax_u32 empty_start = 0;
  while (!status && !feof(source) && !ferror(source)) {
    axl_zero(&frame, sizeof(frame));
    size_t bytes = fread(&frame, 1, AX_MSC_ARCHIVE_FRAME_BYTES, source);
    if (!bytes)
      break;
    assert(bytes == AX_MSC_ARCHIVE_FRAME_BYTES);
    if (frame.bytes && frame.bytes <= sizeof(frame.data))
      assert(fread(frame.data, 1, frame.bytes, source) == frame.bytes);
    unsigned before = write_calls;
    if (buffer_fault_kind == frame.type) {
      ax_u32 capacity = frame.type == 19 ? 8192 : 1024;
      ax_u32 first = frame.type == 19 ? 0 : empty_start;
      buffer_fault_bytes = (serialized - first) % capacity;
      buffer_fault_prefix = serialized - buffer_fault_bytes;
      assert(buffer_fault_bytes > 1);
      record_write_fault = buffer_fault_mode;
    }
    if (frame.type == 19)
      empty_start = serialized;
    status = diagnostic.emit(diagnostic.context, &frame);
    if (status == AX_E_TYPE) {
      if (diagnostic.format == 4 && (frame.type == 19 || frame.type == 20)) {
        /* A scope boundary may flush only its previously accepted prefix. */
        struct ax_exchange_info info;
        assert(write_calls - before <= 1);
        assert(ax_exchange_stat(mounted, v3_stream_path, &info) == AX_OK);
        assert(info.size <= serialized);
      } else {
        assert(write_calls == before);
      }
    }
    if (!status)
      serialized += AX_MSC_ARCHIVE_FRAME_BYTES + frame.bytes;
  }
  assert(!ferror(source) && !fclose(source));
  return status;
}
static int replay_v2(const char* input, const char* stream_output, const char* complete_output,
                     int reject, int ui) {
  setup_version(ui ? 0x30002u : 0x30001u);
  assert(diagnostic.format == 2);
  start();
  assert(begin->format == 2 && begin->magic[7] == '2');
  ax_status status = replay_frames(input);
  struct ax_exchange_info info;
  if (reject) {
    assert(status == AX_E_TYPE);
    unsigned before = write_calls;
    assert(diagnostic.emit(diagnostic.context, &frame) == status && write_calls == before);
    assert(diagnostic.finish(diagnostic.context, AX_OK) == status);
    assert(diagnostic.transfer(diagnostic.context) == status && !transfers);
    assert(ax_exchange_stat(mounted, complete_path, &info) == AX_E_NOT_FOUND);
    cleanup(status);
    return 0;
  }
  assert(!status && diagnostic.finish(diagnostic.context, AX_OK) == AX_OK);
  assert(ax_exchange_stat(mounted, complete_path, &info) == AX_OK && info.size == 96);
  export_file(stream_path, stream_output);
  export_file(complete_path, complete_output);
  assert(diagnostic.transfer(diagnostic.context) == AX_OK && transfers == 1);
  if (ui) {
    const struct ax_storage_presenter presenter = {sizeof(presenter), &view_draws, presented};
    assert(diagnostic.transfer_view(diagnostic.context, &presenter) == AX_OK);
    assert(view_draws == 1 && transfers == 2);
  }
  cleanup(AX_OK);
  return 0;
}
struct file_identity {
  ax_u8 digest[32];
  ax_u32 bytes;
};
static struct file_identity file_identity(const char* path) {
  struct ax_exchange_file* file = 0;
  assert(ax_exchange_file_open(mounted, path, AX_PATH_READ, &file) == AX_OK);
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  struct file_identity result = {0};
  ax_u8 chunk[512];
  ax_u32 count;
  do {
    assert(ax_exchange_file_read(file, chunk, sizeof(chunk), &count) == AX_OK);
    ax_sha256_update(&hash, chunk, count);
    result.bytes += count;
  } while (count);
  ax_sha256_end(&hash, result.digest);
  assert(ax_exchange_file_close(file) == AX_OK);
  return result;
}
static void same_file_identity(const char* path, const struct file_identity* expected) {
  struct file_identity actual = file_identity(path);
  assert(actual.bytes == expected->bytes &&
         !memcmp(actual.digest, expected->digest, sizeof(actual.digest)));
}
static int replay_v3(char** arguments) {
  const char* mode = arguments[1];
  unsigned fault_kind = 0;
  int fault_mode = 0;
  const char prefix[] = "--v4-fault-";
  int fault = !strncmp(mode, prefix, sizeof(prefix) - 1);
  if (fault) {
    const char* value = mode + sizeof(prefix) - 1;
    if (!strncmp(value, "19-", 3)) {
      fault_kind = 19;
      value += 3;
    } else if (!strncmp(value, "20-", 3)) {
      fault_kind = 20;
      value += 3;
    } else {
      assert(!strncmp(value, "8192-", 5));
      fault_kind = 8192;
      value += 5;
    }
    assert(value[0] >= '1' && value[0] <= '3' && !value[1]);
    fault_mode = value[0] - '0';
    mode = "--v4";
  }
  int tree = !strncmp(mode, "--v4", 4);
  if (tree)
    mode = !strcmp(mode, "--v4")              ? "--v3"
           : !strcmp(mode, "--v4-reject")     ? "--v3-reject"
           : !strcmp(mode, "--v4-incomplete") ? "--v3-incomplete"
                                              : "invalid";
  int reject = !strcmp(mode, "--v3-reject"), incomplete = !strcmp(mode, "--v3-incomplete"),
      cancel = !strcmp(mode, "--v3-cancel"), abandon = !strcmp(mode, "--v3-abandon");
  assert(!strcmp(mode, "--v3") || reject || incomplete || cancel || abandon);
  /* Keep a previously sealed archive on the same real FAT volume throughout
   * the next capture. Reformatting between attempts would miss data loss. */
  setup();
  start();
  exclusion();
  ordinary();
  ending();
  assert(diagnostic.finish(diagnostic.context, AX_OK) == AX_OK);
  struct file_identity old_stream = file_identity(stream_path);
  struct file_identity old_complete = file_identity(complete_path);
  assert(ax_platform_archive_end(&diagnostic) == AX_OK);
  assert(ax_services_end(&scope) == AX_OK && !mounted && !live && !quiet_owned);
  opened = transfers = view_draws = quiet_begins = quiet_ends = 0;
  ax_resource_scope_begin(&scope, AX_BOOT_MAINTENANCE_APP_ID, &resources);
  scope.paths = &ax_exchange_resources;
  cold.helper_version = tree ? 0x30004u : 0x30003u;
  cold.nonce[0] = 2;
  assert(ax_platform_archive_context(&scope, &cold, &diagnostic) == AX_OK);
  assert(diagnostic.bytes == sizeof(diagnostic) && diagnostic.format == (tree ? 4u : 3u) &&
         diagnostic.transfer_view);
  unsigned first_write = write_calls, first_read = backend_reads;
  unsigned first_backend_write = backend_writes, first_sync = syncs;
  largest_write = 0;
  start();
  if (fault) {
    buffer_fault_kind = fault_kind;
    buffer_fault_mode = fault_mode;
    if (fault_kind == 8192) {
      buffer_fault_bytes = 8192;
      record_write_fault = fault_mode;
    }
  }
  assert(begin->format == (tree ? 4u : 3u) &&
         !memcmp(begin->magic, tree ? "AXMSCAP4" : "AXMSCAP3", 8));
  ax_status status = replay_frames(arguments[2]);
  ax_status expected = fault    ? (fault_mode < 3 ? AX_E_NO_SPACE : AX_E_IO)
                       : reject ? AX_E_TYPE
                       : cancel ? AX_E_CANCELLED
                                : AX_E_IO;
  const struct ax_storage_presenter presenter = {sizeof(presenter), &view_draws, presented};
  struct ax_exchange_info info;
  if (fault || reject || incomplete || cancel || abandon) {
    assert(status == (fault ? expected : reject ? AX_E_TYPE : AX_OK));
    if (fault) {
      assert(injected_write_faults == 1);
      record_write_fault = 0;
      ax_u32 committed = fault_mode == 1   ? 0
                         : fault_mode == 3 ? buffer_fault_bytes
                         : buffer_fault_bytes > AX_MSC_ARCHIVE_FRAME_BYTES + 17
                             ? AX_MSC_ARCHIVE_FRAME_BYTES + 17
                             : buffer_fault_bytes - 1;
      assert(ax_exchange_stat(mounted, v3_stream_path, &info) == AX_OK);
      assert(info.size == buffer_fault_prefix + committed);
    }
    if (reject || fault) {
      unsigned before = write_calls;
      assert(diagnostic.emit(diagnostic.context, &frame) == expected && write_calls == before);
    }
    if (!abandon) {
      unsigned before = write_calls;
      assert(diagnostic.finish(diagnostic.context, cancel ? AX_E_CANCELLED : AX_OK) == expected);
      if (fault)
        assert(write_calls == before && injected_write_faults == 1);
    }
    ax_status denied = abandon ? AX_E_BUSY : expected;
    assert(diagnostic.transfer(diagnostic.context) == denied && !transfers);
    assert(diagnostic.transfer_view(diagnostic.context, &presenter) == denied && !view_draws);
    assert(ax_exchange_stat(mounted, v3_complete_path, &info) == AX_E_NOT_FOUND);
  } else {
    expected = AX_OK;
    assert(status == AX_OK && diagnostic.finish(diagnostic.context, AX_OK) == AX_OK);
    assert(ax_exchange_stat(mounted, v3_complete_path, &info) == AX_OK && info.size == 96);
    assert(diagnostic.transfer_view(diagnostic.context, &presenter) == AX_OK);
    assert(transfers == 1 && view_draws == 1);
  }
  printf("archive metrics: writes=%u reads=%u backend_writes=%u syncs=%u largest=%u\n",
         write_calls - first_write, backend_reads - first_read,
         backend_writes - first_backend_write, syncs - first_sync, largest_write);
  same_file_identity(stream_path, &old_stream);
  same_file_identity(complete_path, &old_complete);
  /* Discard every owned handle/cache, then mount the same backing bytes again.
   * All exported bytes below are independent FAT readback after teardown. */
  assert(ax_platform_archive_end(&diagnostic) == expected);
  assert(ax_services_end(&scope) == AX_OK && !mounted && !live && !quiet_owned);
  assert(ax_usb_msc_quiet_begin() == AX_OK);
  assert(ax_exchange_stock_open(0, &mounted) == AX_OK);
  same_file_identity(stream_path, &old_stream);
  same_file_identity(complete_path, &old_complete);
  export_file(stream_path, arguments[5]);
  export_file(complete_path, arguments[6]);
  export_file(v3_stream_path, arguments[3]);
  if (expected == AX_OK) {
    export_file(v3_complete_path, arguments[4]);
  } else {
    assert(ax_exchange_stat(mounted, v3_complete_path, &info) == AX_E_NOT_FOUND);
    assert(ax_exchange_stat(mounted, V3_CAPTURE_PATH "/complete.tmp", &info) == AX_E_NOT_FOUND);
  }
  assert(ax_exchange_stock_close(mounted) == AX_OK && !mounted && !live);
  assert(ax_usb_msc_quiet_end() == AX_OK && !quiet_owned);
  free(media);
  media = 0;
  puts("archive v3 sink: real FatFs write/remount/readback, old archive retained, owned cleanup "
       "PASS");
  return 0;
}
int main(int argc, char** argv) {
  if (argc == 7)
    return replay_v3(argv);
  if (argc == 5) {
    assert(!strcmp(argv[1], "--v2") || !strcmp(argv[1], "--v2-reject") ||
           !strcmp(argv[1], "--v2-ui"));
    return replay_v2(argv[2], argv[3], argv[4], !strcmp(argv[1], "--v2-reject"),
                     !strcmp(argv[1], "--v2-ui"));
  }
  assert(argc == 3);
  setup();
  start();
  exclusion();
  ordinary();
  ending();
  assert(diagnostic.finish(diagnostic.context, AX_OK) == AX_OK);
  struct ax_exchange_info info;
  assert(ax_exchange_stat(mounted, complete_path, &info) == AX_OK && info.size == 96);
  export_file(stream_path, argv[1]);
  export_file(complete_path, argv[2]);
  assert(diagnostic.transfer(diagnostic.context) == AX_OK && transfers == 1);
  assert(diagnostic.transfer(diagnostic.context) == AX_OK && transfers == 2);
  assert(diagnostic.finish(diagnostic.context, AX_OK) == AX_E_BUSY);
  assert(ax_platform_archive_end(&diagnostic) == AX_OK);
  assert(ax_platform_archive_context(&scope, &cold, &diagnostic) == AX_OK);
  assert(diagnostic.begin(diagnostic.context, &begin) == AX_E_EXISTS);
  assert(ax_exchange_stat(mounted, complete_path, &info) == AX_OK && info.size == 96);
  cleanup(AX_E_EXISTS);

  setup();
  struct ax_diagnostic_context unavailable = {0};
  fail_allocate = 1;
  assert(ax_platform_archive_context(&scope, &cold, &unavailable) == AX_E_RESOURCE);
  assert(!unavailable.context && !opened && !mounted);
  fail_allocate = 0;
  unsigned owned = live;
  cold.helper_version = 0x30005u;
  assert(ax_platform_archive_context(&scope, &cold, &unavailable) == AX_E_ABI);
  assert(!unavailable.context && !opened && !mounted && live == owned && !quiet_begins);
  cold.helper_version = 0x30000u;
  cleanup(AX_OK); /* Cancellation before EXPORT creates no FAT file or mount. */
  assert(!quiet_begins && !quiet_ends);
  setup();
  quiet_begin_busy = 1;
  assert(diagnostic.begin(diagnostic.context, &begin) == AX_E_BUSY && !begin);
  assert(!mounted && !opened && !quiet_owned);
  cleanup(AX_E_UNAVAILABLE);
  assert(quiet_begins == 1 && quiet_ends == 1);
  setup();
  quiet_begin_busy = 2; /* Partial handoff still needs a deferred restoration. */
  quiet_end_busy = 1;
  assert(diagnostic.begin(diagnostic.context, &begin) == AX_E_BUSY && !begin);
  assert(!mounted && !opened && quiet_owned);
  assert(ax_platform_archive_end(&diagnostic) == AX_E_BUSY && diagnostic.context);
  cleanup(AX_E_UNAVAILABLE);
  assert(quiet_begins == 1 && quiet_ends == 2);
  setup();
  start();
  exclusion();
  ordinary();
  ending();
  assert(diagnostic.finish(diagnostic.context, AX_OK) == AX_OK);
  quiet_end_busy = 1;
  assert(ax_platform_archive_end(&diagnostic) == AX_E_BUSY);
  assert(diagnostic.context && !scope.path_volume && !mounted && quiet_owned && live);
  cleanup(AX_OK);
  assert(quiet_ends == 2);
  setup();
  fail_identity_busy = 1;
  assert(diagnostic.begin(diagnostic.context, &begin) == AX_E_BUSY && !begin);
  assert(diagnostic.finish(diagnostic.context, AX_E_BUSY) == AX_E_BUSY);
  /* The capture error is no longer an instruction to retain the writer. */
  cleanup(AX_E_UNAVAILABLE);
  setup();
  start();
  cleanup(AX_E_IO); /* Interrupted helper leaves a partial stream, no receipt. */
  for (unsigned mutation = 0; mutation < 10; ++mutation) {
    setup();
    start();
    exclusion();
    name_file("ordinary.hpnote", 1);
    frame.bytes = 1;
    switch (mutation) {
    case 0:
      frame.sequence++;
      break;
    case 1:
      frame.index++;
      break;
    case 2:
      frame.offset = 1;
      break;
    case 3:
      frame.bytes = 4097;
      break;
    case 4:
      frame.name_bytes = 519;
      break;
    case 5:
      frame.attributes = 0x10;
      break;
    case 6:
      frame.type = 8;
      break;
    case 7:
      frame.name[1] = 0;
      break;
    case 8:
      frame.status = AX_E_IO;
      break;
    case 9:
      frame.size = 0xffffffffu;
      break;
    }
    assert(diagnostic.emit(diagnostic.context, &frame) == AX_E_TYPE);
    assert(diagnostic.finish(diagnostic.context, AX_OK) == AX_E_TYPE);
    assert(diagnostic.transfer(diagnostic.context) == AX_E_TYPE && !transfers);
    assert(ax_exchange_stat(mounted, complete_path, &info) == AX_E_NOT_FOUND);
    cleanup(AX_E_TYPE);
  }
  for (unsigned fault = 0; fault < 3; ++fault) {
    setup();
    start();
    exclusion();
    ordinary();
    ending();
    fail_sync = fault == 0;
    fail_read = fault == 1;
    corrupt_read = fault == 2;
    ax_status status = diagnostic.finish(diagnostic.context, AX_OK);
    assert(status != AX_OK && diagnostic.transfer(diagnostic.context) == status && !transfers);
    fail_sync = fail_read = corrupt_read = 0;
    assert(ax_exchange_stat(mounted, complete_path, &info) == AX_E_NOT_FOUND);
    cleanup(status);
  }
  for (int fault = 1; fault <= 2; ++fault) {
    setup();
    start();
    exclusion();
    ordinary();
    ending();
    after_rename_fault = fault;
    ax_status status = diagnostic.finish(diagnostic.context, AX_OK);
    assert(status != AX_OK && diagnostic.transfer(diagnostic.context) == status && !transfers);
    fail_sync = corrupt_read = 0;
    /* The candidate was already renamed. An error must still deny transfer;
     * its presence alone never proves complete, durable or authorized data. */
    assert(ax_exchange_stat(mounted, complete_path, &info) == AX_OK && info.size == 96);
    cleanup(status);
  }
  setup();
  start();
  exclusion();
  fail_write = 1;
  name_file("large.dat", 4096);
  frame.bytes = 4096;
  assert(diagnostic.emit(diagnostic.context, &frame) == AX_E_IO);
  assert(diagnostic.finish(diagnostic.context, AX_OK) == AX_E_IO);
  fail_write = 0;
  assert(ax_exchange_stat(mounted, complete_path, &info) == AX_E_NOT_FOUND);
  cleanup(AX_E_IO);
  for (int fault = 1; fault <= 3; ++fault) {
    setup();
    start();
    exclusion();
    /* begin, settings, maintenance and excluded backing are all serialized
     * before the large record, including any still-buffered prefix. */
    ax_u32 prefix = sizeof(*begin) + 3 * AX_MSC_ARCHIVE_FRAME_BYTES + 400 + 96;
    name_file("partial.dat", AX_MSC_ARCHIVE_PAYLOAD_BYTES);
    frame.bytes = AX_MSC_ARCHIVE_PAYLOAD_BYTES;
    record_write_fault = fault;
    record_write_large_only = 1;
    ax_status expected = fault < 3 ? AX_E_NO_SPACE : AX_E_IO;
    assert(diagnostic.emit(diagnostic.context, &frame) == expected);
    assert(injected_write_faults == 1);
    record_write_fault = 0;
    unsigned calls = write_calls;
    assert(diagnostic.emit(diagnostic.context, &frame) == expected && write_calls == calls);
    assert(diagnostic.finish(diagnostic.context, AX_OK) == expected && write_calls == calls);
    assert(diagnostic.transfer(diagnostic.context) == expected && !transfers);
    assert(ax_exchange_stat(mounted, complete_path, &info) == AX_E_NOT_FOUND);
    assert(ax_exchange_stat(mounted, stream_path, &info) == AX_OK);
    ax_u32 committed =
        fault == 1 ? 0
                   : AX_MSC_ARCHIVE_FRAME_BYTES + (fault == 2 ? 17 : AX_MSC_ARCHIVE_PAYLOAD_BYTES);
    assert(info.size == prefix + committed && injected_write_faults == 1);
    cleanup(expected);
  }
  /* A tail short write at finish must never publish completion or retry. */
  for (int fault = 1; fault <= 3; ++fault) {
    setup();
    start();
    exclusion();
    ordinary();
    ending();
    record_write_fault = fault;
    ax_status expected = fault < 3 ? AX_E_NO_SPACE : AX_E_IO;
    assert(diagnostic.finish(diagnostic.context, AX_OK) == expected);
    assert(injected_write_faults == 1);
    record_write_fault = 0;
    unsigned calls = write_calls;
    assert(diagnostic.finish(diagnostic.context, AX_OK) == expected && write_calls == calls);
    assert(diagnostic.transfer(diagnostic.context) == expected && !transfers);
    assert(injected_write_faults == 1 && write_calls == calls);
    assert(ax_exchange_stat(mounted, complete_path, &info) == AX_E_NOT_FOUND);
    cleanup(expected);
  }
  setup();
  assert(ax_exchange_scope_volume(&scope, &mounted) == AX_OK);
  struct ax_exchange_file* filler = 0;
  assert(ax_exchange_file_open(mounted, "/keep.dat", AX_PATH_WRITE | AX_PATH_CREATE, &filler) ==
         AX_OK);
  ax_u8 block[4096] = {0};
  ax_u32 written;
  ax_status fill_status;
  do {
    fill_status = ax_exchange_file_write(filler, block, sizeof(block), &written);
    assert(fill_status == AX_OK || fill_status == AX_E_NO_SPACE);
  } while (!fill_status && written == sizeof(block));
  assert(ax_exchange_file_close(filler) == AX_OK);
  assert(ax_exchange_stat(mounted, "/keep.dat", &info) == AX_OK && info.size > 1024 * 1024);
  ax_u32 preserved = info.size;
  ax_status full = diagnostic.begin(diagnostic.context, &begin);
  assert(full == AX_E_NO_SPACE);
  assert(ax_exchange_stat(mounted, "/keep.dat", &info) == AX_OK && info.size == preserved);
  assert(!transfers);
  cleanup(AX_E_NO_SPACE);
  puts("archive sink: bounded FAT output, independent readback, no partial publication, cleanup "
       "PASS");
  return 0;
}
