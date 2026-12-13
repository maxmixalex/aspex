/* Promoted from the verified Rev19148 original-filesystem migration helper.
 * This standalone AXF uses original storage, not a replacement NAND mapper. */
#include "aspex.h"
#include "stock_profile.h"
#include "stock_assembly_profile.h"
#define AX_STRING_LITERAL_INNER(value) #value
#define AX_STRING_LITERAL(value) AX_STRING_LITERAL_INNER(value)
#include "aspex_text.h"
#include "aspex_boot.h"
#include <stdint.h>
#include "ax_migration.h"
#include "ax_uninstall.h"
#include "ax_diagnostic.h"
#include "ax_msc_archive.h"
#ifndef AX_UNINSTALL_LEGACY_ONLY
#define AX_UNINSTALL_LEGACY_ONLY 0
#endif
#ifndef AX_UNINSTALL_ARCHIVE_ONLY
#define AX_UNINSTALL_ARCHIVE_ONLY 0
#endif

struct entry {
  uint8_t attr, pad[3];
  uint32_t size, unused, next;
  char short_name[16];
  uint32_t location[2];
};
static struct ax_uninstall_chunk frame;
static uint32_t stream_crc;
static uint32_t crc_table[256];
static int archive_only, diagnostic_present;
static struct ax_boot_cold_context diagnostic;
static const struct ax_diagnostic_context* archive_transport;
static const struct ax_msc_archive_begin* archive_backing;
#if !AX_UNINSTALL_ARCHIVE_ONLY
struct purge_target {
  uint32_t index, size, attributes, crc;
  uint16_t name[260];
};
static struct purge_target purge[AX_UNINSTALL_MAX_PURGE];
static uint32_t purge_count, purge_found;
static uint32_t platform_purge, platform_ready;
static int purge_permitted(const uint16_t* name);
static int platform_name(const uint16_t* name);
static int quiet;
#endif
static volatile uint32_t delivered;
__attribute__((noinline)) void ax_uninstall_chunk(const struct ax_uninstall_chunk* p) {
  __asm__ volatile("" : : "r"(p) : "memory");
  ++delivered;
}
__attribute__((naked, noinline)) int ax_uninstall_findfirst(void* entry __attribute__((unused)),
                                                            const char* pattern
                                                            __attribute__((unused))) {
  __asm__ volatile("push {r4,lr}\nldr r3,=" AX_STRING_LITERAL(
      AX_ASM_FILE_FIND_FIRST) "\nblx r3\n.global "
                              "ax_uninstall_directory_return\nax_uninstall_directory_return:\npop "
                              "{r4,pc}\n");
}
static void clear(void* p, uint32_t bytes) {
  uint8_t* q = p;
  while (bytes--)
    *q++ = 0;
}
static uint32_t crc_byte(uint32_t value, uint8_t byte) {
  value ^= byte;
  for (uint32_t i = 0; i < 8; i++)
    value = (value >> 1) ^ ((0u - (value & 1u)) & 0xedb88320u);
  return value;
}
static uint32_t crc_update(uint32_t value, const void* data, uint32_t bytes) {
  const uint8_t* input = data;
  for (uint32_t i = 0; i < bytes; i++)
    value = (value >> 8) ^ crc_table[(value ^ input[i]) & 255u];
  return value;
}
static void crc_bytes(const void* data, uint32_t bytes) {
  stream_crc = crc_update(stream_crc, data, bytes);
}
static int emit(uint32_t type, int status) {
  frame.magic = 0x31434d41;
  frame.type = type;
  frame.status = status;
  frame.sequence = delivered;
  if (type == 1 || type == 4) {
    crc_bytes(&frame.type, 7u * 4u);
    crc_bytes(frame.name, frame.name_bytes);
    crc_bytes(frame.data, frame.bytes);
  }
#if !AX_UNINSTALL_ARCHIVE_ONLY
  if (!quiet)
#endif
    ax_uninstall_chunk(&frame);
  if (archive_transport) {
    int written = archive_transport->emit(archive_transport->context, &frame);
    if (!status)
      status = written;
  }
  return status;
}
static int last_short_alias;
static int open_entry(const struct entry* entry, const char* mode) {
  uint16_t alias[16];
  unsigned length = 0;
  while (length < 15 && entry->short_name[length]) {
    alias[length] = (uint8_t)entry->short_name[length];
    ++length;
  }
  alias[length] = 0;
  if (!length || length == 15)
    return -120;
#if !AX_UNINSTALL_ARCHIVE_ONLY
  if (mode[0] == 'w')
    return ((int (*)(const uint16_t*, const char*))AX_STOCK(FILE_OPEN))(
        last_short_alias ? alias : frame.name, mode);
#endif
  last_short_alias = 0;
  int result = ((int (*)(const uint16_t*, const char*))AX_STOCK(FILE_OPEN))(frame.name, mode);
  if (result >= 0 || (uint32_t)result != 0xf030500cu)
    return result;
  result = ((int (*)(const uint16_t*, const char*))AX_STOCK(FILE_OPEN))(alias, mode);
  if (result >= 0) {
    last_short_alias = 1;
    unsigned n = 0;
    while (n < 259 && frame.name[n])
      ++n;
    frame.name_bytes = 2 * n;
    frame.size = entry->size;
    frame.attributes = entry->attr;
    frame.bytes = 2 * length;
    for (unsigned i = 0; i < length; ++i) {
      frame.data[2 * i] = (uint8_t)alias[i];
      frame.data[2 * i + 1] = 0;
    }
    int emitted = emit(4, 0);
    if (emitted) {
      (void)((int (*)(int))AX_STOCK(FILE_CLOSE))(result);
      return emitted;
    }
  }
  return result;
}
static int export_files(void) {
  clear(&frame, sizeof(frame));
  stream_crc = 0xffffffffu;
#if !AX_UNINSTALL_ARCHIVE_ONLY
  if (quiet) {
    purge_found = 0;
    platform_purge = platform_ready = 0;
  }
#endif
  struct entry entry;
  clear(&entry, sizeof(entry));
  int d = ax_uninstall_findfirst(&entry, "*.*");
  if (d < 0)
    return emit(2, d);
  int status = 0, next = 0;
  frame.index = 0;
  frame.size = 400;
  frame.offset = 0;
  frame.bytes = 400;
  frame.attributes = AX_UNINSTALL_ARCHIVE_ONLY || archive_only ? 2u : AX_UNINSTALL_LEGACY_ONLY;
  frame.name_bytes = 0;
  for (uint32_t i = 0; i < 400; i++)
    // Rev19148 identity is checked before the helper runs; this is its Function template.
    // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
    frame.data[i] = ((const uint8_t*)AX_STOCK(FUNCTION_DEFAULTS))[i];
  status = emit(6, 0);
  if (status)
    goto finished;
  if (diagnostic_present) {
    frame.size = frame.bytes = sizeof(diagnostic);
    frame.attributes = 1;
    for (uint32_t i = 0; i < sizeof(diagnostic); ++i)
      frame.data[i] = ((const uint8_t*)&diagnostic)[i];
    status = emit(7, 0);
    if (status)
      goto finished;
  }
  frame.index = 0;
  do {
    if (!entry.next) {
      status = -126;
      break;
    }
    clear(frame.name, sizeof(frame.name));
    status = ((int (*)(int, int, uint16_t*))AX_STOCK(FILE_LONG_NAME))(d, (int)entry.next - 1,
                                                                      frame.name);
    if (status < 0)
      break;
    status = 0;
    if (frame.name[0] == '.' && (!frame.name[1] || (frame.name[1] == '.' && !frame.name[2])))
      continue;
    uint32_t n = 0;
    while (n < 259 && frame.name[n])
      ++n;
    if (!n || n == 259 || (entry.attr & 0x18u)) {
      status = -100;
      break;
    }
    frame.name_bytes = 2 * n;
    frame.size = entry.size;
    frame.attributes = entry.attr;
    frame.offset = 0;
    if (archive_backing) {
      uint32_t exact = frame.name_bytes == archive_backing->name_bytes;
      uint32_t folded = exact;
      for (uint32_t i = 0; i < n && folded; ++i) {
        uint16_t a = frame.name[i], b = archive_backing->backing_name[i];
        exact = exact && a == b;
        if (a >= 'a' && a <= 'z')
          a -= 'a' - 'A';
        if (b >= 'a' && b <= 'z')
          b -= 'a' - 'A';
        folded = a == b;
      }
      if (folded) {
        if (!exact || entry.size != archive_backing->backing_bytes) {
          status = AX_E_TYPE;
          break;
        }
        frame.bytes = 0;
        status = emit(AX_MSC_ARCHIVE_EXCLUDED_FRAME, 0);
        if (status)
          break;
        ++frame.index;
        continue;
      }
      /* A malformed long name must not hide the active container behind its
       * known short alias and accidentally archive the file being written. */
      uint32_t alias = archive_backing->name_bytes / 2u;
      if (alias < sizeof(entry.short_name) && !entry.short_name[alias]) {
        uint32_t same = 1;
        for (uint32_t i = 0; i < alias; ++i) {
          uint16_t a = (uint8_t)entry.short_name[i], b = archive_backing->backing_name[i];
          if (a >= 'a' && a <= 'z')
            a -= 'a' - 'A';
          if (b >= 'a' && b <= 'z')
            b -= 'a' - 'A';
          same = same && a == b;
        }
        if (same) {
          status = AX_E_TYPE;
          break;
        }
      }
    }
    int file = open_entry(&entry, "r");
    if (file < 0) {
      status = file;
      break;
    }
#if !AX_UNINSTALL_ARCHIVE_ONLY
    struct purge_target* selected = 0;
    if (quiet && purge_found < purge_count && purge[purge_found].index == frame.index) {
      if (AX_UNINSTALL_LEGACY_ONLY ||
          (!purge_permitted(frame.name) &&
           (last_short_alias || entry.size != 60 || !platform_name(frame.name))) ||
          (entry.attr & 0x1du)) {
        (void)((int (*)(int))AX_STOCK(FILE_CLOSE))(file);
        status = -123;
        break;
      }
      selected = &purge[purge_found++];
      selected->size = entry.size;
      selected->attributes = entry.attr;
      selected->crc = 0xffffffffu;
      clear(selected->name, sizeof(selected->name));
      if (last_short_alias) {
        for (uint32_t i = 0; i < 15 && entry.short_name[i]; i++)
          selected->name[i] = (uint8_t)entry.short_name[i];
      } else {
        for (uint32_t i = 0; i < n; i++)
          selected->name[i] = frame.name[i];
      }
    }
#endif
    do {
      uint32_t count = entry.size - frame.offset;
      if (count > sizeof(frame.data))
        count = sizeof(frame.data);
      uint32_t read = 0;
      while (read < count) {
        int got = ((int (*)(int, void*, unsigned))AX_STOCK(FILE_READ))(file, frame.data + read,
                                                                       count - read);
        if (got <= 0 || (unsigned)got > count - read) {
          status = got ? got : -101;
          break;
        }
        read += (unsigned)got;
      }
      if (status)
        break;
      frame.bytes = count;
#if !AX_UNINSTALL_ARCHIVE_ONLY
      if (selected) {
        if (platform_name(selected->name)) {
          if (platform_purge || frame.offset || count != 60 ||
              !ax_migration_platform_app(frame.data, count)) {
            status = -127;
            break;
          }
          platform_purge = 1;
        }
        selected->crc = crc_update(selected->crc, frame.data, count);
      }
#endif
      status = emit(1, 0);
      if (status)
        break;
      frame.offset += count;
    } while (frame.offset < entry.size);
    if (!status) {
      uint8_t tail;
      if (((int (*)(int, void*, unsigned))AX_STOCK(FILE_READ))(file, &tail, 1) != 0)
        status = -102;
    }
    int closed = ((int (*)(int))AX_STOCK(FILE_CLOSE))(file);
    if (!status && closed)
      status = closed;
    if (status)
      break;
    ++frame.index;
  } while ((next = ((int (*)(int, void*))AX_STOCK(FILE_FIND_NEXT))(d, &entry)) == 0);
  if (!status && next != (int)0xf030501fu)
    status = next ? next : -103;
finished:;
  int closed = ((int (*)(int))AX_STOCK(FILE_CLOSE))(d);
  if (!status && closed)
    status = closed;
#if !AX_UNINSTALL_ARCHIVE_ONLY
  if (!status && quiet && purge_found != purge_count)
    status = -118;
#endif
  frame.bytes = 0;
  frame.name_bytes = 0;
  frame.size = frame.offset = frame.attributes = 0;
  clear(frame.name, sizeof(frame.name));
  return emit(2, status);
}
static void hex(char* out, const char* label, uint32_t v) {
  while (*label)
    *out++ = *label++;
  for (int i = 7; i >= 0; --i)
    *out++ = "0123456789ABCDEF"[(v >> (i * 4)) & 15];
  *out = 0;
}

