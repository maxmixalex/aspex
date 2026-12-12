#include "internal.h"
#include "stock_memory.h"
#include "stock_storage.h"
#include "stock_value.h"
#include "ax_catalog.h"
#include "stock_profile.h"
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
#include "home_input.h"
#endif

#define JOURNAL_MAGIC 0x4A525841u
#define DISABLED_BANK 0xFFFFFFFFu
#define MISSING_FILE 0xF030500Cu
#define STREAM_BYTES 512u
static const char* const names[] = {"AXRTSTG.bin", "AXRT0.bin", "AXRT1.bin", "AXRJ0.dat",
                                    "AXRJ1.dat"};
struct journal {
  uint32_t magic, format, sequence, bank, version, crc, file_bytes, checksum;
};
struct journals {
  struct journal record[2];
  uint32_t valid;
  int newest;
};
struct module {
  void* allocation;
  uint8_t* raw;
  uint32_t allocation_bytes;
  struct axrt_header header;
};
_Static_assert(sizeof(struct journal) == 32, "Runtime journal");

static void copy(void* out, const void* in, uint32_t n) {
  uint8_t* d = out;
  const uint8_t* s = in;
  while (n--)
    *d++ = *s++;
}
static void zero(void* out, uint32_t n) {
  volatile uint8_t* d = out;
  while (n--)
    *d++ = 0;
}
static uint32_t crc_update(uint32_t crc, const uint8_t* p, uint32_t n, uint32_t offset,
                           uint32_t omitted) {
  for (uint32_t i = 0; i < n; i++) {
    uint32_t at = offset + i;
    uint32_t v = (at >= omitted && at - omitted < 4u) ? 0u : p[i];
    crc ^= v;
    for (uint32_t bit = 0; bit < 8; bit++)
      crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
  }
  return crc;
}
static uint32_t crc_bytes(const uint8_t* p, uint32_t n, uint32_t omitted) {
  return ~crc_update(~0u, p, n, 0, omitted);
}
static int32_t open_file(uint32_t file, int write) {
  uint16_t name[16];
  uint32_t i = 0;
  if (file >= 5)
    return AX_BOOT_E_ARGUMENT;
  do {
    name[i] = (uint8_t)names[file][i];
  } while (name[i++] && i < 16);
  return ((int32_t (*)(const uint16_t*, const char*))AX_STOCK(FILE_OPEN))(name, write ? "w" : "r");
}
static int32_t read_file(int32_t h, void* p, uint32_t n) {
  return ((int32_t (*)(int32_t, void*, uint32_t))AX_STOCK(FILE_READ))(h, p, n);
}
static int32_t write_file(int32_t h, const void* p, uint32_t n) {
  return ((int32_t (*)(int32_t, const void*, uint32_t))AX_STOCK(FILE_WRITE))(h, p, n);
}
static int32_t close_file(int32_t h) {
  return ((int32_t (*)(int32_t))AX_STOCK(FILE_CLOSE))(h);
}
static int32_t seek_file(int32_t h, uint32_t offset) {
  return ((int32_t (*)(int32_t, int32_t, uint32_t))AX_STOCK(FILE_SEEK))(h, (int32_t)offset, 0);
}
static int32_t replace(uint32_t file, const void* p, uint32_t n) {
  int32_t h = open_file(file, 1);
  if (h < 0)
    return AX_BOOT_E_IO;
  const uint8_t* bytes = p;
  uint32_t done = 0;
  int32_t status = AX_BOOT_OK;
  while (done < n) {
    uint32_t chunk = n - done;
    if (chunk > 512u)
      chunk = 512u;
    int32_t wrote = write_file(h, bytes + done, chunk);
    if (wrote <= 0 || (uint32_t)wrote > chunk) {
      status = AX_BOOT_E_IO;
      break;
    }
    done += (uint32_t)wrote;
  }
  if (close_file(h))
    status = AX_BOOT_E_IO;
  return status;
}
static void unload(struct module* m) {
  if (m->allocation) {
    zero(m->allocation, m->allocation_bytes);
    ax_stock_release(m->allocation);
  }
  zero(m, sizeof(*m));
}
static int32_t header_check(const struct axrt_header* h, uint32_t* allocation) {
  if (h->magic != AXRT_MAGIC || (h->format != AXRT_FORMAT && h->format != AXRT_PAIR_FORMAT) ||
      h->header_bytes != 64 || h->flags || !h->module_version || h->image_bytes < 4 ||
      (h->image_bytes & 3) || (h->bss_bytes & 3) || (h->entry_offset & ~1u) >= h->image_bytes ||
      (!(h->entry_offset & 1) && (h->entry_offset & 3)))
    return AX_BOOT_E_FORMAT;
  if ((h->format == AXRT_FORMAT &&
       (h->reserved[0] || h->reserved[1] || h->reserved[2] || h->reserved[3])) ||
      (h->format == AXRT_PAIR_FORMAT &&
       (h->reserved[0] < 64 || h->reserved[2] != AXRT_SHELL_MODULE_ABI || h->reserved[3])))
    return AX_BOOT_E_FORMAT;
  if (h->firmware_revision != AX_BOOT_REVISION)
    return AX_BOOT_E_FIRMWARE;
  /* Environment Bootstrap requires the resident Shell dispatch contract.
   * Apply this gate to staging, active banks and every fallback. */
  if (h->module_version < AX_BOOT_MIN_RUNTIME)
    return AX_BOOT_E_VERSION;
  if (h->image_bytes > UINT32_MAX - 64 || h->bss_bytes > UINT32_MAX - 64 - h->image_bytes ||
      h->reloc_count > h->image_bytes / 4 ||
      h->reloc_count > (UINT32_MAX - 64 - h->image_bytes) / 4 ||
      h->reserved[0] > UINT32_MAX - 64 - h->image_bytes - 4 * h->reloc_count ||
      h->file_bytes != 64 + h->image_bytes + 4 * h->reloc_count + h->reserved[0] ||
      h->file_bytes > INT32_MAX)
    return AX_BOOT_E_FORMAT;
  /* Relocation records are load-time input, not resident Runtime state.
   * read_module consumes them in bounded batches before publishing code. */
  uint32_t n = 64 + h->image_bytes + h->bss_bytes;
  if (n > UINT32_MAX - 32)
    return AX_BOOT_E_FORMAT;
  *allocation = n + 7;
  return AX_BOOT_OK;
}
static int relocation_site(const struct axrt_header* h, uint32_t index, uint32_t previous,
                           uint32_t site) {
  return !(site & 3u) && site <= h->image_bytes - 4u && (!index || site > previous);
}
static int relocation_target(const struct axrt_header* h, uint32_t target) {
  return (target & ~1u) < h->image_bytes + h->bss_bytes;
}
/* Installation checks integrity without allocating an executable image or BSS.
 * Reuse one fixed block for the CRC pass and relocation-table batches. Original
 * seek/read then checks each relocation's image word against the same predicates
 * used by the executing loader. A short read is an I/O failure, never permission
 * to overwrite a potentially valid recovery bank. */
