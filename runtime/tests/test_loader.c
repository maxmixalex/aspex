/* Host contracts only. The ARM entry stub aborts, so these tests cannot be
 * mistaken for native execution in the original operating system. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ax_loader.h"
#define TEST_FILE_BYTES 131072u
#define TEST_FILES 64u
struct file {
  unsigned char data[TEST_FILE_BYTES];
  unsigned n, present;
};
struct fd {
  unsigned used, file, pos, write;
};
struct fixture {
  struct file files[TEST_FILES];
  struct fd fds[16];
  unsigned allocs, opens, closes, publishes, fail_file, fail_after, partial, fail_alloc, fail_close,
      fail_publish, syncs, fail_sync;
  unsigned truncate_opens, allocation_limit;
  unsigned long long fail_open_mask, fail_read_mask, fail_close_mask;
};
static unsigned assertions;
static _Noreturn void check_failed(unsigned line, const char* expression) {
  /* Fixed format string; output goes to a stream, not a caller-sized buffer.
   * The host libc has no optional C11 Annex K fprintf_s. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  fprintf(stderr, "FAIL line %u: %s\n", line, expression);
  exit(1);
}
#define CHECK(x)                                                                                   \
  do {                                                                                             \
    ++assertions;                                                                                  \
    if (!(x))                                                                                      \
      check_failed(__LINE__, #x);                                                                  \
  } while (0)
static unsigned index_of(uint32_t id) {
  if (id == AXL_STAGE_BANK1)
    return 59;
  if (id == AXL_STAGE_JOURNAL0)
    return 60;
  if (id == AXL_STAGE_JOURNAL1)
    return 61;
  if (id == AXL_DIRECTORY0)
    return 62;
  if (id == AXL_DIRECTORY1)
    return 63;
  CHECK(id < 59);
  return id;
}
static int32_t opened(void* p, uint32_t id, int write) {
  struct fixture* f = p;
  unsigned file = index_of(id), h;
  if (!write && (f->fail_open_mask & (1ull << file)))
    return -77;
  if (!write && !f->files[file].present)
    return AXL_E_NOFILE;
  for (h = 1; h < 16; h++)
    if (!f->fds[h].used)
      break;
  CHECK(h < 16);
  f->fds[h] = (struct fd){1, file, 0, (unsigned)write};
  if (write) {
    f->files[file].present = 1;
    f->files[file].n = 0;
    f->truncate_opens++;
  }
  f->opens++;
  return (int32_t)h;
}
static int32_t reading(void* p, int32_t fd, void* buffer, uint32_t n) {
  struct fixture* f = p;
  struct fd* d = &f->fds[fd];
  struct file* file = &f->files[d->file];
  CHECK(d->used && !d->write);
  if (f->fail_read_mask & (1ull << d->file))
    return -77;
  if (n > file->n - d->pos)
    n = file->n - d->pos;
  if (f->partial && n > f->partial)
    n = f->partial;
  /* The fixture clamps n to the live file prefix and the requested capacity. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(buffer, file->data + d->pos, n);
  d->pos += n;
  return (int32_t)n;
}
static int32_t writing(void* p, int32_t fd, const void* buffer, uint32_t n) {
  struct fixture* f = p;
  struct fd* d = &f->fds[fd];
  struct file* file = &f->files[d->file];
  CHECK(d->used && d->write);
  if (d->file == f->fail_file) {
    if (d->pos >= f->fail_after)
      return -1;
    if (n > f->fail_after - d->pos)
      n = f->fail_after - d->pos;
  }
  if (f->partial && n > f->partial)
    n = f->partial;
  if (d->pos > sizeof(file->data) || n > sizeof(file->data) - d->pos)
    return -1;
  /* The preceding subtraction checks the entire destination range. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(file->data + d->pos, buffer, n);
  d->pos += n;
  file->n = d->pos;
  return (int32_t)n;
}
static int32_t closed(void* p, int32_t fd) {
  struct fixture* f = p;
  unsigned file = f->fds[fd].file;
  CHECK(f->fds[fd].used);
  f->fds[fd].used = 0;
  f->closes++;
  return (f->fail_close || (f->fail_close_mask & (1ull << file))) ? -1 : 0;
}
static void* allocated(void* p, uint32_t n) {
  struct fixture* f = p;
  if (f->fail_alloc || (f->allocation_limit && n > f->allocation_limit))
    return 0;
  void* v = malloc(n);
  if (v)
    f->allocs++;
  return v;
}
static void released(void* p, void* v) {
  struct fixture* f = p;
  CHECK(f->allocs > 0);
  f->allocs--;
  free(v);
}
static int32_t published(void* p, void* v, uint32_t n) {
  struct fixture* f = p;
  CHECK(v && n);
  f->publishes++;
  return f->fail_publish ? AXL_E_RESOURCE : 0;
}
static int32_t storage_synced(void* p) {
  struct fixture* f = p;
  /* A barrier must not precede the write/validation handles' closes. */
  for (unsigned h = 1; h < 16; ++h)
    CHECK(!f->fds[h].used);
  ++f->syncs;
  return f->fail_sync ? -77 : 0;
}
static int32_t negotiate(uint32_t a, uint32_t b, uint32_t c, uint32_t d) {
  return a == 1 && b <= AX_ABI_MINOR && c == AX_TARGET_REVISION && !(d & ~AXL_CAPS) ? 0 : -1;
}
int32_t axl_native_call(uintptr_t a, const struct ax_api* b, const struct ax_call* c,
                        struct ax_result* d, uintptr_t e, struct axl_trace* f) {
  (void)a;
  (void)b;
  (void)c;
  (void)d;
  (void)e;
  (void)f;
  abort();
}
static struct ax_api api = {.magic = AX_API_MAGIC,
                            .major = 1,
                            .minor = AX_ABI_MINOR,
                            .size = sizeof(struct ax_api),
                            .firmware_revision = AX_TARGET_REVISION,
                            .capabilities = AXL_CAPS,
                            .negotiate = negotiate};
