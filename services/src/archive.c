#include "ax_diagnostic.h"
#include "ax_exchange.h"
#include "ax_msc_archive.h"
#include "ax_uninstall.h"
#include "ax_sha256.h"
#include "ax_transfer.h"
#include "ax_usb_msc.h"
#include "stock_services.h"
#include "private.h"
#include "archive_v2.h"
#include "archive_tree.h"
#include <stddef.h>
#if defined(ASPEX_MAINTENANCE_MODULE)
#include "maintenance_imports.h"
#endif

struct archive_writer {
  struct ax_service_scope* scope;
  struct ax_exchange* volume;
  struct ax_exchange_file* file;
  struct ax_msc_archive_begin begin;
  struct ax_sha256 hash;
  union {
    struct ax_archive_v2_writer v2;
    struct ax_archive_tree_writer tree;
    /* Capture is sealed before phase 2. Reuse its retired parser workspace
     * for sequential readback instead of adding another allocation or stack
     * buffer. FatFs can then read complete backing-file clusters per call. */
    ax_u8 readback[4096];
  } records;
  char directory[80], stream_path[96], complete_path[96];
  ax_u32 phase, stream_bytes, frames, files, excluded, file_offset, file_size, attributes;
  ax_u32 name_bytes, alias, in_file, ended;
  ax_u16 name[260];
  ax_status error;
  ax_u32 pending_bytes;
  ax_u8 pending[1024];
};
#define ARCHIVE_WRITE_BYTES 8192u
_Static_assert(sizeof(struct archive_writer) <= 16384, "bounded archive writer");
_Static_assert(sizeof(((struct ax_archive_tree_writer*)0)->empty_visited) == ARCHIVE_WRITE_BYTES,
               "idle empty-chain bitmap is the bounded stream buffer");
_Static_assert(AX_MSC_ARCHIVE_FRAME_BYTES + AX_MSC_ARCHIVE_PAYLOAD_BYTES <= ARCHIVE_WRITE_BYTES,
               "each wire record fits the bounded storage write");
_Static_assert(offsetof(struct ax_uninstall_chunk, data) == AX_MSC_ARCHIVE_FRAME_BYTES,
               "archive frame header");
_Static_assert(sizeof(struct ax_uninstall_chunk) ==
                   AX_MSC_ARCHIVE_FRAME_BYTES + AX_MSC_ARCHIVE_PAYLOAD_BYTES,
               "archive frame is one bounded contiguous record");