#if !AX_UNINSTALL_ARCHIVE_ONLY
#define INPUT_LIMIT AX_UNINSTALL_INPUT_LIMIT
#define POOL_BYTES AX_UNINSTALL_POOL_BYTES
static uint8_t input[INPUT_LIMIT];
union memory_pool {
  uint32_t alignment;
  uint8_t data[POOL_BYTES];
};
static union memory_pool pool;
struct block {
  uint32_t bytes, free;
  struct block* next;
  uint32_t reserved;
};
static struct block* first;
static void pool_reset(void) {
  first = (struct block*)pool.data;
  *first = (struct block){POOL_BYTES - sizeof(struct block), 1, 0, 0};
}
static void* allocate(void* context, uint32_t bytes) {
  (void)context;
  if (bytes > POOL_BYTES - 7)
    return 0;
  bytes = (bytes + 7u) & ~7u;
  if (!bytes)
    bytes = 8;
  for (struct block* b = first; b; b = b->next) {
    if (!b->free || b->bytes < bytes)
      continue;
    if (b->bytes - bytes >= sizeof(struct block) + 8) {
      struct block* tail = (struct block*)((uint8_t*)(b + 1) + bytes);
      *tail = (struct block){b->bytes - bytes - sizeof(struct block), 1, b->next, 0};
      b->next = tail;
      b->bytes = bytes;
    }
    b->free = 0;
    return b + 1;
  }
  return 0;
}
static void release(void* context, void* pointer) {
  (void)context;
  if (!pointer)
    return;
  ((struct block*)pointer)[-1].free = 1;
  for (struct block* b = first; b && b->next;) {
    if (b->free && b->next->free) {
      b->bytes += sizeof(struct block) + b->next->bytes;
      b->next = b->next->next;
    } else
      b = b->next;
  }
}
static uint32_t u32(const uint8_t* p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static int ending(const uint16_t* name, const char* suffix) {
  uint32_t n = 0, s = 0;
  while (name[n])
    ++n;
  while (suffix[s])
    ++s;
  if (n < s)
    return 0;
  for (uint32_t i = 0; i < s; ++i) {
    uint16_t c = name[n - s + i];
    if (c >= 'A' && c <= 'Z')
      c += 32;
    if (c != (uint8_t)suffix[i])
      return 0;
  }
  return 1;
}
static int platform_name(const uint16_t* name) {
  static const char canonical[] = "Aspex.hpapp";
  for (uint32_t i = 0; i < sizeof(canonical); ++i)
    if (name[i] != (uint8_t)canonical[i])
      return 0;
  return 1;
}
static int purge_permitted(const uint16_t* name) {
  /* Typed user objects are transformed or retained, never deleted by cleanup. */
  static const char* const suffixes[] = {".hpapp",  ".hpprgm",    ".hpappprgm",
                                         ".hpnote", ".hpappnote", ".hplist",
                                         ".hpmat",  ".hpgraph",   "calc.settings"};
  for (uint32_t i = 0; i < sizeof(suffixes) / sizeof(suffixes[0]); i++)
    if (ending(name, suffixes[i]))
      return 0;
  return 1;
}
int ax_uninstall_purge_files(void) {
  if (AX_UNINSTALL_LEGACY_ONLY || purge_count > AX_UNINSTALL_MAX_PURGE ||
      purge_found != purge_count)
    return -123;
  for (uint32_t i = 0; i < purge_count; i++) {
    const struct purge_target* target = &purge[i];
    int canonical = platform_name(target->name);
    if ((!purge_permitted(target->name) &&
         !(canonical && platform_purge && platform_ready && target->size == 60)) ||
        (target->attributes & 0x1du))
      return -123;
    int file = ((int (*)(const uint16_t*, const char*))AX_STOCK(FILE_OPEN))(target->name, "r");
    if (file < 0)
      return file;
    uint32_t crc = 0xffffffffu, at = 0;
    uint8_t canonical_body[60];
    clear(canonical_body, sizeof(canonical_body));
    int status = 0;
    if (((int (*)(int))AX_STOCK(FILE_SIZE))(file) != (int)target->size)
      status = -124;
    while (!status && at < target->size) {
      uint32_t count = target->size - at;
      if (count > sizeof(frame.data))
        count = sizeof(frame.data);
      int got = ((int (*)(int, void*, unsigned))AX_STOCK(FILE_READ))(file, frame.data, count);
      if (got <= 0 || (uint32_t)got > count) {
        status = -124;
        break;
      }
      if (canonical)
        for (uint32_t j = 0; j < (uint32_t)got; ++j)
          canonical_body[at + j] = frame.data[j];
      crc = crc_update(crc, frame.data, (uint32_t)got);
      at += (uint32_t)got;
    }
    if (!status && (crc != target->crc ||
                    ((int (*)(int, void*, unsigned))AX_STOCK(FILE_READ))(file, frame.data, 1) != 0))
      status = -124;
    if (!status && canonical && !ax_migration_platform_app(canonical_body, 60))
      status = -127;
    int closed = ((int (*)(int))AX_STOCK(FILE_CLOSE))(file);
    if (status || closed)
      return status ? status : closed;
    status = ((int (*)(const uint16_t*))AX_STOCK(FILE_UNLINK))(target->name);
    if (status)
      return status;
    file = ((int (*)(const uint16_t*, const char*))AX_STOCK(FILE_OPEN))(target->name, "r");
    if ((uint32_t)file != 0xf030500cu) {
      if (file >= 0)
        (void)((int (*)(int))AX_STOCK(FILE_CLOSE))(file);
      return -125;
    }
  }
  return 0;
}
static int same(const uint8_t* a, const uint8_t* b, uint32_t bytes) {
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int read_exact(int file, uint8_t* data, uint32_t bytes) {
  uint32_t at = 0;
  while (at < bytes) {
    int got = ((int (*)(int, void*, unsigned))AX_STOCK(FILE_READ))(file, data + at, bytes - at);
    if (got <= 0 || (uint32_t)got > bytes - at)
      return -121;
    at += (uint32_t)got;
  }
  return 0;
}
/* Streaming equivalent of the C AXCA envelope validator. Host classification
 * additionally validates workspace records before releasing the backup code.
 * Return 1 for an ordinary App, 0 for a prepared472-byte Function placeholder. */
int ax_uninstall_prepare_app(int file, uint32_t bytes, uint8_t* output, int reject_platform) {
  if (bytes < 4 || read_exact(file, output, 4))
    return -122;
  if (u32(output) != 15)
    return 1;
  if (bytes < 60 || read_exact(file, output + 4, 56))
    return -122;
  if (u32(output + 4) != 1 || u32(output + 24) != bytes - 28 || u32(output + 28) != 0x41435841u ||
      u32(output + 32) != 1 || u32(output + 36) != bytes - 28 || !u32(output + 40) ||
      u32(output + 40) > INT32_MAX || !u32(output + 44) || u32(output + 44) > INT32_MAX ||
      u32(output + 52) > 1 || u32(output + 56) != bytes - 60)
    return -122;
  uint32_t at = 60;
  while (at < bytes) {
    if (bytes - at < 8 || read_exact(file, frame.data, 8) || frame.data[2] || frame.data[3])
      return -122;
    uint32_t length = u32(frame.data + 4);
    if (length > bytes - at - 8 || length > UINT32_MAX - 3)
      return -122;
    uint32_t padded = (length + 3u) & ~3u;
    if (padded > bytes - at - 8)
      return -122;
    uint32_t read = 0;
    while (read < padded) {
      uint32_t count = padded - read;
      if (count > sizeof(frame.data))
        count = sizeof(frame.data);
      if (read_exact(file, frame.data, count))
        return -122;
      for (uint32_t i = 0; i < count; i++)
        if (read + i >= length && frame.data[i])
          return -122;
      read += count;
    }
    at += 8 + padded;
  }
  if (((int (*)(int, void*, unsigned))AX_STOCK(FILE_READ))(file, frame.data, 1) != 0)
    return -122;
  if (reject_platform && ax_migration_platform_app(output, bytes))
    return -127; /* The unique v3 entrance requires an explicit archived purge. */
  clear(output, 8);
  output[4] = 26;
  clear(output + 24, 448);
  output[24] = 0x90;
  output[25] = 1;
  for (uint32_t i = 0; i < 400; i++)
    // Read the pinned original Function defaults; no firmware bytes are bundled.
    // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
    output[28 + i] = ((const uint8_t*)AX_STOCK(FUNCTION_DEFAULTS))[i];
  return 0;
}
static int replace_entry(const struct entry* entry, const uint8_t* data, uint32_t bytes) {
  int file = open_entry(entry, "w");
  if (file < 0)
    return file;
  uint32_t at = 0;
  int status = 0;
  while (at < bytes) {
    int wrote =
        ((int (*)(int, const void*, unsigned))AX_STOCK(FILE_WRITE))(file, data + at, bytes - at);
    if (wrote <= 0 || (uint32_t)wrote > bytes - at) {
      status = -113;
      break;
    }
    at += (uint32_t)wrote;
  }
  int closed = ((int (*)(int))AX_STOCK(FILE_CLOSE))(file);
  if (status || closed)
    return status ? status : closed;
  file = open_entry(entry, "r");
  if (file < 0)
    return file;
  at = 0;
  while (at < bytes) {
    uint32_t count = bytes - at;
    if (count > sizeof(frame.data))
      count = sizeof(frame.data);
    if (read_exact(file, frame.data, count) || !same(frame.data, data + at, count)) {
      status = -115;
      break;
    }
    at += count;
  }
  if (!status && ((int (*)(int, void*, unsigned))AX_STOCK(FILE_READ))(file, frame.data, 1) != 0)
    status = -116;
  closed = ((int (*)(int))AX_STOCK(FILE_CLOSE))(file);
  return status ? status : closed;
}
static int migrate_files(int apply) {
  struct entry entry;
  clear(&entry, sizeof(entry));
  int next = 0, status = 0;
  uint32_t platform_seen = 0, settings_seen = 0;
  if (apply)
    platform_ready = 0;
  int d = ax_uninstall_findfirst(&entry, "*.*");
  if (d < 0)
    return d;
  do {
    if (!entry.next) {
      status = -126;
      break;
    }
    clear(frame.name, sizeof(frame.name));
    status = ((int (*)(int, int, uint16_t*))AX_STOCK(FILE_LONG_NAME))(d, (int)entry.next - 1,
                                                                      frame.name);
    if (status < 0)
      break;
    status = 0;
    if (frame.name[0] == '.' && (!frame.name[1] || (frame.name[1] == '.' && !frame.name[2])))
      continue;
    if (entry.attr & 0x18u) {
      status = -110;
      break;
    }
    int kind = 0;
    if (ending(frame.name, ".hpprgm") || ending(frame.name, ".hpappprgm"))
      kind = AX_MIGRATION_PROGRAM;
    else if (ending(frame.name, ".hplist") || ending(frame.name, ".hpmat"))
      kind = AX_MIGRATION_VALUE;
    else if (ending(frame.name, ".hpapp"))
      kind = AX_MIGRATION_APP;
    else if (ending(frame.name, "calc.settings"))
      kind = AX_MIGRATION_SETTINGS;
    if (!kind || (AX_UNINSTALL_LEGACY_ONLY && kind == AX_MIGRATION_APP))
      continue;
    if (kind != AX_MIGRATION_APP && entry.size > INPUT_LIMIT) {
      status = -111;
      break;
    }
    int file = open_entry(&entry, "r");
    if (file < 0) {
      status = file;
      break;
    }
    if (kind == AX_MIGRATION_APP) {
      if (platform_purge && platform_name(frame.name)) {
        status = entry.size == 60 && !last_short_alias ? read_exact(file, input, 60) : -127;
        if (!status &&
            (!ax_migration_platform_app(input, 60) ||
             ((int (*)(int, void*, unsigned))AX_STOCK(FILE_READ))(file, frame.data, 1) != 0))
          status = -127;
        int closed = ((int (*)(int))AX_STOCK(FILE_CLOSE))(file);
        if (!status && closed)
          status = closed;
        if (status)
          break;
        ++platform_seen;
        continue; /* Keep the archived 60 bytes until the later explicit purge. */
      }
      status = ax_uninstall_prepare_app(file, entry.size, input,
                                        !last_short_alias && platform_name(frame.name));
      int closed = ((int (*)(int))AX_STOCK(FILE_CLOSE))(file);
      if (status == 1)
        status = 0;
      else if (!status && !closed && apply)
        status = replace_entry(&entry, input, 472);
      if (!status && closed)
        status = closed;
      if (status)
        break;
      continue;
    }
    uint32_t got = 0;
    while (got < entry.size) {
      int n =
          ((int (*)(int, void*, unsigned))AX_STOCK(FILE_READ))(file, input + got, entry.size - got);
      if (n <= 0 || (uint32_t)n > entry.size - got) {
        status = n ? n : -112;
        break;
      }
      got += (uint32_t)n;
    }
    int closed = ((int (*)(int))AX_STOCK(FILE_CLOSE))(file);
    if (!status && closed)
      status = closed;
    if (status)
      break;
    pool_reset();
    struct ax_migration_memory memory = {0, allocate, release};
    struct ax_migration_result result = {0};
    if (platform_purge && kind == AX_MIGRATION_SETTINGS) {
      ++settings_seen;
      status = ax_migration_settings_remove_platform(&memory, input, entry.size, &result,
                                                     AX_MIGRATION_ALL_COMMANDS);
    } else
      status = ax_migration_file_select(
          &memory, (enum ax_migration_file_kind)kind, input, entry.size,
          (const uint8_t*)AX_STOCK(FUNCTION_DEFAULTS), &result,
          AX_UNINSTALL_LEGACY_ONLY ? AX_MIGRATION_LEGACY_COMMANDS : AX_MIGRATION_ALL_COMMANDS);
    if (status)
      break;
    if (result.bytes == entry.size && same(result.data, input, entry.size))
      continue;
    if (!apply)
      continue;
    status = replace_entry(&entry, result.data, result.bytes);
    if (status)
      break;
  } while ((next = ((int (*)(int, void*))AX_STOCK(FILE_FIND_NEXT))(d, &entry)) == 0);
  if (!status && next != (int)0xf030501fu)
    status = next ? next : -114;
  int closed = ((int (*)(int))AX_STOCK(FILE_CLOSE))(d);
  if (!status && closed)
    status = closed;
  if (!status && platform_purge && (platform_seen != 1 || settings_seen != 1))
    status = -127;
  if (!status && platform_purge && apply)
    platform_ready = 1;
  return status;
}
static int digit(unsigned key) {
  static const uint8_t keys[10] = {47, 42, 43, 44, 37, 38, 39, 32, 33, 34};
  for (int i = 0; i < 10; i++)
    if (key == keys[i])
      return i;
  return -1;
}
#endif
int ax_uninstall_archive_only(const struct ax_api* api) {
  /* Aspex3 has no proved live-state preservation grant yet. Its maintenance
   * entry is read-only even for an older mutable helper build. */
  return AX_UNINSTALL_ARCHIVE_ONLY || (api && api->major == 1 && api->minor >= 7);
}
static int diagnostic_context(const struct ax_api* api, const struct ax_call* call) {
  diagnostic_present = 0;
  archive_transport = 0;
  archive_backing = 0;
  if (api->minor < 7 || !call->context)
    return 0; /* Earlier APIs carry an unrelated borrowed stock invocation object. */
  const struct ax_boot_cold_context* context = call->context;
  const struct ax_diagnostic_context* transport = call->context;
  if (transport->magic == AX_DIAGNOSTIC_CONTEXT_MAGIC) {
    if (transport->bytes != AX_DIAGNOSTIC_CONTEXT_V1_BYTES || transport->format != 1 ||
        transport->reserved || !transport->startup || !transport->context || !transport->begin ||
        !transport->emit || !transport->finish || !transport->transfer)
      return AX_E_ARGUMENT;
    archive_transport = transport;
    context = transport->startup;
  }
  if (context->magic != AX_BOOT_COLD_CONTEXT_MAGIC || context->bytes != sizeof(*context) ||
      context->format != 1 || context->origin != AX_BOOT_ORIGIN_PRIMARY_RESTORE ||
      context->mode != AX_BOOT_MAINTENANCE_ARCHIVE_ONLY ||
      context->intent_phase != AX_BOOT_MAINTENANCE_ENTERED || context->reserved ||
      !context->sequence || context->helper_bank > 1 || context->helper_bytes < 128 ||
      context->helper_bytes > INT32_MAX || context->helper_version < 0x30000u ||
      context->helper_version > INT32_MAX)
    return AX_E_ARGUMENT;
  uint8_t nonce = 0, hash = 0;
  for (uint32_t i = 0; i < sizeof(context->nonce); ++i)
    nonce |= context->nonce[i];
  for (uint32_t i = 0; i < sizeof(context->helper_sha256); ++i)
    hash |= context->helper_sha256[i];
  if (!nonce || !hash)
    return AX_E_ARGUMENT;
  for (uint32_t i = 0; i < sizeof(diagnostic); ++i)
    ((uint8_t*)&diagnostic)[i] = ((const uint8_t*)context)[i];
  diagnostic_present = 1;
  return 0;
}
static ax_status archive_finish(const struct ax_api* api, void* surface, int status) {
  char text[40];
  hex(text, "READ STATUS ", (uint32_t)status);
  aspex_draw_text(api, surface, 4, 72, text, 7);
  aspex_draw_text(
      api, surface, 4, 90,
      archive_transport && !status ? "F1 USB BACKUP TO COMPUTER" : "HOST MUST VERIFY ARCHIVE", 7);
  aspex_draw_text(api, surface, 4, 108, "NO CONVERSION   F6 RETURN", 7);
  for (;;) {
    unsigned key = api->key_wait(100);
    if (key == AX_KEY_F1 && archive_transport && !status) {
      int transferred = archive_transport->transfer(archive_transport->context);
      for (int y = 0; y < 127; ++y)
        api->line(surface, 0, y, 255, y, 0);
      aspex_draw_text(api, surface, 4, 8, "ASPEX ORIGINAL DATA ARCHIVE", 7);
      hex(text, "USB STATUS ", (uint32_t)transferred);
      aspex_draw_text(api, surface, 4, 52, text, 7);
      aspex_draw_text(api, surface, 4, 72, "HOST MUST VERIFY BACKUP", 7);
      aspex_draw_text(api, surface, 4, 90, "F1 USB AGAIN  F6 RETURN", 7);
      continue;
    }
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C) {
      /* The resident transport restores the borrowed display after quiet USB
       * cleanup and helper unload. Standalone callers still need this redraw. */
      if (!archive_transport)
        api->managed_redraw(api->context);
      return status ? status : AX_E_CANCELLED;
    }
  }
}
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* out) {
  if (!api || !call || !out || call->argc || api->magic != AX_API_MAGIC || api->major != 1 ||
      api->firmware_revision != AX_TARGET_REVISION || !api->managed_surface ||
      !api->managed_redraw || !api->line || !api->key_wait)
    return AX_E_ARGUMENT;
  archive_only = ax_uninstall_archive_only(api);
  int status = diagnostic_context(api, call);
  if (status)
    return status;
  for (uint32_t i = 0; i < 256; i++)
    crc_table[i] = crc_byte(0, (uint8_t)i);
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return AX_E_RESOURCE;
  for (int y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  aspex_draw_text(api, surface, 4, 8,
                  archive_only               ? "ASPEX READ ONLY ARCHIVE"
                  : AX_UNINSTALL_LEGACY_ONLY ? "PREPARE ASPEX 3 UPGRADE"
                                             : "ASPEX REMOVAL PREPARATION",
                  7);
  aspex_draw_text(api, surface, 4, 30,
                  archive_transport ? "ARCHIVE TO ASPEX FILESYSTEM" : "CONNECT HOST BACKUP TOOL",
                  7);
  aspex_draw_text(api, surface, 4, 52, "F2 EXPORT  F6 CANCEL", 7);
  unsigned key;
  do {
    key = api->key_wait(100);
  } while (key != AX_KEY_F2 && key != AX_KEY_F6 && key != AX_KEY_ON_C);
  if (key != AX_KEY_F2) {
    if (!archive_transport)
      api->managed_redraw(api->context);
    return AX_E_CANCELLED;
  }
  if (archive_transport) {
    status = archive_transport->begin(archive_transport->context, &archive_backing);
    if (!status && (!archive_backing || archive_backing->bytes != AX_MSC_ARCHIVE_BEGIN_BYTES ||
                    !archive_backing->name_bytes || archive_backing->name_bytes > 64 ||
                    (archive_backing->name_bytes & 1u)))
      status = AX_E_ARGUMENT;
  }
  if (!status)
    status = export_files();
  if (archive_transport)
    status = archive_transport->finish(archive_transport->context, status);
#if AX_UNINSTALL_ARCHIVE_ONLY
  return archive_finish(api, surface, status);
#else
  if (archive_only)
    return archive_finish(api, surface, status);
  uint32_t original_crc = stream_crc;
  char text[40];
  hex(text, "EXPORT ", (uint32_t)status);
  aspex_draw_text(api, surface, 4, 72, text, 7);
  aspex_draw_text(api, surface, 4, 90, "ENTER VERIFIED BACKUP CODE", 7);
  aspex_draw_text(api, surface, 4, 108, "F1 APPLY  F6 CANCEL", 7);
  uint32_t entered = 0, count = 0;
  int selection_error = 0;
  for (;;) {
    key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C) {
      api->managed_redraw(api->context);
      return AX_E_CANCELLED;
    }
    int value = digit(key);
    if (value >= 0 && count < 10 && entered <= (0xffffffffu - (uint32_t)value) / 10u) {
      entered = entered * 10u + (uint32_t)value;
      count++;
    } else if (key == AX_KEY_F3) {
      if (AX_UNINSTALL_LEGACY_ONLY || !count || purge_count == AX_UNINSTALL_MAX_PURGE ||
          (purge_count && entered <= purge[purge_count - 1].index))
        selection_error = 1;
      else
        purge[purge_count++].index = entered;
      entered = 0;
      count = 0;
    } else if (key == AX_KEY_F1) {
      uint32_t selected_crc = original_crc;
      for (uint32_t i = 0; i < purge_count; i++)
        selected_crc = crc_update(selected_crc, &purge[i].index, 4);
      if (!status && !selection_error && count &&
          entered == ((~selected_crc) ^ AX_UNINSTALL_APPROVAL_XOR))
        break;
      entered = 0;
      count = 0;
      aspex_draw_text(api, surface, 4, 90, "BACKUP CODE DOES NOT MATCH", 7);
    }
  }
  /* Re-read every original after approval and before any mutation. The host
   * releases the decimal challenge only after fsync + complete archive and
   * typed-plan revalidation. Ordinary key input is the only approval channel. */
  quiet = 1;
  status = export_files();
  if (!status && stream_crc != original_crc)
    status = -117;
  if (!status)
    status = migrate_files(0); /* All input/allocator failures precede writes. */
  if (!status)
    status = migrate_files(1);
  if (!status && purge_count)
    status = ax_uninstall_purge_files();
  quiet = 0;
  int cache = -1, media = -1;
  if (!status)
    cache = ((int (*)(void))AX_STOCK(STORAGE_CACHE_FLUSH))();
  if (!status && !cache)
    media = ((int (*)(void))AX_STOCK(STORAGE_MEDIA_FLUSH))();
  frame.bytes = 0;
  frame.name_bytes = 0;
  frame.index = (uint32_t)cache;
  frame.size = (uint32_t)media;
  emit(3, status);
  if (!status && !cache && !media)
    status = export_files();
  else {
    frame.index = 0;
    emit(2, status ? status : (cache ? cache : media));
  }
  for (int y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  aspex_draw_text(api, surface, 4, 8,
                  AX_UNINSTALL_LEGACY_ONLY ? "UPGRADE DATA PREPARED" : "REMOVAL DATA PREPARED", 7);
  hex(text, "STATUS ", (uint32_t)status);
  aspex_draw_text(api, surface, 4, 32, text, 7);
  aspex_draw_text(api, surface, 4, 56, "HOST MUST STOP WITHOUT SAVE", 7);
  aspex_draw_text(
      api, surface, 4, 78,
      AX_UNINSTALL_LEGACY_ONLY ? "THEN INSTALL ASPEX 3 SYSTEM" : "THEN RESTORE ORIGINAL SYSTEM", 7);
  /* Returning, OFF, or a normal SAVE can reserialize stale native objects.
   * The verified host workflow stops this session before system restoration. */
  for (;;)
    api->key_wait(100);
#endif
}

/* Freestanding ARM EABI unsigned division used by the bounded parser. */
uint32_t __aeabi_uidiv(uint32_t a, uint32_t b) {
  if (!b)
    return 0;
  uint32_t q = 0, r = 0;
  for (unsigned i = 32; i--;) {
    uint32_t high = r >> 31;
    r = (r << 1) | ((a >> i) & 1u);
    if (high || r >= b) {
      r -= b;
      q |= 1u << i;
    }
  }
  return q;
}
