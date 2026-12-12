#include "private.h"
#define LOADED_MAGIC 0x36444C41u
#define GUARD_A 0x5A17C0DEu
#define GUARD_B 0xA6E83F21u

#ifdef __arm__
_Static_assert(__builtin_offsetof(struct axl_trace, expected_sp) == 64, "native trace SP offset");
_Static_assert(__builtin_offsetof(struct axl_trace, app_status) == 72,
               "native trace status offset");
#endif

static int32_t header(const uint8_t* b, const struct ax_api* api, struct axl_header* h) {
  static const uint8_t magic[8] = {'A', 'X', 'F', '5', 'A', 'P', 'P', 0};
  uint32_t i, sum, end, terminated = 0;
  for (i = 0; i < 8; i++)
    if (b[i] != magic[i])
      return AXL_E_FORMAT;
  h->format = axl_u16(b + 8);
  if ((h->format != 1 && h->format != 2) || axl_u16(b + 10) != 128)
    return AXL_E_FORMAT;
  h->metadata_bytes = axl_u32(b + 120);
  h->entry_kind = axl_u32(b + 124);
  if ((h->format == 1 && (h->metadata_bytes || h->entry_kind)) || (h->metadata_bytes & 3u) ||
      h->entry_kind > AXL_ENTRY_GUI)
    return AXL_E_FORMAT;
  if (axl_u32(b + 12) != 0x00050926u || axl_u32(b + 20) != AXL_PLATFORM)
    return AXL_E_PLATFORM;
  h->abi = axl_u32(b + 16);
  if ((h->abi >> 16) != AX_ABI_MAJOR || (h->abi & 65535u) > AX_ABI_MINOR)
    return AXL_E_ABI;
  if ((axl_u32(b + 24) >> 16) != (AXL_CORE_VERSION >> 16) || axl_u32(b + 24) > AXL_CORE_VERSION)
    return AXL_E_REVISION;
  if (h->format == 2 && axl_u32(b + 24) < 0x10004u)
    return AXL_E_REVISION;
  h->app_id = axl_u32(b + 28);
  h->version = axl_u32(b + 32);
  h->caps = axl_u32(b + 36);
  h->image = axl_u32(b + 40);
  h->text = axl_u32(b + 44);
  h->rodata = axl_u32(b + 48);
  h->data = axl_u32(b + 52);
  h->bss = axl_u32(b + 56);
  h->entry = axl_u32(b + 60);
  h->reloc_count = axl_u32(b + 64);
  h->stack = axl_u32(b + 68);
  h->heap = axl_u32(b + 72);
  h->memory = axl_u32(b + 76);
  h->crc = axl_u32(b + 84);
  if (!h->app_id || h->app_id > 0x7FFFFFFFu || !h->version || h->version > 0x7FFFFFFFu ||
      axl_u32(b + 80) != 1)
    return AXL_E_FORMAT;
  if (!api || api->magic != AX_API_MAGIC || api->major != AX_ABI_MAJOR ||
      api->minor < (h->abi & 65535u) || api->size < AX_API_V1_4_BYTES ||
      ((h->abi & 65535u) >= 5u && api->size < AX_API_V1_5_BYTES) ||
      ((h->abi & 65535u) >= 6u && api->size < AX_API_V1_6_BYTES) ||
      ((h->abi & 65535u) >= 8u && api->size < AX_API_V1_8_BYTES))
    return AXL_E_ABI;
  if (api->firmware_revision != AX_TARGET_REVISION)
    return AXL_E_PLATFORM;
  if (h->caps & ~api->capabilities)
    return AXL_E_CAP;
  if ((h->image | h->text | h->rodata | h->data | h->bss) & 3u)
    return AXL_E_FORMAT;
  if (axl_add(h->text, h->rodata, &sum) || axl_add(sum, h->data, &sum) || sum != h->image)
    return AXL_E_FORMAT;
  if (h->reloc_count > h->image / 4u)
    return AXL_E_RELOC;
  if (axl_add(128, h->metadata_bytes, &sum) || axl_add(sum, h->image, &sum) ||
      axl_add(sum, h->reloc_count * 4u, &h->file_bytes) || h->file_bytes > 0x7FFFFFFFu)
    return AXL_E_FORMAT;
  if (h->text < 4 || (h->entry & 3u) || h->entry > h->text - 4)
    return AXL_E_ENTRY;
  if (axl_add(h->image, h->bss, &end) || end > 0xFFFFFFFFu - 7u)
    return AXL_E_RESOURCE;
  sum = (end + 7u) & ~7u;
  if (h->heap || h->stack < 8 || (h->stack & 7u) || axl_add(sum, h->stack, &sum) ||
      sum != h->memory || sum > 0xFFFFFFFFu - 31u)
    return AXL_E_RESOURCE;
  if (!b[88])
    return AXL_E_FORMAT;
  for (i = 88; i < 120; i++) {
    if (!b[i])
      terminated = 1;
    else if (terminated || b[i] < 32 || b[i] > 126)
      return AXL_E_FORMAT;
  }
  if (!terminated)
    return AXL_E_FORMAT;
  return AXL_OK;
}
static int utf8_valid(const uint8_t* p, uint32_t n) {
  uint32_t at = 0;
  while (at < n) {
    uint32_t c = p[at++], more = 0, minimum = 0;
    if (!c)
      return 0;
    if (c >= 0xC2u && c <= 0xDFu) {
      c &= 31u;
      more = 1;
      minimum = 0x80u;
    } else if (c >= 0xE0u && c <= 0xEFu) {
      c &= 15u;
      more = 2;
      minimum = 0x800u;
    } else if (c >= 0xF0u && c <= 0xF4u) {
      c &= 7u;
      more = 3;
      minimum = 0x10000u;
    } else if (c >= 0x80u)
      return 0;
    if (more > n - at)
      return 0;
    while (more--) {
      if ((p[at] & 0xC0u) != 0x80u)
        return 0;
      c = (c << 6) | (p[at++] & 63u);
    }
    if (c < minimum || c > 0x10FFFFu || (c >= 0xD800u && c <= 0xDFFFu))
      return 0;
  }
  return 1;
}
static int32_t metadata_fields(struct axl_metadata* m) {
  const uint8_t* b = m->encoded;
  uint32_t at = 0, seen = 0;
  m->display_name = m->internal_name;
  while (m->internal_name[m->display_name_bytes])
    ++m->display_name_bytes;
  m->description = "";
  while (at < m->encoded_bytes) {
    uint32_t type, flags, bytes, end, pad, i;
    if (m->encoded_bytes - at < 8)
      return AXL_E_FORMAT;
    type = axl_u16(b + at);
    if (type == AXL_METADATA_CATALOG_PRIVATE || type == AXL_METADATA_CATALOG_PACKAGE)
      return AXL_E_FORMAT;
    flags = axl_u16(b + at + 2);
    bytes = axl_u32(b + at + 4);
    at += 8;
    if (flags || axl_add(at, bytes, &end) || end > m->encoded_bytes || end > 0xFFFFFFFFu - 3u)
      return AXL_E_FORMAT;
    pad = (end + 3u) & ~3u;
    if (pad > m->encoded_bytes)
      return AXL_E_FORMAT;
    for (i = end; i < pad; i++)
      if (b[i])
        return AXL_E_FORMAT;
    if (type >= 1 && type <= 3) {
      if (seen & (1u << type))
        return AXL_E_FORMAT;
      seen |= 1u << type;
      if (type <= 2) {
        if ((type == 1 && !bytes) || !utf8_valid(b + at, bytes))
          return AXL_E_FORMAT;
        if (type == 1) {
          m->display_name = (const char*)(b + at);
          m->display_name_bytes = bytes;
        } else {
          m->description = (const char*)(b + at);
          m->description_bytes = bytes;
        }
      } else {
        if (bytes < 8)
          return AXL_E_FORMAT;
        m->icon_width = axl_u16(b + at);
        m->icon_height = axl_u16(b + at + 2);
        m->icon_format = axl_u32(b + at + 4);
        if (!m->icon_width || !m->icon_height || m->icon_format != AXL_ICON_MONO1 ||
            bytes != 8 + ((m->icon_width + 7u) / 8u) * m->icon_height)
          return AXL_E_FORMAT;
        m->icon = b + at + 8;
        m->icon_bytes = bytes - 8;
      }
    }
    at = pad;
  }
  return m->h.format == 2 && !(seen & 2u) ? AXL_E_FORMAT : AXL_OK;
}
static int32_t metadata_prefix(const struct axl_io* io, int32_t fd, const uint8_t* b,
                               const struct axl_header* h, struct axl_metadata* m, uint32_t* crc) {
  int32_t status;
  m->h = *h;
  m->minimum_core = axl_u32(b + 24);
  axl_copy(m->internal_name, b + 88, 32);
  m->encoded_bytes = h->metadata_bytes;
  if (h->metadata_bytes) {
    m->allocation = io->allocate(io->user, h->metadata_bytes);
    if (!m->allocation)
      return AXL_E_RESOURCE;
    m->encoded = m->allocation;
    status = axl_exact(io, fd, m->allocation, h->metadata_bytes);
    if (status)
      return status;
    *crc = axl_crc(*crc, m->encoded, h->metadata_bytes);
  }
  return metadata_fields(m);
}
void axl_metadata_free(const struct axl_io* io, struct axl_metadata* m) {
  if (!m)
    return;
  if (m->allocation && io && io->release)
    io->release(io->user, m->allocation);
  axl_zero(m, sizeof(*m));
}
int32_t axl_preview_source(const struct axl_io* io, const struct ax_api* api, axl_source_read read,
                           void* source, uint32_t source_bytes, struct axl_metadata* m) {
  if (!m)
    return AXL_E_ARGUMENT;
  axl_zero(m, sizeof(*m));
  if (!io || !io->allocate || !io->release || !read)
    return AXL_E_ARGUMENT;
  if (source_bytes < AXL_HEADER_BYTES)
    return AXL_E_FORMAT;
  uint8_t b[AXL_HEADER_BYTES];
  int32_t status = AXL_E_IO;
  if (read(source, 0, b, sizeof(b)) != sizeof(b))
    goto done;
  status = header(b, api, &m->h);
  if (status)
    goto done;
  if (m->h.file_bytes != source_bytes || m->h.metadata_bytes > AXL_PREVIEW_METADATA_MAX) {
    status = AXL_E_FORMAT;
    goto done;
  }
  m->minimum_core = axl_u32(b + 24);
  axl_copy(m->internal_name, b + 88, sizeof(m->internal_name));
  m->encoded_bytes = m->h.metadata_bytes;
  if (m->encoded_bytes) {
    m->allocation = io->allocate(io->user, m->encoded_bytes);
    if (!m->allocation) {
      status = AXL_E_RESOURCE;
      goto done;
    }
    m->encoded = m->allocation;
    if (read(source, AXL_HEADER_BYTES, m->allocation, m->encoded_bytes) !=
        (int32_t)m->encoded_bytes) {
      status = AXL_E_IO;
      goto done;
    }
  }
  status = metadata_fields(m);
done:
  if (status)
    axl_metadata_free(io, m);
  return status;
}
int32_t axl_metadata_file(const struct axl_io* io, uint32_t file, const struct ax_api* api,
                          struct axl_metadata* m) {
  uint8_t b[512], tail;
  uint32_t crc, left, n;
  int32_t fd, s;
  if (!m || !axl_io_valid(io))
    return AXL_E_ARGUMENT;
  axl_zero(m, sizeof(*m));
  fd = io->open(io->user, file, 0);
  if (fd < 0)
    return fd == AXL_E_NOFILE ? fd : AXL_E_IO;
  s = axl_exact(io, fd, b, 128);
  if (s)
    goto done;
  s = header(b, api, &m->h);
  if (s)
    goto done;
  axl_w32(b + 84, 0);
  crc = axl_crc(~0u, b, 128);
  s = metadata_prefix(io, fd, b, &m->h, m, &crc);
  if (s)
    goto done;
  left = m->h.image + 4u * m->h.reloc_count;
  while (left) {
    n = left > sizeof(b) ? sizeof(b) : left;
    s = axl_exact(io, fd, b, n);
    if (s)
      goto done;
    crc = axl_crc(crc, b, n);
    left -= n;
  }
  s = io->read(io->user, fd, &tail, 1);
  if (s) {
    s = s < 0 ? AXL_E_IO : AXL_E_FORMAT;
    goto done;
  }
  s = ~crc == m->h.crc ? AXL_OK : AXL_E_CRC;
done:
  if (io->close(io->user, fd) != 0)
    s = AXL_E_IO;
  if (s)
    axl_metadata_free(io, m);
  return s;
}
int32_t axl_metadata_read(const struct axl_io* io, const struct ax_api* api, uint32_t id,
                          struct axl_metadata* m) {
  struct axl_record r;
  uint32_t file;
  int32_t s;
  if (!m)
    return AXL_E_ARGUMENT;
  axl_zero(m, sizeof(*m));
  s = axl_find(io, id, &r, &file);
  if (s)
    return s;
  s = axl_metadata_file(io, file, api, m);
  if (s)
    return s;
  if (m->h.app_id != r.app_id || m->h.version != r.version || m->h.crc != r.content_crc ||
      m->h.file_bytes != r.file_bytes) {
    axl_metadata_free(io, m);
    return AXL_E_CONFLICT;
  }
  return AXL_OK;
}
static int relocation_offset(const struct axl_header* h, uint32_t index, uint32_t previous,
                             uint32_t offset) {
  return !(offset & 3u) && h->image >= 4 && offset <= h->image - 4 && (!index || offset > previous);
}
static int relocation_target(const struct axl_header* h, uint32_t target) {
  /* header() already checked this sum without overflow. BSS targets are valid. */
  return target < h->image + h->bss;
}
int32_t axl_validate_source(const struct axl_io* io, uint32_t file, const struct ax_api* api,
                            axl_source_read read, void* source, struct axl_metadata* metadata) {
  if (!metadata)
    return AXL_E_ARGUMENT;
  axl_zero(metadata, sizeof(*metadata));
  if (!read) {
    return AXL_E_ARGUMENT;
  }
  int32_t status = axl_metadata_file(io, file, api, metadata);
  if (status)
    return status;
  const struct axl_header* h = &metadata->h;
  uint32_t image = AXL_HEADER_BYTES + h->metadata_bytes, previous = 0;
  /* Offsets are sorted. Read a small table batch, then visit its targets in
   * order instead of seeking from every image word back to the file tail.
   * FAT otherwise repeatedly walks the same cluster chain. The full CRC and
   * every offset/target check remain mandatory; no execution image is needed. */
  uint8_t offsets[128];
  for (uint32_t index = 0; index < h->reloc_count;) {
    uint32_t count = h->reloc_count - index;
    if (count > sizeof(offsets) / 4u)
      count = sizeof(offsets) / 4u;
    uint32_t bytes = count * 4u;
    if (read(source, image + h->image + index * 4u, offsets, bytes) != (int32_t)bytes) {
      status = AXL_E_IO;
      break;
    }
    for (uint32_t slot = 0; slot < count; ++slot) {
      uint8_t word[4];
      uint32_t offset = axl_u32(offsets + slot * 4u);
      if (!relocation_offset(h, index + slot, previous, offset)) {
        status = AXL_E_RELOC;
        break;
      }
      if (read(source, image + offset, word, sizeof(word)) != sizeof(word)) {
        status = AXL_E_IO;
        break;
      }
      if (!relocation_target(h, axl_u32(word))) {
        status = AXL_E_RELOC;
        break;
      }
      previous = offset;
    }
    if (status)
      break;
    index += count;
  }
  if (status)
    axl_metadata_free(io, metadata);
  return status;
}
static int guards(const struct axl_image* im) {
  return axl_u32(im->stack_bottom - 8) == GUARD_A && axl_u32(im->stack_bottom - 4) == GUARD_B &&
         axl_u32(im->stack_top + 8) == GUARD_A && axl_u32(im->stack_top + 12) == GUARD_B;
}
int32_t axl_load(const struct axl_io* io, uint32_t file, const struct ax_api* api,
                 struct axl_image* im) {
  uint8_t b[128], word[4], tail;
  uint32_t c, i, off, target, prev = 0, end, raw_bytes;
  int32_t fd = -1, status;
  uintptr_t aligned;
  struct axl_metadata metadata = {0};
  if (!im || !axl_io_valid(io))
    return AXL_E_ARGUMENT;
  if (im->loaded || im->allocation)
    return AXL_E_BUSY;
  axl_zero(im, sizeof(*im));
  fd = io->open(io->user, file, 0);
  if (fd < 0)
    return fd == AXL_E_NOFILE ? AXL_E_NOFILE : AXL_E_IO;
  status = axl_exact(io, fd, b, 128);
  if (status)
    goto done;
  status = header(b, api, &im->h);
  if (status)
    goto done;
  axl_w32(b + 84, 0);
  c = axl_crc(~0u, b, 128);
  status = metadata_prefix(io, fd, b, &im->h, &metadata, &c);
  axl_metadata_free(io, &metadata);
  if (status)
    goto done;
  /* Seven bytes for alignment, two lower guards, two handoff words, two
   * upper guards. Header memory describes exactly image+BSS+declared stack. */
  raw_bytes = im->h.memory + 31u;
  im->allocation = io->allocate(io->user, raw_bytes);
  if (!im->allocation) {
    status = AXL_E_RESOURCE;
    goto done;
  }
  im->allocation_bytes = raw_bytes;
  axl_zero(im->allocation, raw_bytes);
  aligned = ((uintptr_t)im->allocation + 7u) & ~(uintptr_t)7u;
  if (aligned < (uintptr_t)im->allocation || aligned > UINTPTR_MAX - (im->h.memory + 24u)) {
    status = AXL_E_RESOURCE;
    goto done;
  }
  im->base = (uint8_t*)im->allocation + (aligned - (uintptr_t)im->allocation);
  end = im->h.image + im->h.bss;
  im->stack_bottom = im->base + ((end + 7u) & ~7u) + 8u;
  im->stack_top = im->stack_bottom + im->h.stack;
  axl_w32(im->stack_bottom - 8, GUARD_A);
  axl_w32(im->stack_bottom - 4, GUARD_B);
  axl_w32(im->stack_top + 8, GUARD_A);
  axl_w32(im->stack_top + 12, GUARD_B);
  status = axl_exact(io, fd, im->base, im->h.image);
  if (status)
    goto done;
  c = axl_crc(c, im->base, im->h.image);
  for (i = 0; i < im->h.reloc_count; i++) {
    status = axl_exact(io, fd, word, 4);
    if (status)
      goto done;
    c = axl_crc(c, word, 4);
    off = axl_u32(word);
    if (!relocation_offset(&im->h, i, prev, off)) {
      status = AXL_E_RELOC;
      goto done;
    }
    target = axl_u32(im->base + off);
    if (!relocation_target(&im->h, target)) {
      status = AXL_E_RELOC;
      goto done;
    }
    /* Target runtime is ARM32. Host contract tests may inspect low32 sites but
     * never execute; actual ARM arithmetic cannot wrap because allocation's
     * complete extent was checked above. */
    axl_w32(im->base + off, (uint32_t)((uintptr_t)im->base + target));
    prev = off;
  }
  status = io->read(io->user, fd, &tail, 1);
  if (status != 0) {
    status = status < 0 ? AXL_E_IO : AXL_E_FORMAT;
    goto done;
  }
  if (~c != im->h.crc) {
    status = AXL_E_CRC;
    goto done;
  }
  status = AXL_OK;
done:
  if (fd >= 0 && io->close(io->user, fd) != 0 && status == AXL_OK)
    status = AXL_E_IO;
  if (status == AXL_OK)
    status = io->publish(io->user, im->base, im->h.image);
  if (status != AXL_OK) {
    if (im->allocation) {
      axl_zero(im->allocation, im->allocation_bytes);
      io->release(io->user, im->allocation);
    }
    axl_zero(im, sizeof(*im));
    return status;
  }
  im->loaded = LOADED_MAGIC;
  return AXL_OK;
}
int32_t axl_invoke(struct axl_image* im, const struct ax_api* api, const struct ax_call* call,
                   struct ax_result* out, struct axl_trace* trace) {
  uint32_t i;
  int32_t s;
  if (!im || im->loaded != LOADED_MAGIC || !api || !call || !out || !trace)
    return AXL_E_ARGUMENT;
  if (im->busy)
    return AXL_E_BUSY;
  if (im->h.entry_kind == AXL_ENTRY_GUI && call->argc)
    return AXL_E_ARGUMENT;
  if (!guards(im))
    return AXL_E_RETURN;
  /* The API supplied at invocation must belong to this compiled Core even
   * when an image was previously loaded with a different API object. */
  if (api->firmware_revision != AX_TARGET_REVISION)
    return AXL_E_PLATFORM;
  if (!api->negotiate ||
      api->negotiate(im->h.abi >> 16, im->h.abi & 65535u, AX_TARGET_REVISION, im->h.caps) != AX_OK)
    return AXL_E_ABI;
  axl_zero(trace, sizeof(*trace));
  axl_zero(out, sizeof(*out));
  im->busy = 1;
  s = axl_native_call((uintptr_t)im->base + im->h.entry, api, call, out, (uintptr_t)im->stack_top,
                      trace);
  im->busy = 0;
  trace->calls = ++im->calls;
  trace->app_status = s;
  if (trace->expected_sp != trace->returned_sp || !guards(im))
    return AXL_E_RETURN;
  for (i = 0; i < 8; i++)
    if (trace->before[i] != trace->after[i])
      return AXL_E_RETURN;
  if (s != AX_OK)
    return AXL_E_APP;
  if (out->kind != AX_RESULT_U32 && out->kind != AX_RESULT_OBJECT
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
      && !(out->kind == AX_RESULT_HOME_INPUT && (api->capabilities & AX_CAP_HOME_INPUT))
#endif
  )
    return AXL_E_RETURN;
  return AXL_OK;
}
int32_t axl_unload(const struct axl_io* io, struct axl_image* im) {
  if (!im || !axl_io_valid(io))
    return AXL_E_ARGUMENT;
  if (im->busy)
    return AXL_E_BUSY;
  if (im->allocation) {
    axl_zero(im->allocation, im->allocation_bytes);
    io->release(io->user, im->allocation);
  }
  axl_zero(im, sizeof(*im));
  return AXL_OK;
}
int32_t axl_run(const struct axl_io* io, const struct ax_api* api, uint32_t id,
                const struct ax_call* call, struct ax_result* out, struct axl_trace* trace) {
  struct axl_image im = {0};
  struct axl_record r;
  uint32_t file;
  int32_t s;
  s = axl_find(io, id, &r, &file);
  if (s)
    return s;
  if (r.state == 3)
    return AXL_E_DISABLED;
  s = axl_load(io, file, api, &im);
  if (s)
    return s;
  if (im.h.app_id != r.app_id || im.h.version != r.version || im.h.crc != r.content_crc ||
      im.h.file_bytes != r.file_bytes)
    s = AXL_E_CONFLICT;
  else
    s = axl_invoke(&im, api, call, out, trace);
  axl_unload(io, &im);
  return s;
}