static int equal(const void* first, const void* second, ax_u32 bytes) {
  const ax_u8 *a = first, *b = second;
  for (ax_u32 i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static ax_status failed(struct archive_writer* writer, ax_status status) {
  if (status && !writer->error)
    writer->error = status;
  return writer->error;
}
static void append(char* path, const char* text) {
  while (*path)
    ++path;
  while ((*path++ = *text++)) {
  }
}
static ax_status make_parent(struct ax_exchange* volume, const char* path) {
  ax_status status = ax_exchange_mkdir(volume, path);
  if (status == AX_E_EXISTS) {
    struct ax_exchange_info info;
    status = ax_exchange_stat(volume, path, &info);
    if (!status && !(info.attributes & AX_EXCHANGE_ATTRIBUTE_DIRECTORY))
      status = AX_E_NOT_DIR;
  }
  return status;
}
static ax_status write_all(struct ax_exchange_file* file, const void* data, ax_u32 bytes) {
  if (bytes > ARCHIVE_WRITE_BYTES)
    return AX_E_RANGE;
  /* Each bounded batch retains the complete exchange transaction. A short
   * committed prefix still fails capture; it is never retried or published. */
  ax_u32 written = 0;
  ax_status status = ax_exchange_file_write(file, data, bytes, &written);
  if (status)
    return status;
  return written == bytes ? AX_OK : (written < bytes ? AX_E_NO_SPACE : AX_E_IO);
}
static ax_u8* stream_buffer(struct archive_writer* writer, ax_u32* capacity) {
  *capacity = sizeof(writer->pending);
  if (writer->begin.format == 4) {
    const struct ax_archive_tree_writer* tree = &writer->records.tree;
    if (tree->depth > AX_ARCHIVE_TREE_MAX_DEPTH + 1u)
      return 0;
    if (!tree->depth || !tree->nodes[tree->depth - 1u].is_empty) {
      *capacity = sizeof(writer->records.tree.empty_visited);
      return writer->records.tree.empty_visited;
    }
  }
  return writer->pending;
}
static ax_status flush_stream(struct archive_writer* writer) {
  if (writer->error)
    return writer->error;
  if (!writer->pending_bytes)
    return AX_OK;
  ax_u32 capacity;
  ax_u8* buffer = stream_buffer(writer, &capacity);
  if (!buffer || writer->pending_bytes > capacity)
    return failed(writer, AX_E_TYPE);
  ax_status status = write_all(writer->file, buffer, writer->pending_bytes);
  if (!status)
    writer->pending_bytes = 0;
  return failed(writer, status);
}
static ax_status write_stream(struct archive_writer* writer, const void* data, ax_u32 bytes) {
  if (bytes > 0x7fffffffu - writer->stream_bytes)
    return failed(writer, AX_E_RANGE);
  ax_u32 capacity;
  ax_u8* buffer = stream_buffer(writer, &capacity);
  if (!buffer || writer->pending_bytes > capacity)
    return failed(writer, AX_E_TYPE);
  ax_status status = AX_OK;
  if (bytes >= capacity) {
    /* Keep a large validated record as one write after the pending prefix. */
    status = flush_stream(writer);
    if (!status)
      status = write_all(writer->file, data, bytes);
  } else {
    const ax_u8* source = data;
    ax_u32 left = bytes;
    while (left && !status) {
      ax_u32 count = capacity - writer->pending_bytes;
      if (count > left)
        count = left;
      axl_copy(buffer + writer->pending_bytes, source, count);
      writer->pending_bytes += count;
      source += count;
      left -= count;
      if (writer->pending_bytes == capacity)
        status = flush_stream(writer);
    }
  }
  if (status)
    return failed(writer, status);
  ax_sha256_update(&writer->hash, data, bytes);
  writer->stream_bytes += bytes;
  return AX_OK;
}
static ax_status begin_archive(void* context, const struct ax_msc_archive_begin** output) {
  struct archive_writer* writer = context;
  if (!writer || !output)
    return AX_E_ARGUMENT;
  *output = 0;
  if (writer->phase || writer->error)
    return writer->error ? writer->error : AX_E_BUSY;
  writer->phase = 1;
  /* Stop the original HID/OTG worker before either mounting FAT or opening
   * an original file. A UI pause alone does not stop its event dispatcher. */
  ax_status status = ax_usb_msc_quiet_begin();
  if (!status)
    status = ax_exchange_scope_volume(writer->scope, &writer->volume);
  struct ax_exchange_stock_identity identity;
  if (!status)
    status = ax_exchange_stock_identity(writer->volume, &identity);
  if (status)
    return failed(writer, status);
  writer->begin.backing_bytes = identity.backing_bytes;
  writer->begin.sectors = identity.sector_count;
  writer->begin.volume_generation = identity.volume_generation;
  writer->begin.selector_generation = identity.selector_generation;
  writer->begin.backing_bank = identity.bank;
  for (ax_u32 i = 0; i < 32 && identity.name[i]; ++i) {
    if (identity.name[i] == 0xffffu || i == 31)
      return failed(writer, AX_E_TYPE);
    writer->begin.backing_name[i] = identity.name[i];
    writer->begin.name_bytes += 2;
  }
  if (!writer->begin.name_bytes)
    return failed(writer, AX_E_TYPE);
  writer->begin.crc32 = ~axl_crc(0xffffffffu, (const ax_u8*)&writer->begin, 252);
  status = make_parent(writer->volume, "/System");
  if (!status)
    status = make_parent(writer->volume, "/System/Maintenance");
  if (!status)
    status = ax_exchange_mkdir(writer->volume, writer->directory);
  if (!status)
    status =
        ax_exchange_file_open(writer->volume, writer->stream_path,
                              AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_EXCLUSIVE, &writer->file);
  if (status)
    return failed(writer, status);
  ax_sha256_begin(&writer->hash);
  status = write_stream(writer, &writer->begin, sizeof(writer->begin));
  if (!status)
    *output = &writer->begin;
  return status;
}
static int same_file(const struct archive_writer* writer, const struct ax_uninstall_chunk* frame) {
  return writer->name_bytes == frame->name_bytes && writer->file_size == frame->size &&
         writer->attributes == frame->attributes &&
         equal(writer->name, frame->name, frame->name_bytes);
}
static void remember_file(struct archive_writer* writer, const struct ax_uninstall_chunk* frame) {
  writer->name_bytes = frame->name_bytes;
  writer->file_size = frame->size;
  writer->attributes = frame->attributes;
  axl_copy(writer->name, frame->name, frame->name_bytes);
}
static int accept_frame(struct archive_writer* writer, const struct ax_uninstall_chunk* frame) {
  if (writer->begin.format == 4) {
    if (!ax_archive_tree_accept(&writer->records.tree, &writer->begin, frame))
      return 0;
    writer->files = writer->records.tree.files;
    writer->excluded = writer->records.tree.excluded;
    writer->ended = writer->records.tree.ended;
    return 1;
  }
  if (writer->begin.format >= 2) {
    if (!ax_archive_v2_accept(&writer->records.v2, &writer->begin, frame))
      return 0;
    writer->files = writer->records.v2.files;
    writer->excluded = writer->records.v2.excluded;
    writer->ended = writer->records.v2.ended;
    return 1;
  }
  if (frame->magic != 0x31434d41u || frame->sequence != writer->frames || frame->status ||
      frame->bytes > AX_MSC_ARCHIVE_PAYLOAD_BYTES || frame->name_bytes > 510 ||
      (frame->name_bytes & 1u) || writer->ended)
    return 0;
  if (writer->frames < 2) {
    if (frame->index || frame->name_bytes || frame->offset)
      return 0;
    if (!writer->frames)
      return frame->type == 6 && frame->size == 400 && frame->bytes == 400 &&
             frame->attributes == 2;
    return frame->type == 7 && frame->size == 96 && frame->bytes == 96 && frame->attributes == 1 &&
           equal(frame->data, &writer->begin.context, 96);
  }
  if (frame->index != writer->files)
    return 0;
  if (frame->type == 2) {
    if (frame->bytes || frame->name_bytes || writer->in_file || writer->alias ||
        writer->excluded != 1)
      return 0;
    writer->ended = 1;
    return 1;
  }
  if (writer->files >= AX_MSC_ARCHIVE_MAX_FILES || !frame->name_bytes ||
      frame->size > 0x7fffffffu || frame->attributes > 255 || (frame->attributes & 0x18u))
    return 0;
  for (ax_u32 i = 0; i < frame->name_bytes / 2; ++i)
    if (!frame->name[i])
      return 0;
  if (frame->type == AX_MSC_ARCHIVE_EXCLUDED_FRAME) {
    if (writer->in_file || writer->alias || writer->excluded || frame->bytes || frame->offset ||
        frame->size != writer->begin.backing_bytes ||
        frame->name_bytes != writer->begin.name_bytes ||
        !equal(frame->name, writer->begin.backing_name, frame->name_bytes))
      return 0;
    writer->excluded++;
    writer->files++;
    return 1;
  }
  if (frame->type == 4) {
    if (writer->alias || writer->in_file || frame->offset || !frame->bytes || frame->bytes > 30 ||
        (frame->bytes & 1u))
      return 0;
    writer->alias = 1;
    remember_file(writer, frame);
    return 1;
  }
  if (frame->type != 1 || frame->offset != writer->file_offset || frame->offset > frame->size ||
      frame->bytes > frame->size - frame->offset || (!frame->bytes && frame->size))
    return 0;
  /* The active file may appear only as the explicit exclusion record. */
  if (frame->name_bytes == writer->begin.name_bytes &&
      equal(frame->name, writer->begin.backing_name, frame->name_bytes))
    return 0;
  if (writer->in_file || writer->alias) {
    if (!same_file(writer, frame))
      return 0;
  } else
    remember_file(writer, frame);
  writer->alias = 0;
  writer->in_file = 1;
  writer->file_offset += frame->bytes;
  if (writer->file_offset == frame->size) {
    writer->in_file = 0;
    writer->file_offset = 0;
    writer->files++;
  }
  return 1;
}
static ax_status emit_frame(void* context, const struct ax_uninstall_chunk* frame) {
  struct archive_writer* writer = context;
  if (!writer || !frame)
    return AX_E_ARGUMENT;
  if (writer->error)
    return writer->error;
  if (writer->phase != 1 || !writer->file)
    return failed(writer, AX_E_TYPE);
  /* The parser claims its bitmap on empty-scope entry and retires it on exit.
   * Drain the current buffer before either transition, even for a rejected
   * boundary frame. Only the already-validated prefix can be committed here. */
  if (writer->begin.format == 4 && (frame->type == 19 || frame->type == 20)) {
    ax_status status = flush_stream(writer);
    if (status)
      return status;
  }
  if (!accept_frame(writer, frame))
    return failed(writer, AX_E_TYPE);
  ax_status status = write_stream(writer, frame, AX_MSC_ARCHIVE_FRAME_BYTES + frame->bytes);
  if (!status)
    writer->frames++;
  return status;
}
static ax_status verify_file(struct archive_writer* writer, const char* path, ax_u32 expected_bytes,
                             const ax_u8 expected[32]) {
  struct ax_exchange_file* file = 0;
  ax_status status = ax_exchange_file_open(writer->volume, path, AX_PATH_READ, &file);
  ax_u32 bytes = 0;
  if (!status)
    status = ax_exchange_file_size(file, &bytes);
  if (!status && bytes != expected_bytes)
    status = AX_E_IO;
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_u8* buffer = writer->records.readback;
  ax_u8 digest[32];
  for (ax_u32 at = 0; !status && at < bytes;) {
    ax_u32 count = bytes - at, got = 0;
    if (count > sizeof(writer->records.readback))
      count = sizeof(writer->records.readback);
    status = ax_exchange_file_read(file, buffer, count, &got);
    if (!status && count != got)
      status = AX_E_IO;
    if (!status)
      ax_sha256_update(&hash, buffer, got);
    at += got;
  }
  if (!status) {
    ax_u32 count = 0;
    status = ax_exchange_file_read(file, buffer, 1, &count);
    if (!status && count)
      status = AX_E_IO;
  }
  ax_sha256_end(&hash, digest);
  if (!status && !equal(digest, expected, sizeof(digest)))
    status = AX_E_IO;
  if (file) {
    ax_status closed = ax_exchange_file_close(file);
    if (!status)
      status = closed;
  }
  return status;
}
static ax_status finish_archive(void* context, ax_status operation) {
  struct archive_writer* writer = context;
  if (!writer)
    return AX_E_ARGUMENT;
  if (writer->phase != 1)
    return writer->error ? writer->error : AX_E_BUSY;
  failed(writer, operation);
  if (!writer->ended)
    failed(writer, AX_E_IO);
  if (!writer->error)
    flush_stream(writer);
  writer->phase = 2;
  if (writer->file) {
    failed(writer, ax_exchange_file_close(writer->file));
    writer->file = 0;
  }
  if (writer->volume)
    failed(writer, ax_exchange_sync(writer->volume));
  if (writer->error)
    return writer->error;
  struct ax_msc_archive_complete complete = {.magic = {'A', 'X', 'M', 'S', 'E', 'N', 'D', '1'},
                                             .format = writer->begin.format,
                                             .bytes = sizeof(complete),
                                             .stream_bytes = writer->stream_bytes,
                                             .frame_count = writer->frames,
                                             .original_file_count = writer->files,
                                             .flags = AX_MSC_ARCHIVE_ONLY,
                                             .sequence = writer->begin.context.sequence};
  complete.magic[7] = (uint8_t)('0' + writer->begin.format);
  axl_copy(complete.nonce, writer->begin.context.nonce, sizeof(complete.nonce));
  ax_sha256_end(&writer->hash, complete.stream_sha256);
  ax_status status =
      verify_file(writer, writer->stream_path, writer->stream_bytes, complete.stream_sha256);
  complete.crc32 = ~axl_crc(0xffffffffu, (const ax_u8*)&complete, 92);
  struct ax_sha256 hash;
  ax_u8 digest[32];
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, &complete, sizeof(complete));
  ax_sha256_end(&hash, digest);
  char temporary[96] = {0};
  append(temporary, writer->directory);
  append(temporary, "/complete.tmp");
  struct ax_exchange_file* file = 0;
  if (!status)
    status = ax_exchange_file_open(writer->volume, temporary,
                                   AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_EXCLUSIVE, &file);
  if (!status)
    status = write_all(file, &complete, sizeof(complete));
  if (file) {
    ax_status closed = ax_exchange_file_close(file);
    if (!status)
      status = closed;
  }
  if (!status)
    status = ax_exchange_sync(writer->volume);
  if (!status)
    status = verify_file(writer, temporary, sizeof(complete), digest);
  if (!status)
    status = ax_exchange_rename(writer->volume, temporary, writer->complete_path);
  if (!status)
    status = ax_exchange_sync(writer->volume);
  if (!status)
    status = verify_file(writer, writer->complete_path, sizeof(complete), digest);
  if (!status)
    writer->phase = 3;
  return failed(writer, status);
}
static ax_status transfer_archive_view(void* context, const struct ax_storage_presenter* view) {
  struct archive_writer* writer = context;
  if (!writer)
    return AX_E_ARGUMENT;
  if (writer->error || writer->phase != 3 || writer->file)
    return writer->error ? writer->error : AX_E_BUSY;
  return view ? ax_storage_session(writer->scope, 0, view) : ax_storage_transfer(writer->scope);
}
static ax_status transfer_archive(void* context) {
  return transfer_archive_view(context, 0);
}
ax_status ax_platform_archive_context(struct ax_service_scope* scope,
                                      const struct ax_boot_cold_context* cold,
                                      struct ax_diagnostic_context* output) {
  if (!ax_resource_scope(scope) || !cold || !output)
    return AX_E_ARGUMENT;
  *output = (struct ax_diagnostic_context){0};
  if (cold->helper_version < 0x30000u || cold->helper_version > 0x30004u)
    return AX_E_ABI;
  struct archive_writer* writer = ax_app_mem_alloc(scope, sizeof(*writer));
  if (!writer)
    return AX_E_RESOURCE;
  *writer = (struct archive_writer){0};
  writer->scope = scope;
  writer->begin = (struct ax_msc_archive_begin){.magic = {'A', 'X', 'M', 'S', 'C', 'A', 'P', '1'},
                                                .format = AX_MSC_ARCHIVE_FORMAT,
                                                .bytes = AX_MSC_ARCHIVE_BEGIN_BYTES,
                                                .frame_header_bytes = AX_MSC_ARCHIVE_FRAME_BYTES,
                                                .max_payload = AX_MSC_ARCHIVE_PAYLOAD_BYTES,
                                                .flags = AX_MSC_ARCHIVE_ONLY,
                                                .revision = AX_TARGET_REVISION,
                                                .exclude_reason = AX_MSC_ARCHIVE_EXCLUDE_ACTIVE};
  /* The owned allocation cannot alias the caller's live cold context. Copy it
   * after initialization rather than spilling another 96-byte value to stack. */
  writer->begin.context = *cold;
  if (cold->helper_version >= 0x30001u) {
    writer->begin.format = cold->helper_version == 0x30004u   ? 4u
                           : cold->helper_version == 0x30003u ? 3u
                                                              : 2u;
    writer->begin.magic[7] = (uint8_t)('0' + writer->begin.format);
  }
  append(writer->directory, "/System/Maintenance/");
  static const char hex[] = "0123456789abcdef";
  /* The component binds both values; collision is an explicit conflict,
   * never permission to reuse old output. */
  ax_u32 at = sizeof("/System/Maintenance/") - 1u;
  for (ax_u32 i = 0; i < 8; ++i)
    writer->directory[at++] = hex[(cold->sequence >> (28 - 4 * i)) & 15u];
  writer->directory[at++] = '-';
  for (ax_u32 i = 0; i < 16; ++i) {
    writer->directory[at++] = hex[cold->nonce[i] >> 4];
    writer->directory[at++] = hex[cold->nonce[i] & 15];
  }
  append(writer->stream_path, writer->directory);
  append(writer->stream_path, "/native.axs");
  append(writer->complete_path, writer->directory);
  append(writer->complete_path, "/complete.axc");
  *output = (struct ax_diagnostic_context){
      AX_DIAGNOSTIC_CONTEXT_MAGIC,
      cold->helper_version >= 0x30002u ? sizeof(*output) : AX_DIAGNOSTIC_CONTEXT_V1_BYTES,
      writer->begin.format,
      0,
      cold,
      writer,
      begin_archive,
      emit_frame,
      finish_archive,
      transfer_archive,
      cold->helper_version >= 0x30002u ? transfer_archive_view : 0};
  return AX_OK;
}
ax_status ax_platform_archive_end(struct ax_diagnostic_context* context) {
  if (!context || context->magic != AX_DIAGNOSTIC_CONTEXT_MAGIC || !context->context)
    return AX_E_ARGUMENT;
  struct archive_writer* writer = context->context;
  if (writer->file) {
    failed(writer, ax_exchange_file_close(writer->file));
    writer->file = 0;
    failed(writer, AX_E_IO);
  }
  if (writer->volume) {
    ax_status closed = ax_exchange_stock_close(writer->volume);
    if (closed == AX_E_BUSY)
      return closed;
    writer->volume = 0;
    writer->scope->path_volume = 0;
    failed(writer, closed);
  }
  if (writer->phase) {
    /* A failed begin can still need a deferred restore. With no owned lease
     * end is idempotent; never resume HID while FAT still has live handles. */
    ax_status restored = ax_usb_msc_quiet_end();
    if (restored == AX_E_BUSY)
      return restored;
    failed(writer, restored);
  }
  ax_status status = writer->error;
  ax_status freed = ax_app_mem_free(writer->scope, writer);
  *context = (struct ax_diagnostic_context){0};
  /* BUSY is reserved for teardown that still owns live callbacks/resources.
   * A capture which was refused as busy has now ended and must not ask the
   * caller to retry a cleared context. */
  if (status == AX_E_BUSY)
    status = AX_E_UNAVAILABLE;
  return status ? status : freed;
}