static int32_t inspect_payload(int32_t fd, uint32_t start, struct axrt_header* header,
                               const struct axrt_header* parent) {
  int32_t status = AX_BOOT_E_IO;
  uint32_t block[STREAM_BYTES / 4], allocation;
  if (start && seek_file(fd, start))
    return AX_BOOT_E_IO;
  if (read_file(fd, header, sizeof(*header)) != (int32_t)sizeof(*header))
    return AX_BOOT_E_IO;
  status = header_check(header, &allocation);
  if (status)
    return status;
  if (parent &&
      (header->format != AXRT_FORMAT || header->module_version != parent->module_version ||
       header->file_bytes != parent->reserved[0] || header->crc32 != parent->reserved[1]))
    return AX_BOOT_E_FORMAT;
  uint32_t crc = crc_update(~0u, (const uint8_t*)header, sizeof(*header), 0, 40);
  for (uint32_t offset = sizeof(*header); offset < header->file_bytes;) {
    uint32_t count = header->file_bytes - offset;
    if (count > sizeof(block))
      count = sizeof(block);
    if (read_file(fd, block, count) != (int32_t)count) {
      return AX_BOOT_E_IO;
    }
    crc = crc_update(crc, (const uint8_t*)block, count, offset, 40);
    offset += count;
  }
  if (!parent) {
    uint8_t extra;
    int32_t end = read_file(fd, &extra, 1);
    if (end)
      return end < 0 ? AX_BOOT_E_IO : AX_BOOT_E_FORMAT;
  }
  if (~crc != header->crc32) {
    return AX_BOOT_E_CRC;
  }
  uint32_t previous = 0;
  for (uint32_t index = 0; index < header->reloc_count;) {
    uint32_t count = header->reloc_count - index;
    if (count > STREAM_BYTES / 4)
      count = STREAM_BYTES / 4;
    if (seek_file(fd, start + 64 + header->image_bytes + 4 * index) ||
        read_file(fd, block, 4 * count) != (int32_t)(4 * count)) {
      return AX_BOOT_E_IO;
    }
    for (uint32_t i = 0; i < count; ++i, ++index) {
      uint32_t site = block[i], target;
      if (!relocation_site(header, index, previous, site)) {
        return AX_BOOT_E_RELOC;
      }
      if (seek_file(fd, start + 64 + site) ||
          read_file(fd, &target, sizeof(target)) != (int32_t)sizeof(target)) {
        return AX_BOOT_E_IO;
      }
      if (!relocation_target(header, target)) {
        return AX_BOOT_E_RELOC;
      }
      previous = site;
    }
  }
  if (header->format == AXRT_PAIR_FORMAT) {
    struct axrt_header shell;
    return inspect_payload(fd, 64 + header->image_bytes + 4 * header->reloc_count, &shell, header);
  }
  return AX_BOOT_OK;
}
static int32_t inspect_module(uint32_t file, struct axrt_header* header) {
  int32_t fd = open_file(file, 0);
  if (fd < 0)
    return (uint32_t)fd == MISSING_FILE ? AX_BOOT_E_ABSENT : AX_BOOT_E_IO;
  int32_t status = inspect_payload(fd, 0, header, 0);
  if (close_file(fd))
    status = AX_BOOT_E_IO;
  return status;
}
static int32_t copy_staged(uint32_t file, uint32_t bytes) {
  int32_t source_close, destination_close;
  int32_t source = open_file(0, 0);
  if (source < 0)
    return AX_BOOT_E_IO;
  int32_t destination = open_file(file, 1), status = AX_BOOT_E_IO;
  if (destination < 0) {
    close_file(source);
    return AX_BOOT_E_IO;
  }
  uint8_t block[STREAM_BYTES];
  for (uint32_t offset = 0; offset < bytes;) {
    uint32_t count = bytes - offset;
    if (count > sizeof(block))
      count = sizeof(block);
    if (read_file(source, block, count) != (int32_t)count ||
        write_file(destination, block, count) != (int32_t)count)
      goto closed;
    offset += count;
  }
  uint8_t extra;
  int32_t end = read_file(source, &extra, 1);
  status = !end ? AX_BOOT_OK : end < 0 ? AX_BOOT_E_IO : AX_BOOT_E_FORMAT;
closed:
  source_close = close_file(source);
  destination_close = close_file(destination);
  return source_close || destination_close ? AX_BOOT_E_IO : status;
}
static int32_t read_module(uint32_t file, struct module* m) {
  zero(m, sizeof(*m));
  int32_t fd = open_file(file, 0);
  if (fd < 0)
    return (uint32_t)fd == MISSING_FILE ? AX_BOOT_E_ABSENT : AX_BOOT_E_IO;
  int32_t status = AX_BOOT_E_FORMAT;
  if (read_file(fd, &m->header, 64) != 64)
    goto closed;
  status = header_check(&m->header, &m->allocation_bytes);
  if (status)
    goto closed;
  m->allocation = ax_stock_allocate(m->allocation_bytes);
  if (!m->allocation) {
    status = AX_BOOT_E_MEMORY;
    goto closed;
  }
  m->raw = (uint8_t*)m->allocation + ((0u - (uintptr_t)m->allocation) & 7u);
  copy(m->raw, &m->header, 64);
  if (read_file(fd, m->raw + 64, m->header.image_bytes) != (int32_t)m->header.image_bytes) {
    status = AX_BOOT_E_IO;
    goto closed;
  }
  uint32_t crc = crc_update(~0u, m->raw, 64 + m->header.image_bytes, 0, 40);
  uint32_t block[STREAM_BYTES / 4], previous = 0;
  int32_t relocation_status = AX_BOOT_OK;
  /* The owned image remains private and unexecutable throughout validation.
   * Hash the original image first, then each unmodified relocation batch.
   * Strictly increasing sites mean no relocated word can be read again as a
   * later site's original target. On any error unload erases the whole block.
   * Keep consuming the stream after a bad relocation so CRC retains its
   * existing precedence; neither error can reach code publication. */
  for (uint32_t index = 0; index < m->header.reloc_count;) {
    uint32_t count = m->header.reloc_count - index;
    if (count > STREAM_BYTES / 4)
      count = STREAM_BYTES / 4;
    if (read_file(fd, block, count * 4) != (int32_t)(count * 4)) {
      status = AX_BOOT_E_IO;
      goto closed;
    }
    crc = crc_update(crc, (const uint8_t*)block, count * 4, 64 + m->header.image_bytes + index * 4,
                     40);
    for (uint32_t i = 0; i < count; ++i, ++index) {
      uint32_t site = block[i];
      if (relocation_status)
        continue;
      if (!relocation_site(&m->header, index, previous, site) ||
          !relocation_target(&m->header, *(const uint32_t*)(m->raw + 64 + site))) {
        relocation_status = AX_BOOT_E_RELOC;
        continue;
      }
      *(uint32_t*)(m->raw + 64 + site) += (uint32_t)(uintptr_t)(m->raw + 64);
      previous = site;
    }
  }
  uint32_t overlay_offset = 64 + m->header.image_bytes + 4 * m->header.reloc_count;
  for (uint32_t offset = overlay_offset; offset < m->header.file_bytes;) {
    uint32_t count = m->header.file_bytes - offset;
    if (count > sizeof(block))
      count = sizeof(block);
    if (read_file(fd, block, count) != (int32_t)count) {
      status = AX_BOOT_E_IO;
      goto closed;
    }
    crc = crc_update(crc, (const uint8_t*)block, count, offset, 40);
    offset += count;
  }
  uint8_t extra;
  int32_t end = read_file(fd, &extra, 1);
  if (end) {
    status = end < 0 ? AX_BOOT_E_IO : AX_BOOT_E_FORMAT;
    goto closed;
  }
  status = ~crc == m->header.crc32 ? relocation_status : AX_BOOT_E_CRC;
  if (!status && m->header.format == AXRT_PAIR_FORMAT) {
    struct axrt_header shell;
    status = inspect_payload(fd, overlay_offset, &shell, &m->header);
  }
closed:
  if (close_file(fd))
    status = AX_BOOT_E_IO;
  if (status)
    unload(m);
  return status;
}
static int journal_valid(const struct journal* j) {
  return j->magic == JOURNAL_MAGIC && j->format == 1 && j->sequence &&
         j->checksum == crc_bytes((const uint8_t*)j, 28, UINT32_MAX) &&
         ((j->bank < 2 && j->version && j->file_bytes >= 64) ||
          (j->bank == DISABLED_BANK && !j->version && !j->file_bytes && !j->crc));
}
static int32_t read_journals(struct journals* j) {
  zero(j, sizeof(*j));
  j->newest = -1;
  for (uint32_t i = 0; i < 2; i++) {
    int32_t fd = open_file(3 + i, 0);
    if (fd < 0) {
      if ((uint32_t)fd == MISSING_FILE)
        continue;
      return AX_BOOT_E_IO;
    }
    int32_t n = read_file(fd, &j->record[i], 32);
    uint8_t extra = 0;
    int32_t end = n == 32 ? read_file(fd, &extra, 1) : 0, closed = close_file(fd);
    if (n < 0 || end < 0 || closed)
      return AX_BOOT_E_IO;
    if (n != 32 || end || !journal_valid(&j->record[i]))
      continue;
    j->valid |= 1u << i;
    if (j->newest < 0 || j->record[i].sequence > j->record[j->newest].sequence)
      j->newest = (int)i;
  }
  if (j->valid == 3 && j->record[0].sequence == j->record[1].sequence)
    return AX_BOOT_E_STATE;
  return AX_BOOT_OK;
}
static int32_t load_record(const struct journal* j, struct module* m) {
  int32_t status = read_module(1 + j->bank, m);
  if (status)
    return status;
  if (m->header.module_version != j->version || m->header.crc32 != j->crc ||
      m->header.file_bytes != j->file_bytes) {
    unload(m);
    return AX_BOOT_E_STATE;
  }
  return AX_BOOT_OK;
}
static int32_t inspect_record(const struct journal* j) {
  struct axrt_header header;
  int32_t status = inspect_module(1 + j->bank, &header);
  if (status)
    return status;
  return header.module_version == j->version && header.crc32 == j->crc &&
                 header.file_bytes == j->file_bytes
             ? AX_BOOT_OK
             : AX_BOOT_E_STATE;
}
static int32_t select_module(const struct journals* j, struct module* m, int* selected) {
  if (m)
    zero(m, sizeof(*m));
  *selected = -1;
  if (j->newest < 0)
    return AX_BOOT_E_ABSENT;
  if (j->record[j->newest].bank == DISABLED_BANK)
    return AX_BOOT_E_DISABLED;
  int32_t failure = AX_BOOT_E_ABSENT;
  for (uint32_t pass = 0; pass < 2; pass++) {
    uint32_t i = (uint32_t)j->newest ^ pass;
    if (!(j->valid & (1u << i)) || j->record[i].bank == DISABLED_BANK)
      continue;
    failure = m ? load_record(&j->record[i], m) : inspect_record(&j->record[i]);
    if (!failure) {
      *selected = (int)i;
      return AX_BOOT_OK;
    }
  }
  return failure;
}
static uint32_t module_state(int32_t status) {
  return !status                        ? AX_BOOT_ACTIVE
         : status == AX_BOOT_E_DISABLED ? AX_BOOT_DISABLED
         : status == AX_BOOT_E_ABSENT   ? AX_BOOT_ABSENT
                                        : AX_BOOT_INVALID;
}
uint32_t ax_boot_catalog_state(void) {
  struct journals j;
  int selected;
  int32_t status = read_journals(&j);
  if (status)
    return AX_BOOT_INVALID;
  /* Catalog status describes the installed package's integrity. Actual
   * dispatch still allocates executable memory and may report exhaustion. */
  status = select_module(&j, 0, &selected);
  return module_state(status);
}
static int32_t commit_keep(struct journals* all, struct journal* next, int keep) {
  if (all->newest < -1 || all->newest > 1 || keep < -1 || keep > 1)
    return AX_BOOT_E_STATE;
  uint32_t seq = all->newest < 0 ? 0 : all->record[all->newest].sequence;
  if (seq == UINT32_MAX)
    return AX_BOOT_E_STATE;
  int preserved = keep >= 0 ? keep : all->newest;
  uint32_t slot = preserved == 0 ? 1u : 0u;
  next->magic = JOURNAL_MAGIC;
  next->format = 1;
  next->sequence = seq + 1;
  next->checksum = crc_bytes((const uint8_t*)next, 28, UINT32_MAX);
  /* Make validated bank contents durable before publishing their journal.
   * Filesystem cache flush alone does not commit the original NAND mapper. */
  if (ax_stock_storage_sync())
    return AX_BOOT_E_IO;
  int32_t s = replace(3 + slot, next, 32);
  if (s)
    return s;
  if (ax_stock_storage_sync())
    return AX_BOOT_E_IO;
  struct journals verify;
  s = read_journals(&verify);
  if (s)
    return s;
  if (verify.newest != (int)slot || verify.record[slot].sequence != next->sequence ||
      verify.record[slot].checksum != next->checksum)
    return AX_BOOT_E_IO;
  *all = verify;
  return AX_BOOT_OK;
}
static int32_t commit(struct journals* all, struct journal* next) {
  return commit_keep(all, next, -1);
}
static int32_t put(uint32_t offset, const ax_value* value, uint32_t* result) {
  uint8_t block[AX_BOOT_CHUNK_BYTES];
  int32_t n = ax_stock_hex(value, block, sizeof(block));
  if (n < 0) {
    uint32_t word;
    if (ax_boot_read_u31(value, &word) || word > 65535)
      return AX_BOOT_E_ARGUMENT;
    block[0] = (uint8_t)word;
    block[1] = (uint8_t)(word >> 8);
    n = 2;
  }
  if (!n || offset > INT32_MAX - (uint32_t)n)
    return AX_BOOT_E_ARGUMENT;
  uint32_t bytes = offset + (uint32_t)n;
  uint8_t* copy_buffer = ax_stock_allocate(bytes);
  if (!copy_buffer)
    return AX_BOOT_E_MEMORY;
  int32_t status = AX_BOOT_E_IO, fd = open_file(0, 0);
  if (fd < 0)
    goto finished;
  int32_t got = offset ? read_file(fd, copy_buffer, offset) : 0;
  uint8_t extra;
  int32_t end = got == (int32_t)offset ? read_file(fd, &extra, 1) : -1;
  int32_t closed = close_file(fd);
  if (got != (int32_t)offset || end || closed) {
    status = AX_BOOT_E_STATE;
    goto finished;
  }
  copy(copy_buffer + offset, block, (uint32_t)n);
  status = replace(0, copy_buffer, bytes);
  if (!status)
    *result = bytes;
finished:
  zero(copy_buffer, bytes);
  ax_stock_release(copy_buffer);
  return status;
}
static int32_t seal(struct journals* j, uint32_t* result, int executing, int builtin) {
  struct axrt_header staged;
  int32_t s = inspect_module(0, &staged);
  if (s)
    return s;
  int latest = -1, protected = -1;
  for (uint32_t i = 0; i < 2; i++)
    if ((j->valid & (1u << i)) && j->record[i].bank < 2 &&
        (latest < 0 || j->record[i].sequence > j->record[latest].sequence))
      latest = (int)i;
  if (!builtin && latest >= 0 && staged.module_version <= j->record[latest].version) {
    int exact_reinstall = j->newest >= 0 && j->record[j->newest].bank == DISABLED_BANK &&
                          staged.module_version == j->record[latest].version &&
                          staged.crc32 == j->record[latest].crc &&
                          staged.file_bytes == j->record[latest].file_bytes;
    if (!exact_reinstall)
      return AX_BOOT_E_VERSION;
  }
  /* A synchronous Runtime callback is bound to the journal that dispatch
   * actually loaded. Always retain that bank, including across repeated
   * updates: a newly published bank may be valid but unable to execute.
   * Management without a running Runtime retains its conservative load check. */
  if (executing >= 0) {
    if (executing > 1 || !(j->valid & (1u << executing)) ||
        j->record[executing].bank == DISABLED_BANK)
      return AX_BOOT_E_STATE;
    s = inspect_record(&j->record[executing]);
    if (s)
      return s;
    protected = executing;
  } else if (latest >= 0)
    for (uint32_t pass = 0; pass < 2; pass++) {
      uint32_t i = (uint32_t)latest ^ pass;
      if (!(j->valid & (1u << i)) || j->record[i].bank == DISABLED_BANK)
        continue;
      s = inspect_record(&j->record[i]);
      if (!s) {
        struct module existing;
        s = load_record(&j->record[i], &existing);
        if (!s)
          unload(&existing);
      }
      if (!s) {
        protected = (int)i;
        break;
      }
      if (s == AX_BOOT_E_IO || s == AX_BOOT_E_MEMORY)
        return s;
    }
  uint32_t bank = protected < 0 ? 0 : (j->record[protected].bank ^ 1u);
  struct journal next = {0, 0, 0, bank, staged.module_version, staged.crc32, staged.file_bytes, 0};
  s = copy_staged(1 + bank, staged.file_bytes);
  if (s)
    return s;
  s = inspect_record(&next);
  if (s)
    return s;
  s = commit_keep(j, &next, protected);
  if (!s)
    *result = next.version;
  return s;
}
static int32_t rollback(struct journals* j, uint32_t* result) {
  if (j->newest < 0)
    return AX_BOOT_E_ABSENT;
  uint32_t other = (uint32_t)j->newest ^ 1u;
  if (!(j->valid & (1u << other)) || j->record[other].bank == DISABLED_BANK)
    return AX_BOOT_E_ABSENT;
  struct module previous;
  int32_t s = load_record(&j->record[other], &previous);
  if (s)
    return s;
  unload(&previous);
  int keep = (int)other;
  if (j->record[j->newest].bank != DISABLED_BANK) {
    struct module current;
    s = load_record(&j->record[j->newest], &current);
    if (!s) {
      unload(&current);
      keep = j->newest;
    } else if (s == AX_BOOT_E_IO || s == AX_BOOT_E_MEMORY)
      return s;
  }
  /* If current code is invalid, never truncate the only valid fallback
     journal. A valid current module remains the recovery choice otherwise. */
  struct journal next = j->record[other];
  s = commit_keep(j, &next, keep);
  if (!s)
    *result = next.version;
  return s;
}
static int32_t runtime_seal(uint32_t* version, int executing) {
  if (!version)
    return AX_BOOT_E_ARGUMENT;
  *version = 0;
  ax_catalog_invalidate_view();
  struct journals journals;
  int32_t status = read_journals(&journals);
  if (!status)
    status = seal(&journals, version, executing, 0);
  /* Failed publication may still have written an inactive bank. Preserve
   * the original error while committing any completed file operations. */
  int32_t synchronized = ax_stock_storage_sync();
  return status ? status : synchronized ? AX_BOOT_E_IO : AX_BOOT_OK;
}
/* Immutable callback choices carry the selected journal slot without a
 * writable global, retained pointer, dynamic trampoline or ABI extension. */