static uint32_t get(const unsigned char* p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static void put(unsigned char* p, uint32_t v) {
  p[0] = (unsigned char)v;
  p[1] = (unsigned char)(v >> 8);
  p[2] = (unsigned char)(v >> 16);
  p[3] = (unsigned char)(v >> 24);
}
static uint32_t crc(const struct file* p) {
  uint32_t c = ~0u, i, j;
  for (i = 0; i < p->n; i++) {
    c ^= p->data[i];
    for (j = 0; j < 8; j++)
      c = (c >> 1) ^ ((0u - (c & 1u)) & 0xEDB88320u);
  }
  return ~c;
}
static void rechecksum(struct file* p) {
  put(p->data + 84, 0);
  put(p->data + 84, crc(p));
}
static void record_checksum(struct file* p) {
  put(p->data + 36, 0);
  put(p->data + 36, crc(p));
}
static struct file fixture_app(void) {
  struct file f = {.n = 152, .present = 1};
  unsigned char* p = f.data;
  /* Fixed binary fields fit the statically allocated TEST_FILE_BYTES array. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(p, "AXF5APP", 7);
  p[8] = 1;
  p[10] = 128;
  put(p + 12, 0x50926);
  put(p + 16, 0x10003);
  put(p + 20, AXL_PLATFORM);
  put(p + 24, 0x10003);
  put(p + 28, 3);
  put(p + 32, 0x10000);
  put(p + 36, 1);
  put(p + 40, 16);
  put(p + 44, 4);
  put(p + 48, 4);
  put(p + 52, 8);
  put(p + 56, 8);
  put(p + 64, 2);
  put(p + 68, 1024);
  put(p + 76, 1048);
  put(p + 80, 1);
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(p + 88, "RelocationFixture", 17);
  put(p + 128, 0xe12fff1e);
  put(p + 132, 0x31415926);
  put(p + 136, 4);
  put(p + 140, 16);
  put(p + 144, 8);
  put(p + 148, 12);
  rechecksum(&f);
  return f;
}
struct source_fixture {
  const struct file* file;
  int fail;
  unsigned calls, bytes, highest_end, fail_call, short_call;
  unsigned previous_offset, backward_seeks, largest_read;
};
static int32_t read_source(void* context, uint32_t offset, void* out, uint32_t bytes) {
  struct source_fixture* source = context;
  ++source->calls;
  source->bytes += bytes;
  if (source->calls > 1 && offset < source->previous_offset)
    ++source->backward_seeks;
  source->previous_offset = offset;
  if (bytes > source->largest_read)
    source->largest_read = bytes;
  if (offset + bytes > source->highest_end)
    source->highest_end = offset + bytes;
  if (source->fail || source->calls == source->fail_call || offset > source->file->n ||
      bytes > source->file->n - offset)
    return -1;
  if (source->calls == source->short_call && bytes)
    --bytes;
  for (uint32_t index = 0; index < bytes; ++index)
    ((unsigned char*)out)[index] = source->file->data[offset + index];
  return (int32_t)bytes;
}
static struct file disk_file(const char* path) {
  struct file f = {.present = 1};
  FILE* s = fopen(path, "rb");
  CHECK(s);
  f.n = (unsigned)fread(f.data, 1, sizeof(f.data), s);
  CHECK(feof(s));
  CHECK(fclose(s) == 0);
  return f;
}
static void clean(struct fixture* f) {
  CHECK(f->allocs == 0);
  CHECK(f->opens == f->closes);
}
static void rejection(struct fixture* f, const struct axl_io* io, const struct file* b,
                      int expected) {
  struct axl_image im = {0};
  unsigned previous = f->publishes;
  f->files[1] = *b;
  CHECK(axl_load(io, 1, &api, &im) == expected);
  CHECK(!im.allocation && !im.loaded);
  CHECK(f->publishes == previous);
  clean(f);
}
static unsigned staged_index(struct fixture* f) {
  unsigned j = get(f->files[60].data + 8) > get(f->files[61].data + 8) ? 60 : 61;
  return get(f->files[j].data + 12) ? 59 : 1;
}
static void stage(struct fixture* f, const struct axl_io* io, const struct file* b) {
  unsigned i, n;
  struct axl_receipt r;
  CHECK(axl_control(io, &api, AXL_BEGIN, 0, &r) == 0);
  CHECK(axl_put(io, 0, (unsigned)b->data[0] | ((unsigned)b->data[1] << 8)) == 0);
  for (i = 2; i < b->n; i += n) {
    n = b->n - i;
    if (n > 256)
      n = 256;
    CHECK(axl_put_bytes(io, i, b->data + i, n) == 0);
  }
  unsigned index = staged_index(f);
  CHECK(f->files[index].n == b->n);
  CHECK(!memcmp(f->files[index].data, b->data, b->n));
  clean(f);
}
static void journal_failure(struct fixture* f, const struct axl_io* io, unsigned file,
                            unsigned kind) {
  struct axl_receipt reply;
  struct axl_record record, before;
  uint32_t id;
  CHECK(axl_find(io, 1, &before, &id) == 0);
  unsigned truncates = f->truncate_opens, publishes = f->publishes;
  if (kind == 0)
    f->fail_open_mask = 1ull << file;
  else if (kind == 1)
    f->fail_read_mask = 1ull << file;
  else
    f->fail_close_mask = 1ull << file;
  CHECK(axl_find(io, 1, &record, &id) == AXL_E_IO);
  CHECK(axl_control(io, &api, AXL_SEAL, 0, &reply) == AXL_E_IO);
  CHECK(f->truncate_opens == truncates && f->publishes == publishes);
  f->fail_open_mask = f->fail_read_mask = f->fail_close_mask = 0;
  CHECK(axl_find(io, 1, &record, &id) == 0 && record.version == before.version &&
        record.sequence == before.sequence && record.bank == before.bank);
  clean(f);
}
static int32_t visit(void* context, const struct axl_catalog_entry* entry) {
  unsigned* count = context;
  CHECK(entry->metadata.h.app_id == entry->record.app_id);
  CHECK(entry->metadata.display_name_bytes > 0);
  if (entry->metadata.h.format == 2)
    CHECK(entry->metadata.encoded && entry->metadata.encoded_bytes > 0);
  ++*count;
  return 0;
}
static void source_validation(struct fixture* f, const struct axl_io* io) {
  struct file original = fixture_app();
  struct file checked = original;
  struct axl_metadata metadata = {0};
  struct axl_image image = {0};
  struct source_fixture source = {.file = &f->files[1]};
  unsigned publishes = f->publishes, truncates = f->truncate_opens;
  put(checked.data + 68, 0x80000u);
  put(checked.data + 76, 24u + 0x80000u);
  rechecksum(&checked);
  f->files[1] = checked;
  f->allocation_limit = 1;
  CHECK(axl_validate_source(io, 1, &api, read_source, &source, &metadata) == AXL_OK);
  CHECK(metadata.h.memory == 24u + 0x80000u && !metadata.allocation);
  axl_metadata_free(io, &metadata);
  CHECK(axl_load(io, 1, &api, &image) == AXL_E_RESOURCE);
  CHECK(f->publishes == publishes && f->truncate_opens == truncates);
  clean(f);
  f->allocation_limit = 0;

  for (unsigned scenario = 0; scenario < 5; ++scenario) {
    checked = original;
    if (scenario == 0)
      put(checked.data + 144, 9); /* unaligned offset */
    else if (scenario == 1)
      put(checked.data + 148, 8); /* duplicate offset */
    else if (scenario == 2)
      put(checked.data + 148, 4); /* descending offsets */
    else if (scenario == 3)
      put(checked.data + 148, 16); /* outside the image */
    else
      put(checked.data + 140, 24); /* exactly past image+BSS */
    rechecksum(&checked);
    f->files[1] = checked;
    CHECK(axl_validate_source(io, 1, &api, read_source, &source, &metadata) == AXL_E_RELOC);
    CHECK(!metadata.allocation && !metadata.h.app_id);
    rejection(f, io, &checked, AXL_E_RELOC);
  }
  f->files[1] = original;
  source.fail = 1;
  CHECK(axl_validate_source(io, 1, &api, read_source, &source, &metadata) == AXL_E_IO);
  CHECK(!metadata.allocation && !metadata.h.app_id);
  source.fail = 0;
  f->files[1].data[132] ^= 1;
  CHECK(axl_validate_source(io, 1, &api, read_source, &source, &metadata) == AXL_E_CRC);
  CHECK(!metadata.allocation && !metadata.h.app_id);
  CHECK(f->publishes == publishes && f->truncate_opens == truncates);
  clean(f);
}
static void many_relocations(struct fixture* f, const struct axl_io* io) {
  const unsigned image_bytes = 512, relocations = 70, table = 128 + image_bytes;
  struct file good = fixture_app();
  good.n = table + 4 * relocations;
  put(good.data + 40, image_bytes);
  put(good.data + 52, image_bytes - 8);
  put(good.data + 64, relocations);
  put(good.data + 76, image_bytes + 8 + 1024);
  for (unsigned i = 8; i < image_bytes; ++i)
    good.data[128 + i] = 0;
  for (unsigned i = 0; i < relocations; ++i) {
    put(good.data + table + 4 * i, 8 + 4 * i);
    put(good.data + 128 + 8 + 4 * i, i % 2 ? 4 : image_bytes + 4);
  }
  rechecksum(&good);
  f->files[1] = good;
  struct source_fixture source = {.file = &f->files[1]};
  struct axl_metadata metadata;
  CHECK(axl_validate_source(io, 1, &api, read_source, &source, &metadata) == AXL_OK);
  CHECK(source.backward_seeks <= 5 && source.calls <= relocations + 5);
  CHECK(source.largest_read <= 256 && source.highest_end == good.n);
  unsigned reads = source.calls;
  axl_metadata_free(io, &metadata);
  clean(f);
  /* Check sortedness across both table batch boundaries, and still reject
   * an out-of-range target in the final partial batch. */
  for (unsigned bad = 0; bad < 3; ++bad) {
    struct file invalid = good;
    if (bad < 2) {
      unsigned index = bad ? 64 : 32;
      put(invalid.data + table + 4 * index, 8 + 4 * (index - 1));
    } else {
      put(invalid.data + 128 + 8 + 4 * (relocations - 1), image_bytes + 8);
    }
    rechecksum(&invalid);
    f->files[1] = invalid;
    source = (struct source_fixture){.file = &f->files[1]};
    CHECK(axl_validate_source(io, 1, &api, read_source, &source, &metadata) == AXL_E_RELOC);
    CHECK(!metadata.h.app_id && !metadata.allocation);
    rejection(f, io, &invalid, AXL_E_RELOC);
    clean(f);
  }
  f->files[1] = good;
  for (unsigned call = 1; call <= reads; ++call)
    for (unsigned short_read = 0; short_read < 2; ++short_read) {
      source = (struct source_fixture){.file = &f->files[1],
                                       .fail_call = short_read ? 0 : call,
                                       .short_call = short_read ? call : 0};
      CHECK(axl_validate_source(io, 1, &api, read_source, &source, &metadata) == AXL_E_IO);
      CHECK(!metadata.h.app_id && !metadata.allocation);
      clean(f);
    }
}
static struct file preview_fixture(unsigned metadata_bytes) {
  CHECK(metadata_bytes >= 40 && !(metadata_bytes & 3u));
  struct file file = fixture_app();
  for (unsigned i = 0; i < 24; ++i)
    file.data[128 + metadata_bytes + i] = file.data[128 + i];
  for (unsigned i = 0; i < metadata_bytes; ++i)
    file.data[128 + i] = 0;
  file.n += metadata_bytes;
  file.data[8] = 2;
  put(file.data + 16, 0x10004);
  put(file.data + 24, 0x10004);
  put(file.data + 120, metadata_bytes);
  put(file.data + 128, AXL_METADATA_NAME);
  put(file.data + 132, 7);
  for (unsigned i = 0; i < 7; ++i)
    file.data[136 + i] = (unsigned char)"Preview"[i];
  put(file.data + 144, AXL_METADATA_ICON);
  put(file.data + 148, 16);
  put(file.data + 152, 0x00080008u);
  put(file.data + 156, AXL_ICON_MONO1);
  for (unsigned i = 0; i < 8; ++i)
    file.data[160 + i] = 0xAA;
  if (metadata_bytes > 40) {
    CHECK(metadata_bytes >= 48);
    put(file.data + 168, 0x77u);
    put(file.data + 172, metadata_bytes - 48);
  }
  rechecksum(&file);
  return file;
}
static void source_preview(struct fixture* f, const struct axl_io* io) {
  struct file good = preview_fixture(40);
  struct axl_metadata metadata;
  struct source_fixture source = {.file = &f->files[1]};
  unsigned opens = f->opens, closes = f->closes, publishes = f->publishes;
  f->allocation_limit = AXL_PREVIEW_METADATA_MAX;
  f->files[1] = preview_fixture(AXL_PREVIEW_METADATA_MAX);
  put(f->files[1].data + 68, 0x80000u);
  put(f->files[1].data + 76, 24u + 0x80000u);
  CHECK(axl_preview_source(io, &api, read_source, &source, f->files[1].n, &metadata) == AXL_OK);
  CHECK(source.calls == 2 && source.bytes == 4224 && source.highest_end == 4224);
  CHECK(metadata.minimum_core == 0x10004 && metadata.icon_width == 8 && metadata.icon_height == 8);
  CHECK(metadata.display_name_bytes == 7 && !memcmp(metadata.display_name, "Preview", 7));
  CHECK(f->allocs == 1 && f->opens == opens && f->closes == closes && f->publishes == publishes);
  axl_metadata_free(io, &metadata);
  clean(f);
  f->allocation_limit = 0;

  /* Neither a corrupt body nor invalid relocation data is authenticated by a
   * display preview. The existing complete validator and RUN still reject it. */
  for (unsigned scenario = 0; scenario < 3; ++scenario) {
    f->files[1] = good;
    unsigned body = AXL_HEADER_BYTES + 40;
    if (scenario == 0)
      f->files[1].data[body] ^= 1;
    else if (scenario == 1)
      f->files[1].data[84] ^= 1;
    else {
      put(f->files[1].data + body + 16, 9);
      rechecksum(&f->files[1]);
    }
    source = (struct source_fixture){.file = &f->files[1]};
    CHECK(axl_preview_source(io, &api, read_source, &source, f->files[1].n, &metadata) == AXL_OK);
    CHECK(source.calls == 2 && source.bytes == 168 && source.highest_end == 168);
    axl_metadata_free(io, &metadata);
    int expected = scenario == 2 ? AXL_E_RELOC : AXL_E_CRC;
    CHECK(axl_validate_source(io, 1, &api, read_source, &source, &metadata) == expected);
    rejection(f, io, &f->files[1], expected);
  }
  for (unsigned scenario = 0; scenario < 13; ++scenario) {
    f->files[1] = good;
    unsigned bytes = good.n;
    if (scenario == 0)
      --bytes;
    else if (scenario == 1)
      ++bytes;
    else if (scenario == 2)
      f->files[1] = preview_fixture(AXL_PREVIEW_METADATA_MAX + 4);
    else if (scenario == 3)
      f->files[1].data[136] = 0xC0; /* invalid UTF-8 */
    else if (scenario == 4)
      put(f->files[1].data + 144, AXL_METADATA_NAME); /* duplicate */
    else if (scenario == 5)
      f->files[1].data[130] = 1; /* nonzero TLV flags */
    else if (scenario == 6)
      put(f->files[1].data + 132, UINT32_MAX);
    else if (scenario == 7)
      f->files[1].data[143] = 1; /* nonzero padding */
    else if (scenario == 8)
      put(f->files[1].data + 152, 0x00080000); /* zero width */
    else if (scenario == 9)
      put(f->files[1].data + 156, 2); /* unsupported icon format */
    else if (scenario == 10)
      put(f->files[1].data + 128, AXL_METADATA_CATALOG_PRIVATE);
    else if (scenario == 11)
      put(f->files[1].data + 128, 0x77); /* no display-name TLV */
    else
      put(f->files[1].data + 152, 0x00080010); /* incorrect icon length */
    if (scenario >= 2)
      bytes = f->files[1].n;
    source = (struct source_fixture){.file = &f->files[1]};
    CHECK(axl_preview_source(io, &api, read_source, &source, bytes, &metadata) == AXL_E_FORMAT);
    CHECK(source.calls <= 2 && source.bytes <= 4224 && source.highest_end <= 4224);
    if (scenario <= 2)
      CHECK(source.calls == 1 && source.bytes == 128);
    CHECK(!metadata.allocation && !metadata.h.app_id && !metadata.icon && !metadata.display_name);
    clean(f);
  }
  f->files[1] = good;
  for (unsigned call = 1; call <= 2; ++call)
    for (unsigned short_read = 0; short_read < 2; ++short_read) {
      source = (struct source_fixture){.file = &f->files[1],
                                       .fail_call = short_read ? 0 : call,
                                       .short_call = short_read ? call : 0};
      CHECK(axl_preview_source(io, &api, read_source, &source, good.n, &metadata) == AXL_E_IO);
      CHECK(source.calls == call && !metadata.allocation && !metadata.h.app_id);
      clean(f);
    }
  f->fail_alloc = 1;
  source = (struct source_fixture){.file = &f->files[1]};
  CHECK(axl_preview_source(io, &api, read_source, &source, good.n, &metadata) == AXL_E_RESOURCE);
  CHECK(source.calls == 1 && !metadata.allocation);
  f->fail_alloc = 0;
  f->files[1] = fixture_app();
  source = (struct source_fixture){.file = &f->files[1]};
  CHECK(axl_preview_source(io, &api, read_source, &source, f->files[1].n, &metadata) == AXL_OK);
  CHECK(source.calls == 1 && source.bytes == 128 && !metadata.allocation);
  axl_metadata_free(io, &metadata);
  source.calls = 0;
  CHECK(axl_preview_source(io, &api, read_source, &source, 127, &metadata) == AXL_E_FORMAT);
  CHECK(source.calls == 0 && !metadata.h.app_id);
  clean(f);
}
int main(int argc, char** argv) {
  static struct fixture f;
  struct axl_io io = {&f,        opened,   reading,   writing,       closed,
                      allocated, released, published, storage_synced};
  struct file app = fixture_app(), bad, a, b, g;
  struct axl_image im = {0};
  struct axl_receipt r;
  struct axl_record rec;
  unsigned file, active_bank, active_sequence, count;
  struct ax_call call = {0};
  struct ax_result result;
  struct axl_trace trace;
  CHECK(argc == 4);
  source_preview(&f, &io);
  source_validation(&f, &io);
  many_relocations(&f, &io);
  a = disk_file(argv[1]);
  b = disk_file(argv[2]);
  g = disk_file(argv[3]);
  f.files[1] = app;
  f.partial = 7;
  CHECK(axl_load(&io, 1, &api, &im) == 0);
  CHECK(im.h.reloc_count == 2 && im.h.format == 1);
  CHECK(get(im.base + 8) == (uint32_t)((uintptr_t)im.base + 4));
  CHECK(get(im.base + 12) == (uint32_t)((uintptr_t)im.base + 16));
  CHECK(get(im.base + 16) == 0 && get(im.base + 20) == 0);
  CHECK(((uintptr_t)im.stack_top & 7u) == 0);
  CHECK(axl_load(&io, 1, &api, &im) == AXL_E_BUSY);
  im.busy = 1;
  CHECK(axl_unload(&io, &im) == AXL_E_BUSY);
  im.busy = 0;
  CHECK(axl_unload(&io, &im) == 0);
  clean(&f);
  /* Other unknown metadata remains forward-compatible, but the Catalog's
   * private tag must fail in the loader before an install journal commits. */
  bad = g;
  unsigned metadata_end = 128u + get(bad.data + 120);
  CHECK(metadata_end <= bad.n && bad.n <= sizeof(bad.data) - 8u);
  for (unsigned i = bad.n; i > metadata_end; --i)
    bad.data[i + 7u] = bad.data[i - 1u];
  put(bad.data + metadata_end, AXL_METADATA_CATALOG_PACKAGE + 1u);
  put(bad.data + metadata_end + 4u, 0);
  bad.n += 8u;
  put(bad.data + 120, get(bad.data + 120) + 8u);
  rechecksum(&bad);
  f.files[1] = bad;
  CHECK(axl_load(&io, 1, &api, &im) == 0);
  CHECK(axl_unload(&io, &im) == 0);
  put(bad.data + metadata_end, AXL_METADATA_CATALOG_PRIVATE);
  rechecksum(&bad);
  rejection(&f, &io, &bad, AXL_E_FORMAT);
  put(bad.data + metadata_end, AXL_METADATA_CATALOG_PACKAGE);
  rechecksum(&bad);
  rejection(&f, &io, &bad, AXL_E_FORMAT);
  f.fail_open_mask = 1ull << 1;
  rejection(&f, &io, &app, AXL_E_IO);
  f.fail_open_mask = 0;
  f.fail_alloc = 1;
  rejection(&f, &io, &app, AXL_E_RESOURCE);
  f.fail_alloc = 0;
  f.fail_close = 1;
  rejection(&f, &io, &app, AXL_E_IO);
  f.fail_close = 0;
  f.fail_publish = 1;
  f.files[1] = app;
  CHECK(axl_load(&io, 1, &api, &im) == AXL_E_RESOURCE);
  CHECK(!im.allocation);
  f.fail_publish = 0;
  clean(&f);
  bad = app;
  bad.data[0] ^= 1;
  rejection(&f, &io, &bad, AXL_E_FORMAT);
  bad = app;
  put(bad.data + 16, 0x20000);
  rejection(&f, &io, &bad, AXL_E_ABI);
  bad = app;
  put(bad.data + 20, 0x35525841);
  rejection(&f, &io, &bad, AXL_E_PLATFORM);
  bad = app;
  put(bad.data + 24, AXL_CORE_VERSION + 1);
  rejection(&f, &io, &bad, AXL_E_REVISION);
  bad = app;
  put(bad.data + 36, AXL_CAPS + 1u);
  rejection(&f, &io, &bad, AXL_E_CAP);
  /* Extending the table does not raise the entry requirement of ABI 1.4
   * applications. Only an application requesting 1.5 needs the new tail. */
  bad = app;
  put(bad.data + 16, 0x10004u);
  rechecksum(&bad);
  api.size = AX_API_V1_4_BYTES;
  f.files[1] = bad;
  CHECK(axl_load(&io, 1, &api, &im) == 0);
  CHECK(axl_unload(&io, &im) == 0);
  put(bad.data + 16, 0x10005u);
  put(bad.data + 36, AX_CAP_WORKSPACE_FILES);
  rechecksum(&bad);
  rejection(&f, &io, &bad, AXL_E_ABI);
  api.size = sizeof(api);
  api.minor = 4;
  rejection(&f, &io, &bad, AXL_E_ABI);
  api.minor = AX_ABI_MINOR;
  api.capabilities &= ~AX_CAP_WORKSPACE_FILES;
  rejection(&f, &io, &bad, AXL_E_CAP);
  api.capabilities = AXL_CAPS;
  f.files[1] = bad;
  CHECK(axl_load(&io, 1, &api, &im) == 0);
  CHECK(axl_unload(&io, &im) == 0);
  api.size = AX_API_V1_5_BYTES;
  CHECK(axl_load(&io, 1, &api, &im) == 0);
  CHECK(axl_unload(&io, &im) == 0);
  put(bad.data + 16, 0x10006u);
  rechecksum(&bad);
  rejection(&f, &io, &bad, AXL_E_ABI);
  api.size = AX_API_V1_6_BYTES;
  f.files[1] = bad;
  CHECK(axl_load(&io, 1, &api, &im) == 0);
  CHECK(axl_unload(&io, &im) == 0);
  put(bad.data + 16, 0x10007u);
  rechecksum(&bad);
  f.files[1] = bad;
  CHECK(axl_load(&io, 1, &api, &im) == 0);
  CHECK(axl_unload(&io, &im) == 0);
  put(bad.data + 16, 0x10008u);
  rechecksum(&bad);
  rejection(&f, &io, &bad, AXL_E_ABI);
  api.size = AX_API_V1_8_BYTES - 1;
  rejection(&f, &io, &bad, AXL_E_ABI);
  api.size = AX_API_V1_8_BYTES;
  f.files[1] = bad;
  CHECK(axl_load(&io, 1, &api, &im) == 0);
  CHECK(axl_unload(&io, &im) == 0);
  api.size = sizeof(api);
  clean(&f);
  bad = app;
  put(bad.data + 44, 0xfffffffc);
  rejection(&f, &io, &bad, AXL_E_FORMAT);
  bad = app;
  put(bad.data + 60, 4);
  rejection(&f, &io, &bad, AXL_E_ENTRY);
  bad = app;
  put(bad.data + 56, 0xfffffffc);
  rejection(&f, &io, &bad, AXL_E_RESOURCE);
  bad = app;
  put(bad.data + 72, 8);
  rejection(&f, &io, &bad, AXL_E_RESOURCE);
  bad = app;
  bad.data[132] ^= 1;
  rejection(&f, &io, &bad, AXL_E_CRC);
  bad = app;
  bad.n--;
  rejection(&f, &io, &bad, AXL_E_IO);
  bad = app;
  bad.n++;
  rejection(&f, &io, &bad, AXL_E_FORMAT);
  bad = app;
  put(bad.data + 148, 8);
  rechecksum(&bad);
  rejection(&f, &io, &bad, AXL_E_RELOC);
  bad = app;
  put(bad.data + 144, 9);
  rechecksum(&bad);
  rejection(&f, &io, &bad, AXL_E_RELOC);
  bad = app;
  put(bad.data + 136, 24);
  rechecksum(&bad);
  rejection(&f, &io, &bad, AXL_E_RELOC);
  bad = app;
  put(bad.data + 144, 16);
  rechecksum(&bad);
  rejection(&f, &io, &bad, AXL_E_RELOC);
  f.partial = 0;
  /* A package larger than the former file/image/stack limits is decided by
   * the backend heap, not a replacement arbitrary quota. */
  bad = app;
  bad.n = 128 + 65536;
  /* The 64 KiB malformed-image fixture fits TEST_FILE_BYTES after its header. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(bad.data + 128, 0, 65536);
  put(bad.data + 128, 0xe12fff1e);
  put(bad.data + 28, 12);
  put(bad.data + 40, 65536);
  put(bad.data + 48, 65532);
  put(bad.data + 52, 0);
  put(bad.data + 56, 32768);
  put(bad.data + 64, 0);
  put(bad.data + 68, 16384);
  put(bad.data + 76, 114688);
  rechecksum(&bad);
  f.files[1] = bad;
  CHECK(axl_load(&io, 1, &api, &im) == 0);
  CHECK(im.h.memory == 114688);
  CHECK(axl_unload(&io, &im) == 0);
  f.allocation_limit = 65536;
  rejection(&f, &io, &bad, AXL_E_RESOURCE);
  f.allocation_limit = 0;
  stage(&f, &io, &bad);
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == 0 && r.app_id == 12);
  CHECK(axl_control(&io, &api, AXL_REMOVE, 12, &r) == 0 && r.committed);
  stage(&f, &io, &a);
  CHECK(axl_put(&io, 0, 1) == AXL_E_STATE);
  CHECK(axl_put_bytes(&io, a.n + 2, 0, 0) == AXL_E_STATE);
  CHECK(axl_put_bytes(&io, a.n, 0, 0) == 0);
  CHECK(axl_put_bytes(&io, a.n, 0, 1) == AXL_E_ARGUMENT);
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == 0 && r.committed);
  CHECK(r.app_id == 1 && r.version == 0x10000);
  CHECK(axl_find(&io, 1, &rec, &file) == 0);
  active_bank = rec.bank;
  active_sequence = rec.sequence;
  /* A retired slot retains its sequence. Account for the preceding large
   * fixture when asserting the two-version update below. */
  stage(&f, &io, &g);
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == 0 && r.app_id == 2);
  for (unsigned id = 3; id <= 10; ++id) {
    bad = a;
    put(bad.data + 28, id);
    rechecksum(&bad);
    stage(&f, &io, &bad);
    CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == 0 && r.app_id == id && r.slot == id - 1);
  }
  CHECK(f.files[62].present && f.files[63].present);
  CHECK(axl_find(&io, 10, &rec, &file) == 0 && file == 38);
  bad = f.files[12];
  put(f.files[12].data + 20, 1);
  record_checksum(&f.files[12]);
  CHECK(axl_find(&io, 1, &rec, &file) == AXL_E_CONFLICT);
  f.files[12] = bad;
  count = 0;
  CHECK(axl_enumerate(&io, &api, visit, &count) == 0 && count == 10);
  clean(&f);
  struct axl_metadata metadata = {0};
  CHECK(axl_metadata_read(&io, &api, 2, &metadata) == 0);
  CHECK(metadata.h.format == 2 && metadata.display_name_bytes);
  axl_metadata_free(&io, &metadata);
  clean(&f);
  stage(&f, &io, &a);
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == AXL_E_VERSION);
  stage(&f, &io, &b);
  f.files[staged_index(&f)].data[128 + get(b.data + 120) + 4] ^= 1;
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == AXL_E_CRC);
  CHECK(axl_find(&io, 1, &rec, &file) == 0 && rec.version == 0x10000 && rec.bank == active_bank &&
        rec.sequence == active_sequence);
  stage(&f, &io, &b);
  /* A rejected pre-journal barrier may leave an unused complete bank, but
   * must not publish it or modify either journal of the installed app. */
  unsigned char journals_before[2][40];
  unsigned journal_sizes[2], journal_present[2], syncs_before = f.syncs;
  for (unsigned j = 0; j < 2; ++j) {
    /* Each destination is exactly one complete 40-byte on-disk journal. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(journals_before[j], f.files[4 + j].data, 40);
    journal_sizes[j] = f.files[4 + j].n;
    journal_present[j] = f.files[4 + j].present;
  }
  f.fail_sync = 1;
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == AXL_E_IO && !r.committed);
  CHECK(f.syncs == syncs_before + 1);
  for (unsigned j = 0; j < 2; ++j)
    CHECK(f.files[4 + j].n == journal_sizes[j] && f.files[4 + j].present == journal_present[j] &&
          !memcmp(f.files[4 + j].data, journals_before[j], 40));
  CHECK(f.files[2 + 1 - active_bank].n == b.n &&
        !memcmp(f.files[2 + 1 - active_bank].data, b.data, b.n));
  f.fail_sync = 0;
  CHECK(axl_find(&io, 1, &rec, &file) == 0 && rec.version == 0x10000 && rec.bank == active_bank &&
        rec.sequence == active_sequence);
  f.fail_file = 2 + 1 - active_bank;
  f.fail_after = 12;
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == AXL_E_IO);
  f.fail_file = 0;
  CHECK(axl_find(&io, 1, &rec, &file) == 0 && rec.version == 0x10000 && rec.bank == active_bank);
  f.fail_file = 4 + 1 - rec.journal;
  f.fail_after = 12;
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == AXL_E_IO);
  f.fail_file = 0;
  CHECK(axl_find(&io, 1, &rec, &file) == 0 && rec.version == 0x10000 && rec.bank == active_bank);
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == 0 && r.version == 0x10100 &&
        r.bank != active_bank);
  /* Uncertain active journal I/O must not roll back or truncate anything. */
  unsigned current_journal = 4 + (1 - rec.journal), truncates = f.truncate_opens;
  f.fail_open_mask = 1ull << current_journal;
  CHECK(axl_find(&io, 1, &rec, &file) == AXL_E_IO);
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == AXL_E_IO);
  CHECK(f.truncate_opens == truncates);
  f.fail_open_mask = 0;
  journal_failure(&f, &io, current_journal, 0);
  journal_failure(&f, &io, current_journal, 1);
  journal_failure(&f, &io, current_journal, 2);
  CHECK(axl_control(&io, &api, AXL_DISABLE, 1, &r) == 0 && r.committed);
  CHECK(axl_run(&io, &api, 1, &call, &result, &trace) == AXL_E_DISABLED);
  CHECK(axl_control(&io, &api, AXL_INSPECT, 1, &r) == AXL_E_DISABLED);
  count = 0;
  CHECK(axl_enumerate(&io, &api, visit, &count) == 0 && count == 10);
  CHECK(axl_control(&io, &api, AXL_ENABLE, 1, &r) == 0 && r.committed);
  CHECK(axl_control(&io, &api, AXL_REMOVE, 1, &r) == 0 && r.committed);
  CHECK(axl_find(&io, 1, &rec, &file) == AXL_E_NOTFOUND);
  CHECK(f.files[2].n == 0 && f.files[3].n == 0);
  stage(&f, &io, &a);
  CHECK(axl_control(&io, &api, AXL_SEAL, 0, &r) == 0 && r.version == 0x10000);
  /* A partial next stage cannot destroy the previous committed bytes. */
  CHECK(axl_control(&io, &api, AXL_BEGIN, 0, &r) == 0);
  CHECK(axl_put_bytes(&io, 0, "first", 5) == 0);
  unsigned active = staged_index(&f);
  f.fail_file = active == 1 ? 59 : 1;
  f.fail_after = 3;
  CHECK(axl_put_bytes(&io, 5, "second", 6) == AXL_E_IO);
  f.fail_file = 0;
  CHECK(axl_control(&io, &api, AXL_STAGE_SIZE, 0, &r) == 0 && r.staged_bytes == 5);
  CHECK(staged_index(&f) == active && !memcmp(f.files[active].data, "first", 5));
  CHECK(axl_put_bytes(&io, 5, "second", 6) == 0);
  CHECK(axl_control(&io, &api, AXL_STAGE_SIZE, 0, &r) == 0 && r.staged_bytes == 11);
  active = staged_index(&f);
  struct source_fixture source = {.file = &a, .fail = 1};
  CHECK(axl_stage_source(&io, read_source, &source, a.n) == AXL_E_IO);
  CHECK(staged_index(&f) == active && f.files[active].n == 11);
  source.fail = 0;
  f.fail_file = active == 1 ? 59 : 1;
  f.fail_after = 3;
  CHECK(axl_stage_source(&io, read_source, &source, a.n) == AXL_E_IO);
  CHECK(staged_index(&f) == active && f.files[active].n == 11);
  f.fail_file = 0;
  f.fail_sync = 1;
  CHECK(axl_stage_source(&io, read_source, &source, a.n) == AXL_E_IO);
  CHECK(staged_index(&f) == active && f.files[active].n == 11);
  f.fail_sync = 0;
  CHECK(axl_stage_source(&io, read_source, &source, a.n) == AXL_OK);
  CHECK(staged_index(&f) != active);
  CHECK(axl_control(&io, &api, AXL_STAGE_SIZE, 0, &r) == 0 && r.staged_bytes == a.n);
  CHECK(!memcmp(f.files[staged_index(&f)].data, a.data, a.n));
  clean(&f);
  printf("{\"host_contract_only\":true,\"arm_execution\":false,\"assertions\":%u,\"balanced_"
         "opens\":%u,\"published_valid_images\":%u,\"installed_app_count\":10,\"large_package_"
         "bytes\":65664,\"large_memory_bytes\":114688,\"v1_v2_compatible\":true,\""
         "readonly_source_validation_without_execution_memory\":true,\"stream_stage_"
         "failure_preserves_commit\":true,\"pre_journal_sync_failure_preserves_commit\":true,"
         "\"result\":\"pass\"}\n",
         assertions, f.opens, f.publishes);
  return 0;
}
