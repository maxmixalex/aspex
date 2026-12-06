/* Promoted from the verified Rev19148 original-filesystem migration helper.
 * This standalone AXF uses original storage, not a replacement NAND mapper. */
#include "aspex.h"
#include "aspex_text.h"
#include <stdint.h>
#include "ax_migration.h"
#include "ax_uninstall.h"
#ifndef AX_UNINSTALL_LEGACY_ONLY
#define AX_UNINSTALL_LEGACY_ONLY 0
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
static int quiet;
static volatile uint32_t delivered;
__attribute__((noinline)) void ax_uninstall_chunk(const struct ax_uninstall_chunk* p) {
  __asm__ volatile("" : : "r"(p) : "memory");
  ++delivered;
}
__attribute__((naked, noinline)) int ax_uninstall_findfirst(void* entry __attribute__((unused)),
                                                            const char* pattern
                                                            __attribute__((unused))) {
  __asm__ volatile("push {r4,lr}\nldr r3,=0x3b0d59\nblx r3\n.global "
                   "ax_uninstall_directory_return\nax_uninstall_directory_return:\npop {r4,pc}\n");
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
static void crc_bytes(const void* data, uint32_t bytes) {
  const uint8_t* input = data;
  for (uint32_t i = 0; i < bytes; i++)
    stream_crc = (stream_crc >> 8) ^ crc_table[(stream_crc ^ input[i]) & 255u];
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
  if (!quiet)
    ax_uninstall_chunk(&frame);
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
  if (mode[0] == 'w')
    return ((int (*)(const uint16_t*, const char*))0x3b0945u)(last_short_alias ? alias : frame.name,
                                                              mode);
  last_short_alias = 0;
  int result = ((int (*)(const uint16_t*, const char*))0x3b0945u)(frame.name, mode);
  if (result >= 0 || (uint32_t)result != 0xf030500cu)
    return result;
  result = ((int (*)(const uint16_t*, const char*))0x3b0945u)(alias, mode);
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
    emit(4, 0);
  }
  return result;
}
static int export_files(void) {
  stream_crc = 0xffffffffu;
  struct entry entry;
  int d = ax_uninstall_findfirst(&entry, "*.*");
  if (d < 0)
    return emit(2, d);
  int status = 0, next = 0;
  frame.index = 0;
  frame.size = 400;
  frame.offset = 0;
  frame.bytes = 400;
  frame.attributes = AX_UNINSTALL_LEGACY_ONLY;
  frame.name_bytes = 0;
  for (uint32_t i = 0; i < 400; i++)
    frame.data[i] = ((const uint8_t*)0x45a348u)[i];
  emit(6, 0);
  frame.index = 0;
  do {
    clear(frame.name, sizeof(frame.name));
    status = ((int (*)(int, int, uint16_t*))0x3b0729u)(d, (int)entry.next - 1, frame.name);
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
    int file = open_entry(&entry, "r");
    if (file < 0) {
      status = file;
      break;
    }
    do {
      uint32_t count = entry.size - frame.offset;
      if (count > sizeof(frame.data))
        count = sizeof(frame.data);
      uint32_t read = 0;
      while (read < count) {
        int got = ((int (*)(int, void*, unsigned))0x29001u)(file, frame.data + read, count - read);
        if (got <= 0 || (unsigned)got > count - read) {
          status = got ? got : -101;
          break;
        }
        read += (unsigned)got;
      }
      if (status)
        break;
      frame.bytes = count;
      emit(1, 0);
      frame.offset += count;
    } while (frame.offset < entry.size);
    if (!status) {
      uint8_t tail;
      if (((int (*)(int, void*, unsigned))0x29001u)(file, &tail, 1) != 0)
        status = -102;
    }
    int closed = ((int (*)(int))0x28f59u)(file);
    if (!status && closed)
      status = closed;
    if (status)
      break;
    ++frame.index;
  } while ((next = ((int (*)(int, void*))0x3b0ba9u)(d, &entry)) == 0);
  if (!status && next != (int)0xf030501fu)
    status = next ? next : -103;
  int closed = ((int (*)(int))0x28f59u)(d);
  if (!status && closed)
    status = closed;
  frame.bytes = 0;
  frame.name_bytes = 0;
  return emit(2, status);
}
static void hex(char* out, const char* label, uint32_t v) {
  while (*label)
    *out++ = *label++;
  for (int i = 7; i >= 0; --i)
    *out++ = "0123456789ABCDEF"[(v >> (i * 4)) & 15];
  *out = 0;
}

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
static int same(const uint8_t* a, const uint8_t* b, uint32_t bytes) {
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int migrate_files(int apply) {
  struct entry entry;
  int next = 0, status = 0;
  int d = ax_uninstall_findfirst(&entry, "*.*");
  if (d < 0)
    return d;
  do {
    clear(frame.name, sizeof(frame.name));
    status = ((int (*)(int, int, uint16_t*))0x3b0729u)(d, (int)entry.next - 1, frame.name);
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
    if (entry.size > INPUT_LIMIT) {
      status = -111;
      break;
    }
    int file = open_entry(&entry, "r");
    if (file < 0) {
      status = file;
      break;
    }
    uint32_t got = 0;
    while (got < entry.size) {
      int n = ((int (*)(int, void*, unsigned))0x29001u)(file, input + got, entry.size - got);
      if (n <= 0 || (uint32_t)n > entry.size - got) {
        status = n ? n : -112;
        break;
      }
      got += (uint32_t)n;
    }
    int closed = ((int (*)(int))0x28f59u)(file);
    if (!status && closed)
      status = closed;
    if (status)
      break;
    if (kind == AX_MIGRATION_APP &&
        (AX_UNINSTALL_LEGACY_ONLY || entry.size < 4 || u32(input) != 15))
      continue;
    pool_reset();
    struct ax_migration_memory memory = {0, allocate, release};
    struct ax_migration_result result = {0};
    status = ax_migration_file_select(&memory, (enum ax_migration_file_kind)kind, input, entry.size,
                                      (const uint8_t*)0x45a348u, &result,
                                      AX_UNINSTALL_LEGACY_ONLY ? AX_MIGRATION_LEGACY_COMMANDS
                                                               : AX_MIGRATION_ALL_COMMANDS);
    if (status)
      break;
    if (result.bytes == entry.size && same(result.data, input, entry.size))
      continue;
    if (!apply)
      continue;
    file = open_entry(&entry, "w");
    if (file < 0) {
      status = file;
      break;
    }
    uint32_t written = 0;
    while (written < result.bytes) {
      int n = ((int (*)(int, const void*, unsigned))0x28f77u)(file, result.data + written,
                                                              result.bytes - written);
      if (n <= 0 || (uint32_t)n > result.bytes - written) {
        status = n ? n : -113;
        break;
      }
      written += (uint32_t)n;
    }
    closed = ((int (*)(int))0x28f59u)(file);
    if (!status && closed)
      status = closed;
    if (status)
      break;
    file = open_entry(&entry, "r");
    if (file < 0) {
      status = file;
      break;
    }
    uint32_t verified = 0;
    while (verified < result.bytes) {
      uint32_t count = result.bytes - verified;
      if (count > sizeof(frame.data))
        count = sizeof(frame.data);
      int n = ((int (*)(int, void*, unsigned))0x29001u)(file, frame.data, count);
      if (n != (int)count || !same(frame.data, result.data + verified, count)) {
        status = -115;
        break;
      }
      verified += count;
    }
    if (!status && ((int (*)(int, void*, unsigned))0x29001u)(file, frame.data, 1) != 0)
      status = -116;
    closed = ((int (*)(int))0x28f59u)(file);
    if (!status && closed)
      status = closed;
    if (status)
      break;
  } while ((next = ((int (*)(int, void*))0x3b0ba9u)(d, &entry)) == 0);
  if (!status && next != (int)0xf030501fu)
    status = next ? next : -114;
  int closed = ((int (*)(int))0x28f59u)(d);
  if (!status && closed)
    status = closed;
  return status;
}
static int digit(unsigned key) {
  static const uint8_t keys[10] = {47, 42, 43, 44, 37, 38, 39, 32, 33, 34};
  for (int i = 0; i < 10; i++)
    if (key == keys[i])
      return i;
  return -1;
}
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* out) {
  if (!api || !call || !out || call->argc || api->firmware_revision != 19148)
    return AX_E_ARGUMENT;
  for (uint32_t i = 0; i < 256; i++)
    crc_table[i] = crc_byte(0, (uint8_t)i);
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return AX_E_RESOURCE;
  for (int y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  aspex_draw_text(api, surface, 4, 8,
                  AX_UNINSTALL_LEGACY_ONLY ? "PREPARE ASPEX 3 UPGRADE" : "ASPEX COMPLETE REMOVAL",
                  7);
  aspex_draw_text(api, surface, 4, 30, "CONNECT HOST BACKUP TOOL", 7);
  aspex_draw_text(api, surface, 4, 52, "F2 EXPORT  F6 CANCEL", 7);
  unsigned key;
  do {
    key = api->key_wait(100);
  } while (key != AX_KEY_F2 && key != AX_KEY_F6 && key != AX_KEY_ON_C);
  if (key != AX_KEY_F2) {
    api->managed_redraw(api->context);
    return AX_E_CANCELLED;
  }
  int status = export_files();
  uint32_t expected = (~stream_crc) ^ AX_UNINSTALL_APPROVAL_XOR;
  char text[40];
  hex(text, "EXPORT ", (uint32_t)status);
  aspex_draw_text(api, surface, 4, 72, text, 7);
  aspex_draw_text(api, surface, 4, 90, "ENTER VERIFIED BACKUP CODE", 7);
  aspex_draw_text(api, surface, 4, 108, "F1 APPLY  F6 CANCEL", 7);
  uint32_t entered = 0, count = 0;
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
    } else if (key == AX_KEY_F1) {
      if (!status && count && entered == expected)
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
  if (!status && (((~stream_crc) ^ AX_UNINSTALL_APPROVAL_XOR) != expected))
    status = -117;
  if (!status)
    status = migrate_files(0); /* All input/allocator failures precede writes. */
  if (!status)
    status = migrate_files(1);
  quiet = 0;
  int cache = -1, media = -1;
  if (!status)
    cache = ((int (*)(void))0x108409u)();
  if (!status && !cache)
    media = ((int (*)(void))0x3b5a81u)();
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
  aspex_draw_text(api, surface, 4, 8, "REMOVAL DATA PREPARED", 7);
  hex(text, "STATUS ", (uint32_t)status);
  aspex_draw_text(api, surface, 4, 32, text, 7);
  aspex_draw_text(api, surface, 4, 56, "HOST MUST STOP WITHOUT SAVE", 7);
  aspex_draw_text(api, surface, 4, 78, "THEN RESTORE ORIGINAL SYSTEM", 7);
  /* Returning, OFF, or a normal SAVE can reserialize stale native objects.
   * The verified host workflow stops this session before system restoration. */
  for (;;)
    api->key_wait(100);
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