static int32_t runtime_seal0(uint32_t* version) {
  return runtime_seal(version, 0);
}
static int32_t runtime_seal1(uint32_t* version) {
  return runtime_seal(version, 1);
}
__attribute__((noinline)) int32_t ax_boot_manage(uint32_t op, uint32_t offset,
                                                 const ax_value* value, uint32_t* result) {
  ax_catalog_invalidate_view();
  *result = 0;
  if (op == AX_RT_PUT)
    return put(offset, value, result);
  uint32_t unused;
  if (ax_boot_read_u31(value, &unused) || unused)
    return AX_BOOT_E_ARGUMENT;
  if (op == AX_RT_SYNC) {
    if (offset)
      return AX_BOOT_E_ARGUMENT;
    return ax_stock_storage_sync() ? AX_BOOT_E_IO : AX_BOOT_OK;
  }
  if (op == AX_RT_BEGIN) {
    if (offset)
      return AX_BOOT_E_ARGUMENT;
    int32_t s = replace(0, 0, 0);
    if (!s)
      *result = 1;
    return s;
  }
  struct journals j;
  int32_t s = read_journals(&j);
  if (s)
    return s;
  if (op == AX_RT_QUERY) {
    struct module m;
    int selected;
    s = select_module(&j, &m, &selected);
    const struct journal* active = selected < 0 ? 0 : &j.record[selected];
    switch (offset) {
    case 0:
      *result = active ? active->version : 0;
      break;
    case 1:
      *result = module_state(s);
      break;
    case 2:
      *result = j.newest < 0 ? 0 : j.record[j.newest].sequence;
      break;
    case 3:
      *result = active ? active->bank + 1 : 0;
      break;
    case 4:
      *result = active ? active->file_bytes : 0;
      break;
    case 5:
      *result = active ? active->crc : 0;
      break;
    case 6:
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
      *result = AX_BOOT_HOME_INPUT_ABI;
#else
      *result = AX_BOOT_ABI;
#endif
      break;
    case 7:
      *result = (uint32_t)(-s);
      break;
    default:
      unload(&m);
      return AX_BOOT_E_ARGUMENT;
    }
    unload(&m);
    return AX_BOOT_OK;
  }
  if (offset)
    return AX_BOOT_E_ARGUMENT;
  if (op == AX_RT_SEAL)
    return seal(&j, result, -1, 0);
  if (op == AX_RT_ROLLBACK)
    return rollback(&j, result);
  if (op == AX_RT_REMOVE || op == AX_RT_PURGE) {
    if (op == AX_RT_REMOVE && j.newest >= 0 && j.record[j.newest].bank == DISABLED_BANK)
      return ax_stock_storage_sync() ? AX_BOOT_E_IO : AX_BOOT_OK;
    struct journal disabled = {0, 0, 0, DISABLED_BANK, 0, 0, 0, 0};
    s = commit(&j, &disabled);
    if (s)
      return s;
    if (op == AX_RT_REMOVE)
      return AX_BOOT_OK;
    /* Both committed journals become tombstones before code is removed. */
    s = commit(&j, &disabled);
    if (s)
      return s;
    for (uint32_t file = 0; file < 3; file++) {
      s = replace(file, 0, 0);
      if (s)
        return s;
    }
    return ax_stock_storage_sync() ? AX_BOOT_E_IO : AX_BOOT_OK;
  }
  return AX_BOOT_E_ARGUMENT;
}
/* Recovery payload is immutable Aspex code embedded by the platform builder.
 * It is copied through the same staged readback, inactive bank and journal
 * transaction as an ordinary update. It never resides in the public FAT. */
extern const uint8_t ax_boot_recovery_start[], ax_boot_recovery_end[];
static int32_t builtin_header(struct axrt_header* header) {
  uintptr_t start = (uintptr_t)ax_boot_recovery_start, end = (uintptr_t)ax_boot_recovery_end;
  if (end < start || end - start > 0x7fffffffu)
    return AX_BOOT_E_FORMAT;
  uint32_t bytes = (uint32_t)(end - start), allocation;
  if (!bytes)
    return AX_BOOT_E_ABSENT;
  if (bytes < AXRT_HEADER_BYTES)
    return AX_BOOT_E_FORMAT;
  copy(header, ax_boot_recovery_start, sizeof(*header));
  int32_t status = header_check(header, &allocation);
  if (status)
    return status;
  if (header->file_bytes != bytes)
    return AX_BOOT_E_FORMAT;
  return crc_bytes(ax_boot_recovery_start, bytes, 40) == header->crc32 ? AX_BOOT_OK : AX_BOOT_E_CRC;
}
int32_t ax_boot_bundled_update(uint32_t* current, uint32_t* bundled) {
  if (!current || !bundled)
    return AX_BOOT_E_ARGUMENT;
  *current = *bundled = 0;
  struct axrt_header header;
  int32_t status = builtin_header(&header);
  /* Builds without a bundled Runtime retain their ordinary launch behavior. */
  if (status == AX_BOOT_E_ABSENT)
    return 0;
  if (status)
    return status;
  struct journals journals;
  int selected;
  status = read_journals(&journals);
  if (!status)
    status = select_module(&journals, 0, &selected);
  if (status)
    return status;
  *current = journals.record[selected].version;
  *bundled = header.module_version;
  return *bundled > *current;
}
int32_t ax_boot_restore_builtin(uint32_t* version) {
  if (!version)
    return AX_BOOT_E_ARGUMENT;
  *version = 0;
  struct axrt_header header;
  int32_t status = builtin_header(&header);
  if (status)
    return status;
  struct journals journals;
  status = read_journals(&journals);
  if (!status)
    status = replace(0, ax_boot_recovery_start, header.file_bytes);
  if (!status)
    status = seal(&journals, version, -1, 1);
  int32_t synced = ax_stock_storage_sync();
  ax_catalog_invalidate_view();
  return status ? status : synced ? AX_BOOT_E_IO : AX_BOOT_OK;
}
int32_t ax_boot_rollback(uint32_t* version) {
  if (!version)
    return AX_BOOT_E_ARGUMENT;
  *version = 0;
  struct journals journals;
  int32_t status = read_journals(&journals);
  if (!status)
    status = rollback(&journals, version);
  int32_t synced = ax_stock_storage_sync();
  ax_catalog_invalidate_view();
  return status ? status : synced ? AX_BOOT_E_IO : AX_BOOT_OK;
}
struct module_source {
  uint32_t bank, offset;
  const struct axrt_header* expected;
};
static int32_t read_shell_module(void* context, uint32_t offset, void* data, uint32_t bytes) {
  const struct module_source* source = context;
  if (!source || !source->expected || !data || !bytes || offset > source->expected->reserved[0] ||
      bytes > source->expected->reserved[0] - offset)
    return AX_BOOT_E_ARGUMENT;
  int32_t fd = open_file(1 + source->bank, 0);
  if (fd < 0)
    return AX_BOOT_E_IO;
  struct axrt_header actual;
  int32_t status = AX_BOOT_E_IO;
  if (read_file(fd, &actual, sizeof(actual)) != (int32_t)sizeof(actual))
    goto done;
  /* The enclosing journal callback protects this exact selected bank across
   * repeated updates. Refuse replaced/damaged backing before copying bytes;
   * the Shell loader independently checks the complete nested CRC each time. */
  for (uint32_t i = 0; i < sizeof(actual); ++i)
    if (((const uint8_t*)&actual)[i] != ((const uint8_t*)source->expected)[i]) {
      status = AX_BOOT_E_STATE;
      goto done;
    }
  if (seek_file(fd, source->offset + offset) || read_file(fd, data, bytes) != (int32_t)bytes)
    goto done;
  status = (int32_t)bytes;
done:
  if (close_file(fd))
    status = AX_BOOT_E_IO;
  return status;
}
static int32_t dispatch(const struct ax_boot_request* request, uint32_t extra_capabilities,
                        uintptr_t* result) {
  struct journals j;
  struct module m;
  int selected;
  int32_t status = read_journals(&j);
  if (!status)
    status = select_module(&j, &m, &selected);
  if (status)
    return status;
  uint8_t* base = m.raw + 64;
  zero(base + m.header.image_bytes, m.header.bss_bytes);
  ax_stock_publish_code(base, m.header.image_bytes);
  struct module_source source = {j.record[selected].bank,
                                 64 + m.header.image_bytes + 4 * m.header.reloc_count, &m.header};
  const struct ax_boot_module_source shell = {sizeof(shell),        AXRT_SHELL_MODULE_ABI,
                                              m.header.reserved[0], m.header.module_version,
                                              m.header.reserved[1], &source,
                                              read_shell_module};
  int paired = m.header.format == AXRT_PAIR_FORMAT;
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
  struct ax_boot_home_state home_state = {0};
  const struct ax_boot_home_input home = {sizeof(home), &home_state, ax_boot_home_capture};
  int home_enabled = request->op == AX_BOOT_SHELL;
#endif
  const struct ax_boot_api api = {AX_BOOT_MAGIC,
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
                                  AX_BOOT_HOME_INPUT_ABI,
                                  sizeof(api),
#else
                                  AX_BOOT_ABI,
                                  offsetof(struct ax_boot_api, home_input),
#endif
                                  AX_BOOT_REVISION,
                                  &ax_catalog_class,
                                  AX_BOOT_CAP_ENVIRONMENT | AX_BOOT_CAP_RUNTIME_UPDATE |
                                      extra_capabilities | (paired ? AX_BOOT_CAP_SHELL_MODULE : 0)
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
                                      | (home_enabled ? AX_BOOT_CAP_HOME_INPUT : 0)
#endif
                                      ,
                                  selected == 0 ? runtime_seal0 : runtime_seal1,
                                  0,
                                  ax_boot_maintenance_arm,
                                  ax_boot_maintenance_cancel,
                                  paired ? &shell : 0,
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
                                  home_enabled ? &home : 0
#else
                                  0
#endif
  };
  *result = ax_boot_call((uintptr_t)base + m.header.entry_offset, &api, request);
  unload(&m);
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
  if (home_enabled) {
    uintptr_t requested = *result;
    *result = (uintptr_t)ax_boot_home_finish(&home_state, requested);
    if (requested == AX_BOOT_HOME_INPUT_READY && *result)
      *result = (uintptr_t)AX_BOOT_HOME_INPUT_CANCELLED;
  }
#endif
  return AX_BOOT_OK;
}
__attribute__((noinline)) uintptr_t ax_boot_dispatch(const struct ax_boot_request* request) {
  /* Public/ordinary dispatch cannot grant startup provenance even if a
   * caller constructs request 7. Only the private primary-thread gate can. */
  if (!request || request->op == AX_BOOT_MAINTENANCE)
    return (uintptr_t)AX_BOOT_E_ARGUMENT;
  uintptr_t result = 0;
  int32_t status = dispatch(request, 0, &result);
  if (status)
    return request->op == AX_BOOT_COMMAND ? AX_STOCK(OBJECT_ERROR) : (uintptr_t)status;
  return request->op == AX_BOOT_COMMAND && !result ? AX_STOCK(OBJECT_ERROR) : result;
}
int32_t ax_boot_dispatch_maintenance(const struct ax_boot_cold_context* context, int32_t* out) {
  if (!context || !out || context->magic != AX_BOOT_COLD_CONTEXT_MAGIC ||
      context->bytes != sizeof(*context) || context->format != 1 ||
      context->origin != AX_BOOT_ORIGIN_PRIMARY_RESTORE ||
      context->mode != AX_BOOT_MAINTENANCE_ARCHIVE_ONLY ||
      context->intent_phase != AX_BOOT_MAINTENANCE_ENTERED || context->reserved)
    return AX_BOOT_E_ARGUMENT;
  const struct ax_boot_request request = {AX_BOOT_MAINTENANCE,
                                          AX_BOOT_MAINTENANCE_ARCHIVE_ONLY,
                                          0,
                                          AX_BOOT_MAINTENANCE_APP_ID,
                                          0,
                                          0,
                                          context,
                                          0};
  uintptr_t result = 0;
  int32_t status = dispatch(&request, AX_BOOT_CAP_COLD_MAINTENANCE, &result);
  *out = (int32_t)result;
  /* Keep Bootstrap failures distinct from same-valued Runtime statuses,
   * particularly version -8 versus the helper's pre-mutation cancellation. */
  return status;
}
