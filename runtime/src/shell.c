#include "ax_shell.h"
#include "aspex_text.h"
#include "ax_shell_locale.h"
#include "aspex_text_service.h"
#include "aspex_display.h"
#include "aspex_lcd.h"
#include "aspex_hardware_service.h"

/* Original Rev19148 keyboard numbering, also used by the stock USB key
 * reports. The physical ALPHA legends run A..Z over keys 16..35,37..44.
 * The on-screen character picker uses only the public arrow/softkey codes. */
#define KEY_DELETE 20u
#define KEY_ALPHA 36u
#define KEY_SHIFT 41u
#define KEY_ENTER 50u
#define ROWS 7u
#define PAGE_FIRST 0u
#define PAGE_AFTER 1u
#define PAGE_BEFORE 2u
#define PAGE_AT 3u
#define DEFAULT_SECTORS 65536u

struct shell_name {
  struct shell_name* next;
  char text[];
};
struct shell_page_cache {
  ax_u32 first, rows, kind;
  struct ax_directory_entry entries[ROWS];
};
struct shell {
  int maintenance, exiting, header_live;
  const struct ax_api* api;
  const struct ax_shell_ops* ops;
  void* screen;
  char* path;
  struct shell_name *marks, *clipboard;
  struct ax_directory_entry entries[ROWS], work, anchor;
  struct shell_page_cache* page_cache;
  struct ax_package_info icon_info;
  char* icon_path;
  struct ax_storage_status disk;
  struct ax_storage_space original_space;
  struct ax_shell_storage_usage usage;
  struct ax_shell_settings settings;
  struct ax_shell_preferences preferences;
  const struct ax_text_service* text_service;
  void* text_context;
  ax_u32 language, stock_language, font_height, capacity_cached;
  ax_status stock_language_status, settings_status, original_space_status, text_status;
  ax_u32 rows, first, count, selected, menu, sort, moving, marked;
  ax_status directory_status, disk_status, migration_status;
  char notice[128];
  ax_u8 transfer_buffer[512];
};
struct walk_frame {
  struct walk_frame* parent;
  char *source, *destination, *after;
};

static const char* tr(const struct shell* s, enum ax_shell_string_id id) {
  return ax_shell_string(s->language, id);
}

static ax_u32 length(const char* s) {
  return (ax_u32)__builtin_strlen(s);
}
static ax_u32 utf8_character(const char* s, ax_u32 available) {
  if (!available)
    return 0;
  const unsigned char* p = (const unsigned char*)s;
  if (available >= 2u && p[0] >= 0xC2u && p[0] <= 0xDFu && p[1] >= 0x80u && p[1] <= 0xBFu)
    return 2;
  if (available >= 3u && p[0] >= 0xE0u && p[0] <= 0xEFu &&
      p[1] >= (p[0] == 0xE0u ? 0xA0u : 0x80u) && p[1] <= (p[0] == 0xEDu ? 0x9Fu : 0xBFu) &&
      p[2] >= 0x80u && p[2] <= 0xBFu)
    return 3;
  if (available >= 4u && p[0] >= 0xF0u && p[0] <= 0xF4u &&
      p[1] >= (p[0] == 0xF0u ? 0x90u : 0x80u) && p[1] <= (p[0] == 0xF4u ? 0x8Fu : 0xBFu) &&
      p[2] >= 0x80u && p[2] <= 0xBFu && p[3] >= 0x80u && p[3] <= 0xBFu)
    return 4;
  return 1;
}
static ax_u32 display_bytes(const char* value, ax_u32* characters) {
  ax_u32 bytes = 0, count = 0, available = length(value);
  /* This is the Shell's explicit single-line prefix policy for long paths;
   * the original path is retained for all file operations. */
  while (bytes < available && count < AX_TEXT_MAX_SCALARS) {
    bytes += utf8_character(value + bytes, available - bytes);
    ++count;
  }
  if (characters)
    *characters = count;
  return bytes;
}
static ax_u32 text_width(struct shell* s, const char* value) {
  ax_u32 characters;
  ax_u32 bytes = display_bytes(value, &characters);
  if (s->text_service) {
    struct ax_text_style style = {sizeof(style), 1, 7, AX_TEXT_MISSING_QUESTION, 0};
    struct ax_text_metrics metrics = {.size = sizeof(metrics)};
    if (!s->text_service->measure(s->text_context, value, bytes, &style, 0x7FFFFFFFu, &metrics))
      return metrics.ink_right > (ax_i32)metrics.advance ? (ax_u32)metrics.ink_right
                                                         : metrics.advance;
  }
  return characters * 6u;
}
static ax_u32 row_step(const struct shell* s) {
  return s->text_service ? s->font_height : 9u;
}
static ax_u32 row_limit(const struct shell* s) {
  if (!s->text_service)
    return ROWS;
  ax_u32 rows = 61u / row_step(s);
  return rows < ROWS ? rows : ROWS;
}
static void resolve_language(struct shell* s) {
  s->language = ax_shell_resolve_language(s->preferences.language, s->stock_language_status,
                                          s->stock_language);
  /* Keep the preference, but do not present Chinese as a row of '?' glyphs. */
  if (!s->text_service)
    s->language = AX_SHELL_LANGUAGE_ENGLISH;
  if (s->ops &&
      s->ops->size >= __builtin_offsetof(struct ax_shell_ops, set_ui_language) +
                          sizeof(s->ops->set_ui_language) &&
      s->ops->set_ui_language)
    (void)s->ops->set_ui_language(s->ops->context, s->language);
}
static void original_language(struct shell* s) {
  s->stock_language_status = AX_E_UNAVAILABLE;
  s->stock_language = 0;
  if (s->ops &&
      s->ops->size >= __builtin_offsetof(struct ax_shell_ops, stock_language) +
                          sizeof(s->ops->stock_language) &&
      s->ops->stock_language) {
    s->stock_language_status = s->ops->stock_language(s->ops->context, &s->stock_language);
    if (!s->stock_language_status && (s->stock_language < 1u || s->stock_language > 7u))
      s->stock_language_status = AX_E_UNAVAILABLE;
  }
  resolve_language(s);
}
static void presentation(struct shell* s) {
  s->text_service = 0;
  s->text_context = 0;
  s->font_height = 7;
  if (s->ops &&
      s->ops->size >=
          __builtin_offsetof(struct ax_shell_ops, text_context) + sizeof(s->ops->text_context) &&
      s->ops->text &&
      s->ops->text->size >=
          __builtin_offsetof(struct ax_text_service, draw) + sizeof(s->ops->text->draw) &&
      s->ops->text->version == AX_TEXT_VERSION && s->ops->text->font_info &&
      s->ops->text->measure && s->ops->text->draw) {
    struct ax_text_font_info font = {.size = sizeof(font)};
    if (!s->ops->text->font_info(s->ops->text_context, 1, &font) && font.font == 1 &&
        font.line_height >= 8u && font.line_height <= 12u) {
      s->text_service = s->ops->text;
      s->text_context = s->ops->text_context;
      s->font_height = font.line_height;
    }
  }
  original_language(s);
}
static void copy_bytes(void* destination, const void* source, ax_u32 n) {
  ax_u8* d = destination;
  const ax_u8* s = source;
  while (n--)
    *d++ = *s++;
}
static void zero(void* p, ax_u32 n) {
  ax_u8* d = p;
  while (n--)
    *d++ = 0;
}
static char upper(char c) {
  return c >= 'a' && c <= 'z' ? (char)(c - 'a' + 'A') : c;
}
static int compare_text(const char* a, const char* b) {
  while (*a && upper(*a) == upper(*b)) {
    ++a;
    ++b;
  }
  return (unsigned char)upper(*a) - (unsigned char)upper(*b);
}
static void* allocate(struct shell* s, ax_u32 bytes) {
  return s->api->mem_alloc(s->api->context, bytes);
}
static void release(struct shell* s, void* p) {
  if (p)
    (void)s->api->mem_free(s->api->context, p);
}
static char* duplicate(struct shell* s, const char* text) {
  ax_u32 n = length(text) + 1;
  char* result = allocate(s, n);
  if (result)
    copy_bytes(result, text, n);
  return result;
}
static char* join(struct shell* s, const char* parent, const char* leaf) {
  ax_u32 a = length(parent), b = length(leaf);
  ax_u32 separator = a && parent[a - 1] != '/' && b;
  if (a > 0x7FFFFFFDu || b > 0x7FFFFFFDu - a)
    return 0;
  char* result = allocate(s, a + separator + b + 1);
  if (result) {
    copy_bytes(result, parent, a);
    if (separator)
      result[a++] = '/';
    copy_bytes(result + a, leaf, b + 1);
  }
  return result;
}
static const char* leaf_name(const char* path) {
  const char* name = path;
  while (*path)
    if (*path++ == '/')
      name = path;
  return name;
}
static const char* extension(const char* name) {
  const char* ext = "";
  while (*name)
    if (*name++ == '.')
      ext = name;
  return ext;
}
static int type_is(const char* name, const char* ext) {
  return !compare_text(extension(name), ext);
}
static const char* kind(struct shell* s, const struct ax_directory_entry* entry) {
  if (entry->info.attributes & AX_PATH_DIRECTORY)
    return tr(s, AXS_DIR);
  const char* ext = extension(entry->name);
  return *ext ? ext : tr(s, AXS_FILE);
}
static char* number(char* out, ax_u32 value) {
  char reverse[10];
  ax_u32 n = 0;
  do {
    reverse[n++] = (char)('0' + value % 10u);
    value /= 10u;
  } while (value);
  while (n)
    *out++ = reverse[--n];
  *out = 0;
  return out;
}
static char* two_digits(char* out, ax_u32 value) {
  *out++ = (char)('0' + value / 10u);
  *out++ = (char)('0' + value % 10u);
  *out = 0;
  return out;
}
static char* append(char* out, const char* text) {
  while (*text)
    *out++ = *text++;
  *out = 0;
  return out;
}
static void size_text(char* out, ax_u32 bytes) {
  if (bytes < 1024u)
    append(number(out, bytes), "B");
  else if (bytes < 1024u * 1024u)
    append(number(out, bytes / 1024u), "K");
  else {
    char* p = number(out, bytes / (1024u * 1024u));
    *p++ = '.';
    *p++ = (char)('0' + (bytes % (1024u * 1024u)) / 104858u);
    *p++ = 'M';
    *p = 0;
  }
}
static void shorten(char* out, const char* in, ax_u32 capacity, int tail) {
  ax_u32 n = length(in), skip = 0;
  if (capacity < 2u) {
    if (capacity && n && utf8_character(in, n) == 1u)
      *out++ = *in;
    *out = 0;
    return;
  }
  if (n > capacity && tail) {
    skip = n - capacity + 2u;
    while (skip < n && ((unsigned char)in[skip] & 0xC0u) == 0x80u)
      ++skip;
    *out++ = '.';
    *out++ = '.';
    capacity -= 2;
  }
  in += skip;
  ax_u32 used = 0, remaining = n - skip;
  while (remaining && used < capacity) {
    ax_u32 bytes = utf8_character(in, remaining);
    if (bytes > capacity - used)
      break;
    for (ax_u32 i = 0; i < bytes; ++i)
      out[used++] = *in++;
    remaining -= bytes;
  }
  if (remaining && !tail && used >= 2) {
    while (used && used + 2u > capacity) {
      --used;
      while (used && ((unsigned char)out[used] & 0xC0u) == 0x80u)
        --used;
    }
    out[used++] = '.';
    out[used++] = '.';
  }
  out[used] = 0;
}
static void present(struct shell* s) {
  if (!s->text_status && s->screen) {
    ax_status status = aspex_display_present(s->api);
    if (status && status != AX_E_UNAVAILABLE)
      s->text_status = status;
  }
}
static void header_tick(struct shell* s);
static ax_u32 key(struct shell* s) {
  /* Finish the frame before blocking for input. Drawing only changes G0's
   * backing. Legacy managed_redraw restores the original UI and must not be
   * used here. Older providers retain their original periodic refresh path. */
  present(s);
  if (s->text_status)
    return AX_KEY_ON_C;
  ax_u32 value, idle = 0;
  do {
    value = s->api->key_wait(100);
    if (value == AX_KEY_NONE && ++idle == 10u) {
      idle = 0;
      header_tick(s);
      if (s->text_status)
        return AX_KEY_ON_C;
    }
  } while (value == AX_KEY_NONE || value == AX_KEY_INTERNAL);
  return value;
}
static void fill(struct shell* s, ax_i32 x, ax_i32 y, ax_i32 w, ax_i32 h, ax_u32 shade) {
  for (ax_i32 row = y; row < y + h; ++row)
    s->api->line(s->screen, x, row, x + w - 1, row, shade);
}
static void text_box(struct shell* s, ax_i32 x, ax_i32 y, ax_u32 width, ax_u32 height,
                     const char* value, ax_u32 shade) {
  if (!width || !height || x < 0 || y < 0 || x >= 256 || y >= 127)
    return;
  if (s->text_service) {
    struct ax_text_style style = {sizeof(style), 1, shade, AX_TEXT_MISSING_QUESTION,
                                  AX_TEXT_ELLIPSIS};
    struct ax_text_rect rectangle = {sizeof(rectangle), x, y, width, height};
    struct ax_text_metrics metrics = {.size = sizeof(metrics)};
    ax_status status = s->text_service->draw(s->text_context, value, display_bytes(value, 0),
                                             &style, &rectangle, &metrics);
    if (status && !s->text_status)
      s->text_status = status;
  } else {
    char ascii[44];
    ax_u32 limit = (width + 1u) / 6u;
    if (limit > 42u)
      limit = 42u;
    ax_u32 used = 0, remaining = length(value);
    while (remaining && used < limit) {
      unsigned char c = (unsigned char)*value;
      ascii[used++] = c >= 32u && c < 127u ? (char)c : '?';
      ax_u32 bytes = utf8_character(value, remaining);
      value += bytes; /* One replacement per valid UTF-8 scalar. */
      remaining -= bytes;
    }
    if (remaining && used >= 3u)
      ascii[used - 1] = ascii[used - 2] = ascii[used - 3] = '.';
    ascii[used] = 0;
    aspex_draw_text(s->api, s->screen, x, y, ascii, shade);
  }
}
static void text(struct shell* s, ax_i32 x, ax_i32 y, const char* value, ax_u32 shade) {
  if (x < 0)
    x = 0;
  text_box(s, x, y, x < 256 ? 256u - (ax_u32)x : 0, s->text_service ? s->font_height : 7u, value,
           shade);
}
static void text_tail(struct shell* s, ax_i32 x, ax_i32 y, ax_u32 width, const char* value,
                      ax_u32 shade) {
  char bounded[256], result[260];
  shorten(bounded, value, sizeof(bounded) - 1u, 1);
  const char* start = bounded;
  int shortened = length(value) > sizeof(bounded) - 1u;
  if (shortened)
    start += 2; /* shorten already reserved a marker; emit it only once below. */
  ax_u32 dots = text_width(s, "..");
  if (text_width(s, start) > width) {
    shortened = 1;
    ax_u32 remaining = length(start);
    while (remaining && (width < dots || text_width(s, start) > width - dots)) {
      ax_u32 bytes = utf8_character(start, remaining);
      start += bytes;
      remaining -= bytes;
    }
  }
  char* out = result;
  if (shortened)
    out = append(out, "..");
  append(out, start);
  text_box(s, x, y, width, s->text_service ? s->font_height : 7u, result, shade);
}
static void rule(struct shell* s, ax_i32 y) {
  s->api->line(s->screen, 0, y, 255, y, 7);
}
static int clear(struct shell* s) {
  s->header_live = 0;
  s->screen = s->api->managed_surface(s->api->context);
  if (!s->screen)
    return 0;
  fill(s, 0, 0, 256, 127, 0);
  return 1;
}
static void title(struct shell* s, const char* value) {
  fill(s, 0, 0, 256, 12, 7);
  text(s, 3, s->text_service ? 0 : 2, value, 0);
}
static void softkeys(struct shell* s, const char* const labels[6]) {
  rule(s, s->text_service ? 114 : 115);
  for (ax_u32 i = 0; i < 6; ++i) {
    ax_i32 x = (ax_i32)(i * 256u / 6u);
    ax_i32 right = (ax_i32)((i + 1u) * 256u / 6u);
    ax_i32 top = s->text_service ? 115 : 117;
    if (!*labels[i])
      continue;
    fill(s, x + 1, top, right - x - 2, 127 - top, 7);
    ax_i32 width = (ax_i32)text_width(s, labels[i]);
    if (width > right - x - 2)
      width = right - x - 2;
    text_box(s, x + (right - x - width) / 2, s->text_service ? 115 : 118, (ax_u32)width,
             (ax_u32)(127 - top), labels[i], 0);
  }
}
static void notice(struct shell* s, const char* message) {
  shorten(s->notice, message, sizeof(s->notice) - 1, 0);
}
static const char* error_text(struct shell* s, ax_status status) {
  switch (status) {
  case AX_E_RESOURCE:
    return tr(s, AXS_NOT_ENOUGH_FREE_MEMORY);
  case AX_E_NO_SPACE:
    return tr(s, AXS_DISK_FULL);
  case AX_E_NOT_FOUND:
    return tr(s, AXS_FILE_OR_DISK_NOT_FOUND);
  case AX_E_BUSY:
    return tr(s, AXS_CLOSE_FILES_AND_EJECT_USB_FIRST);
  case AX_E_DIRTY:
    return tr(s, AXS_REPAIR_DISK_ON_COMPUTER);
  case AX_E_READ_ONLY:
    return tr(s, AXS_FILE_OR_DISK_IS_READ_ONLY);
  case AX_E_EXISTS:
    return tr(s, AXS_DESTINATION_EXISTS_KEEP_BOTH_NAMES);
  case AX_E_TYPE:
    return tr(s, AXS_INVALID_OR_INCOMPATIBLE_FILE);
  case AX_E_RANGE:
    return tr(s, AXS_NAME_OR_FILE_EXCEEDS_FORMAT_LIMIT);
  case AX_E_ABI:
    return tr(s, AXS_NEWER_RUNTIME_REQUIRED);
  case AX_E_NOT_DIR:
    return tr(s, AXS_NOT_A_DIRECTORY);
  default:
    return tr(s, AXS_OPERATION_COULD_NOT_BE_COMPLETED);
  }
}
static void message(struct shell* s, const char* heading, const char* detail, ax_status status) {
  const char* const labels[6] = {"", "", "", "", "", tr(s, AXS_BACK)};
  if (!clear(s))
    return;
  title(s, heading);
  char line[256];
  shorten(line, detail, sizeof(line) - 1u, 0);
  text(s, 4, 31, line, 7);
  if (status) {
    text(s, 4, 51, error_text(s, status), 7);
    append(number(append(line, tr(s, AXS_ERROR)), (ax_u32)-status), "");
    text(s, 4, 70, line, 7);
  }
  softkeys(s, labels);
  for (;;) {
    ax_u32 k = key(s);
    if (k == AX_KEY_F6 || k == AX_KEY_ON_C || k == KEY_ENTER)
      return;
  }
}
static int confirm(struct shell* s, const char* heading, const char* detail, const char* second) {
  const char* const labels[6] = {tr(s, AXS_YES), "", "", "", "", tr(s, AXS_CANCEL)};
  if (!clear(s))
    return 0;
  title(s, heading);
  char line[256];
  shorten(line, detail, sizeof(line) - 1u, 0);
  text(s, 4, 35, line, 7);
  text(s, 4, 56, second, 7);
  softkeys(s, labels);
  for (;;) {
    ax_u32 k = key(s);
    if (k == AX_KEY_F1)
      return 1;
    if (k == AX_KEY_F6 || k == AX_KEY_ON_C)
      return 0;
  }
}
static int compare_entry(struct shell* s, const struct ax_directory_entry* a,
                         const struct ax_directory_entry* b) {
  ax_u32 ad = a->info.attributes & AX_PATH_DIRECTORY;
  ax_u32 bd = b->info.attributes & AX_PATH_DIRECTORY;
  if (ad != bd)
    return ad ? -1 : 1;
  int c = 0;
  if (s->sort == 1)
    c = compare_text(kind(s, a), kind(s, b));
  if (s->sort == 2 && a->info.bytes != b->info.bytes)
    c = a->info.bytes < b->info.bytes ? -1 : 1;
  if (s->sort == 3 && (a->info.modified_date != b->info.modified_date ||
                       a->info.modified_time != b->info.modified_time)) {
    ax_u32 av = ((ax_u32)a->info.modified_date << 16) | a->info.modified_time;
    ax_u32 bv = ((ax_u32)b->info.modified_date << 16) | b->info.modified_time;
    c = av > bv ? -1 : 1;
  }
  return c ? c : compare_text(a->name, b->name);
}
static int dot_entry(const char* name) {
  return !name[0] || (name[0] == '.' && (!name[1] || (name[1] == '.' && !name[2])));
}
static void invalidate_pages(struct shell* s) {
  release(s, s->page_cache);
  s->page_cache = 0;
}
static ax_u32 page_kind(struct shell* s, int tree) {
  return row_limit(s) | (s->sort << 8) | ((ax_u32)tree << 16);
}
static struct ax_directory_entry* page_slot(struct shell* s, ax_u32 index, ax_u32 limit) {
  return index < limit ? &s->entries[index] : &s->page_cache->entries[index - limit];
}
static void reverse_slots(struct shell* s, ax_u32 first, ax_u32 end, ax_u32 limit) {
  while (first < end && first < --end) {
    struct ax_directory_entry* a = page_slot(s, first++, limit);
    struct ax_directory_entry* b = page_slot(s, end, limit);
    s->work = *a;
    *a = *b;
    *b = s->work;
  }
}
/* Keep one visible page and, after the first page crossing, at most one
 * adjacent page. A failed optional allocation retains the original one-page
 * scan. Every directory handle closes before drawing or changing ownership. */
static ax_status scan_page(struct shell* s, ax_u32 mode, int directories_only) {
  ax_u32 limit = row_limit(s), slots = limit * (s->page_cache ? 2u : 1u);
  if (s->page_cache)
    s->page_cache->rows = 0;
  s->rows = s->first = s->count = 0;
  ax_i32 fd = s->api->paths->dir_open(s->api->context, s->path);
  if (fd < 0) {
    s->selected = 0;
    invalidate_pages(s);
    return fd;
  }
  ax_i32 result;
  ax_u32 eligible = 0;
  while ((result = s->api->paths->dir_read(s->api->context, fd, &s->work)) > 0) {
    s->work.name[AX_PATH_NAME_BYTES - 1] = 0;
    if (dot_entry(s->work.name) ||
        (directories_only && !(s->work.info.attributes & AX_PATH_DIRECTORY)))
      continue;
    ++s->count;
    int c = mode == PAGE_FIRST ? 1 : compare_entry(s, &s->work, &s->anchor);
    int include = mode == PAGE_FIRST || (mode == PAGE_AFTER && c > 0) ||
                  (mode == PAGE_AT && c >= 0) || (mode == PAGE_BEFORE && c < 0);
    if (!include) {
      if (mode != PAGE_BEFORE)
        ++s->first;
      continue;
    }
    ++eligible;
    ax_u32 at = 0;
    while (at < s->rows && compare_entry(s, page_slot(s, at, limit), &s->work) < 0)
      ++at;
    if (s->rows < slots) {
      for (ax_u32 i = s->rows; i > at; --i)
        *page_slot(s, i, limit) = *page_slot(s, i - 1u, limit);
      ++s->rows;
      *page_slot(s, at, limit) = s->work;
    } else if (mode == PAGE_BEFORE && at) {
      for (ax_u32 i = 1; i < at; ++i)
        *page_slot(s, i - 1u, limit) = *page_slot(s, i, limit);
      *page_slot(s, at - 1u, limit) = s->work;
    } else if (mode != PAGE_BEFORE && at < slots) {
      for (ax_u32 i = slots - 1u; i > at; --i)
        *page_slot(s, i, limit) = *page_slot(s, i - 1u, limit);
      *page_slot(s, at, limit) = s->work;
    }
  }
  ax_status closed = s->api->paths->dir_close(s->api->context, fd);
  ax_status status = result < 0 ? result : closed;
  if (status) {
    s->rows = s->first = s->count = s->selected = 0;
    invalidate_pages(s);
    return status;
  }
  ax_u32 extra = s->rows > limit ? s->rows - limit : 0;
  if (mode == PAGE_BEFORE) {
    /* Rotate [preceding page, requested page] into [requested, preceding].
     * work is no longer an unread entry, so this needs no extra stack array. */
    reverse_slots(s, 0, extra, limit);
    reverse_slots(s, extra, s->rows, limit);
    reverse_slots(s, 0, s->rows, limit);
  }
  s->rows -= extra;
  if (mode == PAGE_BEFORE)
    s->first = eligible - s->rows;
  if (s->page_cache) {
    s->page_cache->first = mode == PAGE_BEFORE ? s->first - extra : s->first + s->rows;
    s->page_cache->kind = page_kind(s, directories_only);
    s->page_cache->rows = extra;
  }
  if (s->selected >= s->rows)
    s->selected = s->rows ? s->rows - 1 : 0;
  return AX_OK;
}
static void invalidate_capacity(struct shell* s) {
  /* Storage mutations, application/USB handoff and explicit refresh already
   * invalidate capacity here. Cached directory pages share that boundary. */
  invalidate_pages(s);
  s->capacity_cached = 0;
}
static void capacity(struct shell* s, int original) {
  if (!(s->capacity_cached & 1u)) {
    zero(&s->disk, sizeof(s->disk));
    s->disk.free_sectors = AX_STORAGE_UNKNOWN_FREE;
    s->disk_status = s->api->storage->status(s->api->context, &s->disk);
    if (!s->disk_status && s->disk.free_sectors != AX_STORAGE_UNKNOWN_FREE &&
        s->disk.free_sectors > s->disk.sectors)
      s->disk_status = AX_E_RANGE;
    s->capacity_cached |= 1u;
  }
  if (original && !(s->capacity_cached & 2u)) {
    zero(&s->original_space, sizeof(s->original_space));
    s->original_space_status = AX_E_UNAVAILABLE;
    if (s->api->storage->size >= AX_STORAGE_CAPACITY_BYTES && s->api->storage->original_space)
      s->original_space_status =
          s->api->storage->original_space(s->api->context, &s->original_space);
    if (!s->original_space_status && s->original_space.free_bytes > s->original_space.total_bytes)
      s->original_space_status = AX_E_RANGE;
    s->capacity_cached |= 2u;
  }
}
static void refresh(struct shell* s, int preserve, int tree) {
  invalidate_pages(s);
  release(s, s->icon_path);
  s->icon_path = 0;
  s->icon_info.icon_width = s->icon_info.icon_height = 0;
  char selected_name[AX_PATH_NAME_BYTES];
  selected_name[0] = 0;
  ax_u32 mode = PAGE_FIRST;
  if (preserve && s->rows) {
    copy_bytes(selected_name, s->entries[s->selected].name,
               length(s->entries[s->selected].name) + 1);
    s->anchor = s->entries[0];
    mode = PAGE_AT;
  }
  s->directory_status = scan_page(s, mode, tree);
  if (!s->directory_status && !s->rows && s->count && mode != PAGE_FIRST)
    s->directory_status = scan_page(s, PAGE_BEFORE, tree);
  for (ax_u32 i = 0; selected_name[0] && i < s->rows; ++i)
    if (!compare_text(s->entries[i].name, selected_name))
      s->selected = i;
  capacity(s, 0);
}
static void free_names(struct shell* s, struct shell_name** head) {
  while (*head) {
    struct shell_name* next = (*head)->next;
    release(s, *head);
    *head = next;
  }
}
static struct shell_name* new_name(struct shell* s, const char* value) {
  ax_u32 n = length(value) + 1;
  struct shell_name* item = allocate(s, (ax_u32)sizeof(*item) + n);
  if (item) {
    item->next = 0;
    copy_bytes(item->text, value, n);
  }
  return item;
}
static int is_marked(struct shell* s, const char* value) {
  for (struct shell_name* item = s->marks; item; item = item->next)
    if (!compare_text(item->text, value))
      return 1;
  return 0;
}
static void clear_marks(struct shell* s) {
  free_names(s, &s->marks);
  s->marked = 0;
}
static void mark(struct shell* s) {
  if (!s->rows)
    return;
  const char* name = s->entries[s->selected].name;
  struct shell_name** link = &s->marks;
  while (*link && compare_text((*link)->text, name))
    link = &(*link)->next;
  if (*link) {
    struct shell_name* item = *link;
    *link = item->next;
    release(s, item);
    --s->marked;
  } else {
    *link = new_name(s, name);
    if (*link)
      ++s->marked;
    else
      message(s, tr(s, AXS_SELECT), name, AX_E_RESOURCE);
  }
}
static void mark_all(struct shell* s) {
  struct shell_name* list = 0;
  ax_u32 count = 0;
  ax_i32 fd = s->api->paths->dir_open(s->api->context, s->path);
  if (fd < 0) {
    message(s, tr(s, AXS_SELECT_ALL), s->path, fd);
    return;
  }
  ax_i32 status;
  while ((status = s->api->paths->dir_read(s->api->context, fd, &s->work)) > 0) {
    if (dot_entry(s->work.name))
      continue;
    struct shell_name* item = new_name(s, s->work.name);
    if (!item) {
      status = AX_E_RESOURCE;
      break;
    }
    item->next = list;
    list = item;
    ++count;
  }
  ax_status closed = s->api->paths->dir_close(s->api->context, fd);
  if (status >= 0)
    status = closed;
  if (status) {
    free_names(s, &list);
    message(s, tr(s, AXS_SELECT_ALL), s->path, status);
  } else {
    clear_marks(s);
    s->marks = list;
    s->marked = count;
  }
}
static void icon(struct shell* s, ax_i32 x, ax_i32 y, const struct ax_directory_entry* entry,
                 ax_u32 shade) {
  if (entry->info.attributes & AX_PATH_DIRECTORY) {
    s->api->line(s->screen, x, y + 1, x + 3, y + 1, shade);
    s->api->line(s->screen, x, y + 2, x + 6, y + 2, shade);
    s->api->line(s->screen, x, y + 6, x + 6, y + 6, shade);
    s->api->line(s->screen, x, y + 2, x, y + 6, shade);
    s->api->line(s->screen, x + 6, y + 2, x + 6, y + 6, shade);
  } else if (type_is(entry->name, "AXF")) {
    for (ax_i32 i = 0; i < 4; ++i)
      s->api->line(s->screen, x + i, y + i, x + i, y + 6 - i, shade);
  } else {
    s->api->line(s->screen, x, y, x + 4, y, shade);
    s->api->line(s->screen, x, y, x, y + 6, shade);
    s->api->line(s->screen, x + 5, y + 1, x + 5, y + 6, shade);
    s->api->line(s->screen, x, y + 6, x + 5, y + 6, shade);
    if (type_is(entry->name, "AXRT"))
      s->api->line(s->screen, x + 1, y + 3, x + 4, y + 3, shade);
  }
}
static void metadata_icon(struct shell* s, const struct ax_package_info* package, ax_i32 x,
                          ax_i32 y, ax_u32 side, ax_u32 shade) {
  ax_u32 w = package->icon_width, h = package->icon_height;
  if (!w || !h || w > 16 || h > 16)
    return;
  ax_u32 stride = (w + 7u) / 8u;
  for (ax_u32 row = 0; row < side; ++row)
    for (ax_u32 col = 0; col < side; ++col) {
      ax_u32 sy = row * h / side, sx = col * w / side;
      if (package->icon[sy * stride + sx / 8u] & (1u << (sx % 8u)))
        s->api->pixel(s->screen, x + (ax_i32)col, y + (ax_i32)row, shade);
    }
}
static void selected_metadata(struct shell* s) {
  if (!s->rows || !type_is(s->entries[s->selected].name, "AXF") ||
      (s->entries[s->selected].info.attributes & AX_PATH_DIRECTORY) || !s->ops ||
      s->ops->size < __builtin_offsetof(struct ax_shell_ops, preview) + sizeof(s->ops->preview) ||
      !s->ops->preview) {
    release(s, s->icon_path);
    s->icon_path = 0;
    zero(&s->icon_info, sizeof(s->icon_info));
    return;
  }
  char* path = join(s, s->path, s->entries[s->selected].name);
  if (!path) {
    release(s, s->icon_path);
    s->icon_path = 0;
    zero(&s->icon_info, sizeof(s->icon_info));
    return;
  }
  if (s->icon_path && !compare_text(s->icon_path, path)) {
    release(s, path);
    return;
  }
  release(s, s->icon_path);
  s->icon_path = path;
  zero(&s->icon_info, sizeof(s->icon_info));
  s->icon_info.size = sizeof(s->icon_info);
  if (s->ops->preview(s->ops->context, path, &s->icon_info))
    zero(&s->icon_info, sizeof(s->icon_info));
  s->icon_info.name[AX_PACKAGE_NAME_BYTES - 1u] = 0;
}
/* Exact floor(value * scale / total), without a 32-bit multiply overflow.
 * The small display scale is at most 242. Unknown capacity has no ratio. */
static ax_u32 capacity_ratio(ax_u32 value, ax_u32 total, ax_u32 scale) {
  if (!total)
    return 0;
  if (value >= total)
    return scale;
  ax_u32 remainder = 0, result = 0;
  for (ax_u32 i = 0; i < scale; ++i) {
    if (remainder >= total - value) {
      remainder -= total - value;
      ++result;
    } else
      remainder += value;
  }
  return result;
}
static void sector_size(char* out, ax_u32 sectors) {
  if (sectors <= 0x7FFFFFu)
    size_text(out, sectors * 512u);
  else
    append(number(out, sectors / 2048u), "M");
}
static void capacity_bar(struct shell* s, ax_i32 x, ax_u32 width, ax_u32 free, ax_u32 total,
                         int known) {
  fill(s, x, 2, (ax_i32)width, 8, 0);
  fill(s, x + 1, 3, (ax_i32)width - 2, 6, 7);
  if (known && total) {
    ax_u32 available = capacity_ratio(free, total, width - 4u);
    if (available)
      fill(s, x + 2, 4, (ax_i32)available, 4, 0);
  } else
    text_box(s, x + ((ax_i32)width - 8) / 2, s->text_service ? 0 : 2, 8, 12, "?", 0);
}
static void read_telemetry(struct shell* s, struct ax_shell_telemetry* data) {
  zero(data, sizeof(*data));
  data->size = sizeof(*data);
  if (!s->ops ||
      s->ops->size <
          __builtin_offsetof(struct ax_shell_ops, telemetry) + sizeof(s->ops->telemetry) ||
      !s->ops->telemetry || s->ops->telemetry(s->ops->context, data) ||
      data->size != sizeof(*data)) {
    data->known = 0;
  }
  if (data->battery_percent > 100u)
    data->known &= ~AX_SHELL_TELEMETRY_BATTERY;
  /* The CPU status displays configured frequency only. Retain the old percent
   * field in the internal ABI, but do not reinterpret it as a frequency. */
  data->known &= ~AX_SHELL_TELEMETRY_CPU;
  if (data->clock_seconds >= 86400u)
    data->known &= ~AX_SHELL_TELEMETRY_CLOCK;
  if (!data->battery_millivolts || data->battery_millivolts > 20000u)
    data->known &= ~AX_SHELL_TELEMETRY_BATTERY_MV;
  if (!data->cpu_hz)
    data->known &= ~AX_SHELL_TELEMETRY_CPU_HZ;
  if (!(data->known & AX_SHELL_TELEMETRY_CPU_HZ)) {
    struct ax_hardware_snapshot hardware;
    hardware.size = sizeof(hardware);
    if (!aspex_hardware_snapshot(s->api, &hardware) && (hardware.valid & AX_HW_VALID_CPU) &&
        hardware.cpu_hz) {
      data->cpu_hz = hardware.cpu_hz;
      data->known |= AX_SHELL_TELEMETRY_CPU_HZ;
    }
  }
}
static void telemetry_text(struct shell* s, char* line, const struct ax_shell_telemetry* data) {
  ax_u32 mode = s->preferences.status;
  char* p = append(line, tr(s, mode == AX_SHELL_STATUS_BATTERY ? AXS_BATTERY
                               : mode == AX_SHELL_STATUS_CPU   ? AXS_CPU
                                                               : AXS_CLOCK));
  p = append(p, " ");
  if (mode == AX_SHELL_STATUS_BATTERY && (data->known & AX_SHELL_TELEMETRY_BATTERY))
    append(number(p, data->battery_percent), "%");
  else if (mode == AX_SHELL_STATUS_BATTERY && (data->known & AX_SHELL_TELEMETRY_BATTERY_MV)) {
    p = append(number(p, data->battery_millivolts / 1000u), ".");
    *p++ = (char)('0' + (data->battery_millivolts / 100u) % 10u);
    *p++ = (char)('0' + (data->battery_millivolts / 10u) % 10u);
    append(p, "V");
  } else if (mode == AX_SHELL_STATUS_CPU && (data->known & AX_SHELL_TELEMETRY_CPU_HZ)) {
    p = append(p, "cfg ");
    p = number(p, data->cpu_hz / 1000000u);
    ax_u32 tenth = (data->cpu_hz / 100000u) % 10u;
    if (tenth) {
      *p++ = '.';
      *p++ = (char)('0' + tenth);
    }
    append(p, "MHz");
  } else if (mode == AX_SHELL_STATUS_CLOCK && (data->known & AX_SHELL_TELEMETRY_CLOCK)) {
    ax_u32 hour = data->clock_seconds / 3600u, minute = data->clock_seconds / 60u % 60u;
    *p++ = (char)('0' + hour / 10u);
    *p++ = (char)('0' + hour % 10u);
    *p++ = ':';
    *p++ = (char)('0' + minute / 10u);
    *p++ = (char)('0' + minute % 10u);
    *p = 0;
  } else
    append(p, "--");
}
static void status_bar(struct shell* s, int compact) {
  if (s->preferences.status == AX_SHELL_STATUS_HIDDEN)
    return;
  int known = !s->disk_status && s->disk.sectors && s->disk.free_sectors != AX_STORAGE_UNKNOWN_FREE;
  if (s->preferences.status == AX_SHELL_STATUS_DUAL_BARS) {
    /* The original allocator contains the disk backing file. These are
     * separate logical free-space ratios and must never be added together. */
    /* In the browser, Aspex is already the first volume's identity. Use the
     * whole header for two equal-width bars instead of repeating the title.
     * Tree view retains its distinct title and the narrower status region. */
    text_box(s, compact ? 3 : 66, s->text_service ? 0 : 2, 32, 12, tr(s, AXS_ASPEX), 0);
    capacity_bar(s, compact ? 38 : 99, compact ? 88 : 54, s->disk.free_sectors, s->disk.sectors,
                 known);
    text_box(s, compact ? 131 : 168, s->text_service ? 0 : 2, 32, 12, tr(s, AXS_OS), 0);
    capacity_bar(s, compact ? 166 : 200, compact ? 88 : 54, s->original_space.free_bytes,
                 s->original_space.total_bytes, !s->original_space_status);
    return;
  }
  char line[128];
  if (s->preferences.status >= AX_SHELL_STATUS_BATTERY) {
    struct ax_shell_telemetry data;
    read_telemetry(s, &data);
    telemetry_text(s, line, &data);
  } else if (!known || (s->preferences.status == AX_SHELL_STATUS_PERCENT && !s->disk.sectors))
    append(line, tr(s, AXS_CAPACITY_UNAVAILABLE));
  else if (s->preferences.status == AX_SHELL_STATUS_PERCENT)
    append(number(append(line, tr(s, AXS_FREE_PREFIX)),
                  capacity_ratio(s->disk.free_sectors, s->disk.sectors, 100)),
           "%");
  else {
    sector_size(line, s->disk.free_sectors);
    if (s->preferences.status == AX_SHELL_STATUS_AVAILABLE_TOTAL)
      sector_size(append(line + length(line), "/"), s->disk.sectors);
    else
      append(line + length(line), tr(s, AXS_FREE_SUFFIX));
  }
  ax_u32 width = text_width(s, line);
  if (width > 194u)
    width = 194u;
  text_box(s, 254 - (ax_i32)width, s->text_service ? 0 : 2, width, 12, line, 0);
}
static void header_tick(struct shell* s) {
  if (!s->header_live || s->preferences.status < AX_SHELL_STATUS_BATTERY)
    return;
  fill(s, 60, 0, 196, 12, 7);
  status_bar(s, 0);
  present(s);
}
static void draw(struct shell* s, int tree) {
  const char* const labels[3][6] = {{tr(s, AXS_OPEN), tr(s, AXS_MARK), tr(s, AXS_COPY),
                                     tr(s, AXS_MOVE), tr(s, AXS_MENU), tr(s, AXS_MORE)},
                                    {tr(s, AXS_PASTE), tr(s, AXS_RENAME), tr(s, AXS_DELETE),
                                     tr(s, AXS_MKDIR), tr(s, AXS_TREE), tr(s, AXS_MORE)},
                                    {tr(s, AXS_SORT), tr(s, AXS_DETAIL), tr(s, AXS_VIEW),
                                     tr(s, AXS_DISK), tr(s, AXS_SETUP), tr(s, AXS_MORE)}};
  const char* const tree_labels[6] = {tr(s, AXS_OPEN), tr(s, AXS_UP),   tr(s, AXS_ROOT),
                                      tr(s, AXS_PREV), tr(s, AXS_NEXT), tr(s, AXS_USE)};
  if (!tree)
    selected_metadata(s);
  capacity(s, s->preferences.status == AX_SHELL_STATUS_DUAL_BARS);
  if (!clear(s))
    return;
  int compact_header = !tree && s->preferences.status == AX_SHELL_STATUS_DUAL_BARS;
  if (compact_header)
    fill(s, 0, 0, 256, 12, 7);
  else
    title(s, tree ? tr(s, AXS_TREE) : tr(s, AXS_APP_TITLE));
  char line[256];
  status_bar(s, compact_header);
  s->header_live = !tree;
  ax_i32 path_y = s->text_service ? 13 : 15;
  text_tail(s, 4, path_y, 246, s->path, 7);
  ax_i32 heading_y = s->text_service ? 25 : 27;
  fill(s, 0, heading_y, 250, s->text_service ? 12 : 8, AX_LCD_LIGHT);
  text(s, 18, heading_y, tree ? tr(s, AXS_FOLDERS) : tr(s, AXS_NAME), 7);
  text(s, 166, heading_y, tr(s, AXS_TYPE), 7);
  text(s, 214, heading_y, tr(s, AXS_SIZE), 7);
  if (!tree && s->sort < 3u) {
    ax_i32 x = s->sort == 0 ? 153 : s->sort == 1 ? 199 : 244;
    s->api->line(s->screen, x, heading_y + 5, x + 4, heading_y + 5, AX_LCD_BLACK);
    s->api->line(s->screen, x + 1, heading_y + 4, x + 3, heading_y + 4, AX_LCD_BLACK);
    s->api->pixel(s->screen, x + 2, heading_y + 3, AX_LCD_BLACK);
  }
  ax_i32 first_y = s->text_service ? 39 : 38;
  for (ax_u32 i = 0; i < s->rows; ++i) {
    ax_i32 y = first_y + (ax_i32)(i * row_step(s));
    ax_u32 shade = i == s->selected ? 0 : 7;
    if (i == s->selected)
      fill(s, 0, s->text_service ? y : y - 1, 250, (ax_i32)row_step(s), AX_LCD_DARK);
    if (is_marked(s, s->entries[i].name)) {
      fill(s, 1, y + 1, 5, 5, shade);
      s->api->pixel(s->screen, 3, y + 3, 7u - shade);
    }
    if (!tree && i == s->selected && type_is(s->entries[i].name, "AXF") && s->icon_info.icon_width)
      metadata_icon(s, &s->icon_info, 9, y, 7, shade);
    else
      icon(s, 9, y, &s->entries[i], shade);
    text_box(s, 18, y, 144, row_step(s), s->entries[i].name, shade);
    text_box(s, 166, y, 37, row_step(s), kind(s, &s->entries[i]), shade);
    if (s->entries[i].info.attributes & AX_PATH_DIRECTORY)
      append(line, "-");
    else
      size_text(line, s->entries[i].info.bytes);
    ax_u32 width = text_width(s, line);
    if (width > 43u)
      width = 43u;
    text_box(s, 248 - (ax_i32)width, y, width, row_step(s), line, shade);
  }
  if (!s->rows)
    text(s, 8, 58,
         s->directory_status ? error_text(s, s->directory_status) : tr(s, AXS_EMPTY_DIRECTORY), 7);
  if (s->count > row_limit(s)) {
    s->api->line(s->screen, 252, first_y, 252, first_y + 60, 2);
    ax_u32 visible = row_limit(s);
    ax_u32 height = s->count <= visible ? 61u : 61u * visible / s->count;
    if (height < 3)
      height = 3;
    ax_u32 offset = s->count <= visible ? 0 : (61u - height) * s->first / (s->count - visible);
    if (offset + height > 61u)
      offset = 61u - height;
    fill(s, 251, first_y + (ax_i32)offset, 3, (ax_i32)height, 7);
  }
  s->api->line(s->screen, 0, 101, 255, 101, AX_LCD_LIGHT);
  if (s->notice[0])
    text(s, 2, s->text_service ? 102 : 105, s->notice, 7);
  else {
    char* p = line;
    if (s->marked) {
      append(number(p, s->marked), tr(s, AXS_SELECTED_SUFFIX));
    } else if (s->clipboard)
      append(p, s->moving ? tr(s, AXS_MOVE_READY) : tr(s, AXS_COPY_READY));
    else if (s->disk.dirty)
      append(p, tr(s, AXS_REPAIR_DISK));
    else if (!tree && s->icon_info.name[0])
      append(p, s->icon_info.name);
    else if (s->rows)
      shorten(p, s->entries[s->selected].name, sizeof(line) - 1u, 0);
    else
      *p = 0;
    char position[32];
    p = number(position, s->count ? s->first + s->selected + 1 : 0);
    number(append(p, "/"), s->count);
    ax_u32 width = text_width(s, position);
    if (width > 76u)
      width = 76u;
    text_box(s, 2, s->text_service ? 102 : 105, 246u - width, 12, line, 7);
    text_box(s, 254 - (ax_i32)width, s->text_service ? 102 : 105, width, 12, position, AX_LCD_DARK);
  }
  if (tree)
    softkeys(s, tree_labels);
  else {
    const char* current[6];
    for (ax_u32 i = 0; i < 6; ++i)
      current[i] = labels[s->menu][i];
    const char* const pages[] = {"1/3 >", "2/3 >", "3/3 >"};
    current[5] = pages[s->menu];
    if (!s->menu && s->rows && !(s->entries[s->selected].info.attributes & AX_PATH_DIRECTORY)) {
      if (type_is(s->entries[s->selected].name, "AXF"))
        current[0] = tr(s, AXS_RUN);
      else if (type_is(s->entries[s->selected].name, "AXRT"))
        current[0] = tr(s, AXS_UPDATE);
    }
    softkeys(s, current);
  }
}

static void page(struct shell* s, int forward, int tree) {
  if (!s->rows || (forward ? s->first + s->rows >= s->count : !s->first))
    return;
  struct shell_page_cache* cache = s->page_cache;
  if (cache && cache->rows && cache->kind == page_kind(s, tree) &&
      (forward ? cache->first == s->first + s->rows : cache->first + cache->rows == s->first)) {
    ax_u32 old_first = s->first, old_rows = s->rows, rows = cache->rows;
    for (ax_u32 i = 0; i < old_rows || i < rows; ++i) {
      if (i < rows)
        s->work = cache->entries[i];
      if (i < old_rows)
        cache->entries[i] = s->entries[i];
      if (i < rows)
        s->entries[i] = s->work;
    }
    s->first = cache->first;
    s->rows = rows;
    cache->first = old_first;
    cache->rows = old_rows;
    s->selected = forward ? 0 : rows - 1u;
    return;
  }
  if (!cache) {
    s->page_cache = allocate(s, sizeof(*cache));
    if (s->page_cache)
      s->page_cache->rows = 0;
  }
  s->anchor = s->entries[forward ? s->rows - 1 : 0];
  s->directory_status = scan_page(s, forward ? PAGE_AFTER : PAGE_BEFORE, tree);
  s->selected = forward || !s->rows ? 0 : s->rows - 1;
}
static void navigate(struct shell* s, ax_u32 value, int tree) {
  if (value == AX_KEY_UP) {
    if (s->selected)
      --s->selected;
    else
      page(s, 0, tree);
  } else if (value == AX_KEY_DOWN) {
    if (s->selected + 1 < s->rows)
      ++s->selected;
    else
      page(s, 1, tree);
  } else if (value == 40u) /* minus */
    page(s, 0, tree);
  else if (value == 45u) /* plus */
    page(s, 1, tree);
}
static void change_path(struct shell* s, char* path, int tree) {
  if (!path) {
    message(s, tr(s, AXS_OPEN_DIRECTORY), tr(s, AXS_PATH_ALLOCATION_FAILED), AX_E_RESOURCE);
    return;
  }
  release(s, s->path);
  s->path = path;
  clear_marks(s);
  s->selected = 0;
  refresh(s, 0, tree);
}
static void parent_directory(struct shell* s, int tree) {
  ax_u32 n = length(s->path);
  if (n <= 1)
    return;
  char* parent = duplicate(s, s->path);
  if (!parent)
    return;
  while (n > 1 && parent[n - 1] == '/')
    parent[--n] = 0;
  while (n > 1 && parent[n - 1] != '/')
    parent[--n] = 0;
  if (n > 1)
    parent[n - 1] = 0;
  change_path(s, parent, tree);
}
static int choice_at(struct shell* s, const char* heading, const char* const* items, ax_u32 count,
                     ax_u32 selected) {
  const char* const labels[6] = {tr(s, AXS_OK), "", "", "", "", tr(s, AXS_BACK)};
  if (selected >= count)
    selected = 0;
  for (;;) {
    if (!clear(s))
      return -1;
    title(s, heading);
    ax_u32 step = s->text_service ? 13u : 11u;
    ax_u32 rows = 94u / step;
    ax_u32 first = selected / rows * rows;
    for (ax_u32 i = first; i < count && i < first + rows; ++i) {
      ax_i32 y = 18 + (ax_i32)((i - first) * step);
      if (i == selected)
        fill(s, 1, y - 1, 254, (ax_i32)step, 7);
      text(s, 6, y, items[i], i == selected ? 0 : 7);
    }
    softkeys(s, labels);
    ax_u32 k = key(s);
    if ((k == AX_KEY_F1 || k == KEY_ENTER) && count)
      return (int)selected;
    if (k == AX_KEY_F6 || k == AX_KEY_ON_C)
      return -1;
    if (k == AX_KEY_UP && selected)
      --selected;
    if (k == AX_KEY_DOWN && selected + 1 < count)
      ++selected;
    if (k == AX_KEY_LEFT)
      selected = selected >= rows ? selected - rows : 0;
    if (k == AX_KEY_RIGHT && count)
      selected = selected + rows < count ? selected + rows : count - 1;
  }
}
static int choice(struct shell* s, const char* heading, const char* const* items, ax_u32 count) {
  return choice_at(s, heading, items, count, 0);
}
static char physical_character(ax_u32 k, int alpha, int lower) {
  static const ax_u8 letter_keys[26] = {16, 17, 18, 19, 21, 22, 23, 24, 25, 26, 27, 28, 29,
                                        30, 31, 32, 33, 34, 35, 37, 38, 39, 40, 42, 43, 44};
  if (alpha) {
    for (ax_u32 i = 0; i < 26; ++i)
      if (k == letter_keys[i])
        return (char)((lower ? 'a' : 'A') + i);
    return k == 45u ? '_' : 0;
  }
  static const ax_u8 digit_keys[10] = {47, 42, 43, 44, 37, 38, 39, 32, 33, 34};
  for (ax_u32 i = 0; i < 10; ++i)
    if (k == digit_keys[i])
      return (char)('0' + i);
  return k == 48u ? '.' : k == 40u ? '-' : k == 45u ? '+' : 0;
}
static int valid_leaf(const char* name) {
  ax_u32 n = length(name), units = 0;
  if (!n || n >= AX_PATH_NAME_BYTES || name[n - 1] == '.' || name[n - 1] == ' ' || dot_entry(name))
    return 0;
  for (ax_u32 i = 0; i < n; ++i) {
    unsigned char c = (unsigned char)name[i];
    if (c < 32 || c == '/' || c == '\\' || c == ':' || c == '*' || c == '?' || c == '"' ||
        c == '<' || c == '>' || c == '|')
      return 0;
    if ((c & 0xC0u) != 0x80u)
      units += c >= 0xF0u ? 2u : 1u;
  }
  return units <= 255u;
}
/* This editor never relies on the stock modal's object ownership rules.
 * Real ALPHA+letter, digits, DEL and ENTER work; the visible character grid
 * also offers common filename characters without a hidden key chord. */
static char* input_name(struct shell* s, const char* heading, const char* initial) {
  const char* const labels[6] = {tr(s, AXS_ADD),   tr(s, AXS_DEL), tr(s, AXS_CASE),
                                 tr(s, AXS_CLEAR), tr(s, AXS_OK),  tr(s, AXS_BACK)};
  static const char characters[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._- +()[]!@#$%&=,;";
  const ax_u32 choices = sizeof(characters) - 1u;
  char* value = allocate(s, AX_PATH_NAME_BYTES);
  if (!value)
    return 0;
  ax_u32 n = length(initial), selected = 0, alpha = 0;
  int lower = 0;
  copy_bytes(value, initial, n + 1);
  for (;;) {
    if (!clear(s))
      break;
    title(s, heading);
    text_tail(s, 5, s->text_service ? 17 : 20, 246, value, 7);
    rule(s, 31);
    text(s, 4, 36,
         alpha ? (lower ? tr(s, AXS_ALPHA_LOWERCASE) : tr(s, AXS_ALPHA_UPPERCASE))
               : tr(s, AXS_ALPHA_LETTERS_DIGITS_DIRECT),
         7);
    ax_u32 first = selected / 39u * 39u;
    for (ax_u32 i = first; i < choices && i < first + 39u; ++i) {
      ax_i32 x = 7 + (ax_i32)((i - first) % 13u) * 19;
      ax_i32 y = 51 + (ax_i32)((i - first) / 13u) * 13;
      char c[2] = {characters[i], 0};
      if (lower && c[0] >= 'A' && c[0] <= 'Z')
        c[0] = (char)(c[0] - 'A' + 'a');
      if (i == selected)
        fill(s, x - 3, y - 1, 13, s->text_service ? 13 : 11, 7);
      text(s, x, y, c, i == selected ? 0 : 7);
      if (c[0] == ' ')
        s->api->line(s->screen, x, y + 6, x + 4, y + 6, i == selected ? 0 : 7);
    }
    text(s, 4, 96, tr(s, AXS_ARROWS_PICK_ADD_ENTER_SAVES), 7);
    softkeys(s, labels);
    ax_u32 k = key(s);
    if (k == AX_KEY_F6 || k == AX_KEY_ON_C)
      break;
    if (k == AX_KEY_F5 || k == KEY_ENTER) {
      if (valid_leaf(value))
        return value;
      message(s, tr(s, AXS_INVALID_NAME), tr(s, AXS_USE_A_NAME_WITHOUT_QUESTION), AX_E_RANGE);
      continue;
    }
    if (k == KEY_ALPHA) {
      alpha = alpha == 1 ? 2 : alpha == 2 ? 0 : 1;
      continue;
    }
    if (k == AX_KEY_F3 || k == KEY_SHIFT) {
      lower = !lower;
      continue;
    }
    if (k == AX_KEY_F4) {
      value[n = 0] = 0;
      continue;
    }
    if (k == AX_KEY_F2 || k == KEY_DELETE) {
      if (n) {
        --n;
        while (n && ((unsigned char)value[n] & 0xC0u) == 0x80u)
          --n;
        value[n] = 0;
      }
      continue;
    }
    if (k == AX_KEY_LEFT)
      selected = selected ? selected - 1 : choices - 1;
    else if (k == AX_KEY_RIGHT)
      selected = (selected + 1) % choices;
    else if (k == AX_KEY_UP)
      selected = selected >= 13 ? selected - 13 : choices - 1;
    else if (k == AX_KEY_DOWN)
      selected = selected + 13 < choices ? selected + 13 : 0;
    else {
      char c = k == AX_KEY_F1 ? characters[selected] : physical_character(k, alpha != 0, lower);
      if (k == AX_KEY_F1 && lower && c >= 'A' && c <= 'Z')
        c = (char)(c - 'A' + 'a');
      if (alpha == 1)
        alpha = 0;
      if (c && n + 1 < AX_PATH_NAME_BYTES) {
        value[n++] = c;
        value[n] = 0;
      }
    }
  }
  release(s, value);
  return 0;
}
static void focus_name(struct shell* s, const char* name) {
  char* path = join(s, s->path, name);
  if (!path || s->api->paths->stat(s->api->context, path, &s->anchor.info)) {
    release(s, path);
    refresh(s, 1, 0);
    return;
  }
  release(s, path);
  copy_bytes(s->anchor.name, name, length(name) + 1);
  s->selected = 0;
  s->directory_status = scan_page(s, PAGE_AT, 0);
  capacity(s, 0);
  release(s, s->icon_path);
  s->icon_path = 0;
}
/* Transient, pointer-free state handed to the resident dispatcher. This is not
 * a disk format: the version rejects a snapshot from a different Shell. The
 * variable region contains path, page anchor, focus, marks, clipboard, in that
 * order, with every UTF-8 string NUL terminated inside the declared extent. */
#define SNAPSHOT_MAGIC 0x31534841u
struct shell_snapshot {
  ax_u32 magic, bytes, version;
  struct ax_shell_preferences preferences;
  ax_u32 sort, menu, moving, marked, clipboard_count;
  ax_status migration_status;
};
static int snapshot_add(ax_u32* bytes, const char* value) {
  ax_u32 n = length(value) + 1u;
  if (n > 0x7FFFFFFFu - *bytes)
    return 0;
  *bytes += n;
  return 1;
}
static char* snapshot_string(char* out, const char* value) {
  ax_u32 n = length(value) + 1u;
  copy_bytes(out, value, n);
  return out + n;
}
static ax_status defer_application(struct shell* s, const char* path) {
  struct shell_snapshot header = {.magic = SNAPSHOT_MAGIC,
                                  .bytes = sizeof(header),
                                  .version = 1,
                                  .preferences = s->preferences,
                                  .sort = s->sort,
                                  .menu = s->menu,
                                  .moving = s->moving,
                                  .migration_status = s->migration_status};
  const char* anchor = s->rows ? s->entries[0].name : "";
  const char* focus = s->rows ? s->entries[s->selected].name : "";
  if (!snapshot_add(&header.bytes, s->path) || !snapshot_add(&header.bytes, anchor) ||
      !snapshot_add(&header.bytes, focus))
    return AX_E_RESOURCE;
  for (struct shell_name* name = s->marks; name; name = name->next) {
    if (!snapshot_add(&header.bytes, name->text))
      return AX_E_RESOURCE;
    ++header.marked;
  }
  for (struct shell_name* name = s->clipboard; name; name = name->next) {
    if (!snapshot_add(&header.bytes, name->text))
      return AX_E_RESOURCE;
    ++header.clipboard_count;
  }
  void* snapshot = allocate(s, header.bytes);
  if (!snapshot)
    return AX_E_RESOURCE;
  copy_bytes(snapshot, &header, sizeof(header));
  char* next = (char*)snapshot + sizeof(header);
  next = snapshot_string(next, s->path);
  next = snapshot_string(next, anchor);
  next = snapshot_string(next, focus);
  for (struct shell_name* name = s->marks; name; name = name->next)
    next = snapshot_string(next, name->text);
  for (struct shell_name* name = s->clipboard; name; name = name->next)
    next = snapshot_string(next, name->text);
  ax_status status = s->ops->defer_launch(s->ops->context, path, snapshot, header.bytes);
  release(s, snapshot);
  return status;
}
static const char* snapshot_next(const char** next, ax_u32* remaining) {
  const char* result = *next;
  ax_u32 n = 0;
  while (n < *remaining && result[n])
    ++n;
  if (n == *remaining)
    return 0;
  *next += n + 1u;
  *remaining -= n + 1u;
  return result;
}
static int snapshot_leaf(const char* name, int empty) {
  return name && ((!*name && empty) || (length(name) < AX_PATH_NAME_BYTES && valid_leaf(name)));
}
static ax_status restore_snapshot(struct shell* s, const void* data, ax_u32 bytes) {
  if (!data || bytes < sizeof(struct shell_snapshot) + 3u || bytes > 0x7FFFFFFFu)
    return AX_E_TYPE;
  struct shell_snapshot header;
  copy_bytes(&header, data, sizeof(header));
  if (header.magic != SNAPSHOT_MAGIC || header.version != 1u || header.bytes != bytes ||
      header.preferences.language > AX_SHELL_LANGUAGE_CHINESE ||
      header.preferences.status > AX_SHELL_STATUS_MAX || header.preferences.sort > 3u ||
      header.sort > 3u || header.menu > 2u || header.moving > 1u ||
      header.marked > bytes - sizeof(header) || header.clipboard_count > bytes - sizeof(header))
    return AX_E_TYPE;
  const char* next = (const char*)data + sizeof(header);
  ax_u32 remaining = bytes - sizeof(header);
  const char* path = snapshot_next(&next, &remaining);
  const char* anchor = snapshot_next(&next, &remaining);
  const char* focus = snapshot_next(&next, &remaining);
  if (!path || path[0] != '/' || !snapshot_leaf(anchor, 1) || !snapshot_leaf(focus, 1))
    return AX_E_TYPE;
  /* Validate the complete extent before allocating or publishing any state. */
  const char* names = next;
  ax_u32 names_bytes = remaining;
  for (ax_u32 i = 0; i < header.marked; ++i)
    if (!snapshot_leaf(snapshot_next(&next, &remaining), 0))
      return AX_E_TYPE;
  for (ax_u32 i = 0; i < header.clipboard_count; ++i) {
    const char* item = snapshot_next(&next, &remaining);
    if (!item || item[0] != '/')
      return AX_E_TYPE;
  }
  if (remaining)
    return AX_E_TYPE;
  char* restored_path = duplicate(s, path);
  struct shell_name *marks = 0, *clipboard = 0;
  next = names;
  remaining = names_bytes;
  if (!restored_path)
    return AX_E_RESOURCE;
  for (ax_u32 list = 0; list < 2u; ++list) {
    ax_u32 count = list ? header.clipboard_count : header.marked;
    struct shell_name** link = list ? &clipboard : &marks;
    for (ax_u32 i = 0; i < count; ++i) {
      *link = new_name(s, snapshot_next(&next, &remaining));
      if (!*link) {
        free_names(s, &marks);
        free_names(s, &clipboard);
        release(s, restored_path);
        return AX_E_RESOURCE;
      }
      link = &(*link)->next;
    }
  }
  release(s, s->path);
  free_names(s, &s->marks);
  free_names(s, &s->clipboard);
  s->path = restored_path;
  s->marks = marks;
  s->clipboard = clipboard;
  s->marked = header.marked;
  s->preferences = header.preferences;
  s->sort = header.sort;
  s->menu = header.menu;
  s->moving = header.moving;
  s->migration_status = header.migration_status;
  resolve_language(s);
  /* The saved anchor already identifies the page to enumerate. Reading the
   * first page before immediately replacing it doubles directory I/O on every
   * application return. Discard old page state before the anchor's fallback,
   * since the application may have removed or renamed that entry. */
  invalidate_pages(s);
  s->rows = s->selected = 0;
  if (*anchor)
    focus_name(s, anchor);
  else
    refresh(s, 0, 0);
  int found = !*focus;
  for (ax_u32 i = 0; i < s->rows; ++i)
    if (!compare_text(s->entries[i].name, focus)) {
      s->selected = i;
      found = 1;
      break;
    }
  if (!found)
    focus_name(s, focus);
  return AX_OK;
}
static void create_directory(struct shell* s) {
  char* name = input_name(s, tr(s, AXS_NEW_DIRECTORY), "");
  if (!name)
    return;
  char* path = join(s, s->path, name);
  invalidate_capacity(s);
  ax_status status = path ? s->api->paths->mkdir(s->api->context, path) : AX_E_RESOURCE;
  if (status)
    message(s, tr(s, AXS_CREATE_DIRECTORY), name, status);
  else
    notice(s, tr(s, AXS_DIRECTORY_CREATED));
  release(s, path);
  if (!status)
    focus_name(s, name);
  else
    refresh(s, 1, 0);
  release(s, name);
}
static void rename_entry(struct shell* s) {
  if (!s->rows)
    return;
  char* name = input_name(s, tr(s, AXS_RENAME), s->entries[s->selected].name);
  if (!name)
    return;
  char* source = join(s, s->path, s->entries[s->selected].name);
  char* target = join(s, s->path, name);
  invalidate_capacity(s);
  ax_status status =
      source && target ? s->api->paths->rename(s->api->context, source, target) : AX_E_RESOURCE;
  if (status)
    message(s, tr(s, AXS_RENAME), name, status);
  else {
    clear_marks(s);
    notice(s, tr(s, AXS_RENAMED));
  }
  release(s, source);
  release(s, target);
  if (!status)
    focus_name(s, name);
  else
    refresh(s, 1, 0);
  release(s, name);
}
static void capture(struct shell* s, int moving) {
  if (!s->rows && !s->marks)
    return;
  struct shell_name *list = 0, **tail = &list;
  struct shell_name* mark_item = s->marks;
  ax_status status = AX_OK;
  do {
    const char* name = mark_item ? mark_item->text : s->entries[s->selected].name;
    char* path = join(s, s->path, name);
    *tail = path ? new_name(s, path) : 0;
    release(s, path);
    if (!*tail) {
      status = AX_E_RESOURCE;
      break;
    }
    tail = &(*tail)->next;
    if (mark_item)
      mark_item = mark_item->next;
  } while (mark_item);
  if (status) {
    free_names(s, &list);
    message(s, tr(s, AXS_CLIPBOARD), tr(s, AXS_SELECTION_RETAINED), status);
  } else {
    free_names(s, &s->clipboard);
    s->clipboard = list;
    s->moving = (ax_u32)moving;
    notice(s, moving ? tr(s, AXS_MOVE_READY_OPEN_TARGET_AND_PASTE)
                     : tr(s, AXS_COPY_READY_OPEN_TARGET_AND_PASTE));
  }
}
static int descendant(const char* source, const char* target) {
  while (*source && upper(*source) == upper(*target)) {
    ++source;
    ++target;
  }
  return !*source && (!*target || *target == '/');
}
static ax_status copy_file(struct shell* s, const char* source, const char* target) {
  ax_i32 in = s->api->paths->open(s->api->context, source, AX_PATH_READ);
  if (in < 0)
    return in;
  ax_i32 out = s->api->paths->open(s->api->context, target,
                                   AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_EXCLUSIVE);
  ax_status status = out < 0 ? out : AX_OK;
  if (out >= 0) {
    for (;;) {
      ax_i32 count =
          s->api->file_read(s->api->context, in, s->transfer_buffer, sizeof(s->transfer_buffer));
      if (count < 0 || count > (ax_i32)sizeof(s->transfer_buffer)) {
        status = count < 0 ? count : AX_E_IO;
        break;
      }
      if (!count)
        break;
      ax_u32 done = 0;
      while (done < (ax_u32)count) {
        ax_i32 written = s->api->file_write(s->api->context, out, s->transfer_buffer + done,
                                            (ax_u32)count - done);
        if (written <= 0 || (ax_u32)written > (ax_u32)count - done) {
          status = written < 0 ? written : AX_E_NO_SPACE;
          break;
        }
        done += (ax_u32)written;
      }
      if (status)
        break;
    }
    ax_status closed = s->api->file_close(s->api->context, out);
    if (!status)
      status = closed;
  }
  ax_status closed = s->api->file_close(s->api->context, in);
  if (!status)
    status = closed;
  if (status && out >= 0)
    (void)s->api->paths->unlink(s->api->context, target);
  return status;
}
static struct walk_frame* frame(struct shell* s, struct walk_frame* parent, const char* source,
                                const char* target) {
  struct walk_frame* f = allocate(s, sizeof(*f));
  if (!f)
    return 0;
  f->parent = parent;
  f->source = duplicate(s, source);
  f->destination = target ? duplicate(s, target) : 0;
  f->after = 0;
  if (!f->source || (target && !f->destination)) {
    release(s, f->source);
    release(s, f->destination);
    release(s, f);
    return 0;
  }
  return f;
}
static struct walk_frame* pop_frame(struct shell* s, struct walk_frame* f) {
  struct walk_frame* parent = f->parent;
  release(s, f->source);
  release(s, f->destination);
  release(s, f->after);
  release(s, f);
  return parent;
}
/* Select the next child by name and close its directory before any mutation.
 * Heap frames make depth depend on available memory, not the ARM C stack. */
static ax_i32 next_child(struct shell* s, struct walk_frame* f) {
  ax_i32 fd = s->api->paths->dir_open(s->api->context, f->source);
  if (fd < 0)
    return fd;
  ax_i32 status;
  int found = 0;
  while ((status = s->api->paths->dir_read(s->api->context, fd, &s->work)) > 0) {
    if (dot_entry(s->work.name) || (f->after && compare_text(s->work.name, f->after) <= 0))
      continue;
    if (!found || compare_text(s->work.name, s->anchor.name) < 0) {
      s->anchor = s->work;
      found = 1;
    }
  }
  ax_status closed = s->api->paths->dir_close(s->api->context, fd);
  if (status < 0 || closed)
    return status < 0 ? status : closed;
  if (!found)
    return 0;
  char* after = duplicate(s, s->anchor.name);
  if (!after)
    return AX_E_RESOURCE;
  release(s, f->after);
  f->after = after;
  return 1;
}
static ax_status walk(struct shell* s, const char* source, const char* target) {
  struct ax_path_info info;
  ax_status status = s->api->paths->stat(s->api->context, source, &info);
  if (status)
    return status;
  if (!(info.attributes & AX_PATH_DIRECTORY))
    return target ? copy_file(s, source, target) : s->api->paths->unlink(s->api->context, source);
  if (target && descendant(source, target))
    return AX_E_ARGUMENT;
  struct walk_frame* current = frame(s, 0, source, target);
  if (!current)
    return AX_E_RESOURCE;
  if (target)
    status = s->api->paths->mkdir(s->api->context, target);
  while (current && !status) {
    ax_i32 next = next_child(s, current);
    if (next < 0) {
      status = next;
      break;
    }
    if (!next) {
      if (!target)
        status = s->api->paths->unlink(s->api->context, current->source);
      current = pop_frame(s, current);
      continue;
    }
    char* from = join(s, current->source, s->anchor.name);
    char* to = target ? join(s, current->destination, s->anchor.name) : 0;
    if (!from || (target && !to))
      status = AX_E_RESOURCE;
    else if (s->anchor.info.attributes & AX_PATH_DIRECTORY) {
      struct walk_frame* child = frame(s, current, from, to);
      if (!child)
        status = AX_E_RESOURCE;
      else {
        if (target)
          status = s->api->paths->mkdir(s->api->context, to);
        current = child;
      }
    } else
      status = target ? copy_file(s, from, to) : s->api->paths->unlink(s->api->context, from);
    release(s, from);
    release(s, to);
  }
  while (current)
    current = pop_frame(s, current);
  return status;
}
static void busy(struct shell* s, const char* heading, const char* path) {
  if (!clear(s))
    return;
  title(s, heading);
  text_tail(s, 4, 42, 248, path, 7);
  text(s, 4, 77, tr(s, AXS_PLEASE_KEEP_THE_CALCULATOR_ON), 7);
  present(s);
}
static ax_status create_volume(struct shell* s);
static void migrate_data(struct shell* s, int announce_success) {
  if (!s->ops || !s->ops->migrate)
    return;
  invalidate_capacity(s);
  busy(s, tr(s, AXS_MIGRATING_LEGACY_DATA), tr(s, AXS_PREPARING_ASPEX_FILES));
  s->migration_status = s->ops->migrate(s->ops->context);
  s->screen = s->api->managed_surface(s->api->context);
  if (s->migration_status == AX_MIGRATION_NEEDS_VOLUME) {
    s->migration_status = create_volume(s);
    if (s->migration_status == AX_MIGRATION_NEEDS_VOLUME) {
      notice(s, tr(s, AXS_DISK_NOT_CREATED_RUN_IS_LOCKED));
      return;
    }
    if (!s->migration_status) {
      busy(s, tr(s, AXS_MIGRATING_LEGACY_DATA), tr(s, AXS_PREPARING_ASPEX_FILES));
      s->migration_status = s->ops->migrate(s->ops->context);
      s->screen = s->api->managed_surface(s->api->context);
    }
  }
  if (s->migration_status == AX_MIGRATION_NEEDS_VOLUME) {
    notice(s, tr(s, AXS_DISK_UNAVAILABLE_RETRY_MIGRATION));
    return;
  }
  if (s->migration_status)
    message(s,
            tr(s, s->migration_status == AX_E_DIRTY ? AXS_DISK_NEEDS_REPAIR
                                                    : AXS_DATA_MIGRATION_INCOMPLETE),
            tr(s, AXS_ORIGINAL_FILES_RETAINED), s->migration_status);
  else if (announce_success)
    notice(s, tr(s, AXS_DATA_MIGRATION_COMPLETE));
}
static void paste(struct shell* s) {
  if (!s->clipboard) {
    notice(s, tr(s, AXS_CLIPBOARD_IS_EMPTY));
    return;
  }
  ax_status status = AX_OK;
  invalidate_capacity(s);
  struct shell_name** link = &s->clipboard;
  while (*link) {
    struct shell_name* item = *link;
    char* target = join(s, s->path, leaf_name(item->text));
    busy(s, s->moving ? tr(s, AXS_MOVING) : tr(s, AXS_COPYING), item->text);
    if (!target)
      status = AX_E_RESOURCE;
    else if (descendant(item->text, target))
      status = AX_E_ARGUMENT;
    else
      status = s->moving ? s->api->paths->rename(s->api->context, item->text, target)
                         : walk(s, item->text, target);
    release(s, target);
    if (status) {
      message(s, s->moving ? tr(s, AXS_MOVE_STOPPED) : tr(s, AXS_COPY_STOPPED_CHECK_DESTINATION),
              item->text, status);
      break;
    }
    if (s->moving) {
      *link = item->next;
      release(s, item);
    } else
      link = &item->next;
  }
  if (!status)
    notice(s, s->moving ? tr(s, AXS_MOVE_COMPLETE) : tr(s, AXS_COPY_COMPLETE));
  refresh(s, 1, 0);
}
static void delete_entries(struct shell* s) {
  if (!s->rows && !s->marks)
    return;
  if (!confirm(s,
               s->marks ? tr(s, AXS_DELETE_MARKED_ITEMS_QUESTION)
                        : tr(s, AXS_DELETE_THIS_ITEM_QUESTION),
               s->marks ? tr(s, AXS_ALL_MARKED_FILES_AND_FOLDERS) : s->entries[s->selected].name,
               tr(s, AXS_FOLDER_CONTENTS_WILL_ALSO_BE_REMOVED)))
    return;
  struct shell_name* item = s->marks;
  invalidate_capacity(s);
  ax_status status;
  do {
    const char* name = item ? item->text : s->entries[s->selected].name;
    char* path = join(s, s->path, name);
    busy(s, tr(s, AXS_DELETING), name);
    status = path ? walk(s, path, 0) : AX_E_RESOURCE;
    release(s, path);
    if (status) {
      message(s, tr(s, AXS_DELETE_STOPPED), name, status);
      break;
    }
    if (item)
      item = item->next;
  } while (item);
  clear_marks(s);
  if (!status)
    notice(s, tr(s, AXS_DELETED));
  refresh(s, 1, 0);
}

static ax_i32 preview_page(struct shell* s, ax_i32 fd, ax_u32 offset, int render) {
  ax_i32 positioned = s->api->file_seek(s->api->context, fd, (ax_i32)offset, AX_SEEK_SET);
  if (positioned < 0)
    return positioned;
  ax_u32 bytes = 0;
  int eof = 0;
  while (bytes < sizeof(s->transfer_buffer)) {
    ax_i32 got = s->api->file_read(s->api->context, fd, s->transfer_buffer + bytes,
                                   sizeof(s->transfer_buffer) - bytes);
    if (got < 0 || (ax_u32)got > sizeof(s->transfer_buffer) - bytes)
      return got < 0 ? got : AX_E_IO;
    if (!got) {
      eof = 1;
      break;
    }
    bytes += (ax_u32)got;
  }
  ax_u32 used = 0;
  ax_u32 step = s->text_service ? 13u : 10u;
  for (ax_u32 row = 0; row < 80u / step && used < bytes; ++row) {
    char line[161];
    ax_u32 column = 0, output = 0;
    int end_buffer = 0;
    while (used < bytes && column < 40) {
      unsigned char c = s->transfer_buffer[used];
      if (c == '\n') {
        ++used;
        break;
      }
      if (c == '\r') {
        if (!eof && used + 1u == bytes) {
          end_buffer = 1;
          break;
        }
        ++used;
        if (used < bytes && s->transfer_buffer[used] == '\n')
          ++used;
        break;
      }
      char candidate[5] = {0};
      ax_u32 available = bytes - used < 4u ? bytes - used : 4u;
      copy_bytes(candidate, s->transfer_buffer + used, available);
      ax_u32 span = utf8_character(candidate, available);
      ax_u32 wanted = c >= 0xC2u && c <= 0xDFu   ? 2u
                      : c >= 0xE0u && c <= 0xEFu ? 3u
                      : c >= 0xF0u && c <= 0xF4u ? 4u
                                                 : 1u;
      if (!eof && available < wanted) {
        end_buffer = 1; /* Leave a possibly split UTF-8 scalar for the next page. */
        break;
      }
      ax_u32 added = span;
      if (c < 32u || c == 127u || (c >= 128u && span == 1u) ||
          (c == 0xC2u && (unsigned char)candidate[1] <= 0x9Fu)) {
        candidate[0] = c == '\t' ? ' ' : '?';
        added = 1; /* Invalid bytes/controls have an explicit visible replacement. */
      }
      copy_bytes(line + output, candidate, added);
      line[output + added] = 0;
      if (column && text_width(s, line) > 248u)
        break;
      output += added;
      used += span;
      ++column;
    }
    line[output] = 0;
    if (render)
      text(s, 4, 23 + (ax_i32)(row * step), line, 7);
    if (end_buffer)
      break;
  }
  return (ax_i32)used;
}
static void preview(struct shell* s, const char* path) {
  const char* const labels[6] = {tr(s, AXS_PREV), tr(s, AXS_NEXT), tr(s, AXS_TOP), "", "",
                                 tr(s, AXS_BACK)};
  ax_i32 fd = s->api->paths->open(s->api->context, path, AX_PATH_READ);
  if (fd < 0) {
    message(s, tr(s, AXS_OPEN_TEXT), path, fd);
    return;
  }
  ax_u32 offset = 0;
  ax_status status = AX_OK;
  ax_i32 size = s->api->file_size(s->api->context, fd);
  if (size < 0)
    status = size;
  while (!status) {
    if (!clear(s)) {
      status = AX_E_UNAVAILABLE;
      break;
    }
    char line[256];
    shorten(line, leaf_name(path), sizeof(line) - 1u, 0);
    title(s, line);
    ax_i32 consumed = preview_page(s, fd, offset, 1);
    if (consumed < 0) {
      status = consumed;
      break;
    }
    char* p = number(append(line, tr(s, AXS_BYTE)), offset);
    number(append(p, "/"), (ax_u32)size);
    text(s, 4, s->text_service ? 102 : 105, line, 7);
    softkeys(s, labels);
    ax_u32 k = key(s);
    if (k == AX_KEY_ON_C || k == AX_KEY_F6)
      break;
    if ((k == AX_KEY_F2 || k == AX_KEY_RIGHT || k == AX_KEY_DOWN) && consumed > 0 &&
        offset + (ax_u32)consumed < (ax_u32)size)
      offset += (ax_u32)consumed;
    if (k == AX_KEY_F3)
      offset = 0;
    if ((k == AX_KEY_F1 || k == AX_KEY_LEFT || k == AX_KEY_UP) && offset) {
      /* Recompute the previous wrapped page using constant memory. */
      ax_u32 at = 0, previous = 0;
      while (at < offset) {
        previous = at;
        consumed = preview_page(s, fd, at, 0);
        if (consumed <= 0) {
          status = consumed < 0 ? consumed : AX_E_IO;
          break;
        }
        at += (ax_u32)consumed;
      }
      offset = previous;
    }
  }
  ax_status closed = s->api->file_close(s->api->context, fd);
  if (!status)
    status = closed;
  if (status)
    message(s, tr(s, AXS_TEXT_PREVIEW), path, status);
}
static void version_text(char* out, ax_u32 version, int abi) {
  char* p = number(out, version >> 16);
  p = number(append(p, "."), abi ? version & 65535u : (version >> 8) & 255u);
  if (!abi)
    number(append(p, "."), version & 255u);
}
static void update_progress(void* context, ax_u32 phase, ax_u32 done, ax_u32 total) {
  struct shell* s = context;
  if (!clear(s))
    return;
  title(s, tr(s, AXS_UPDATE_ASPEX_RUNTIME));
  text(s, 4, 29,
       phase == AX_INSTALL_CHECKING   ? tr(s, AXS_CHECKING_RUNTIME_FORMAT)
       : phase == AX_INSTALL_COPYING  ? tr(s, AXS_WRITING_INACTIVE_RUNTIME_BANK)
       : phase == AX_INSTALL_COMPLETE ? tr(s, AXS_UPDATE_COMMITTED)
                                      : tr(s, AXS_COMMITTING_VERIFIED_RUNTIME),
       7);
  if (total) {
    ax_u32 percent = done >= total   ? 100u
                     : total >= 100u ? done / (total / 100u)
                                     : done * 100u / total;
    if (percent > 100u)
      percent = 100u;
    char line[16];
    number(append(line, tr(s, AXS_PERCENT)), percent);
    text(s, 4, 51, line, 7);
    fill(s, 5, 68, 246, 11, 7);
    fill(s, 6, 69, 244, 9, 0);
    if (percent)
      fill(s, 7, 70, (ax_i32)(242u * percent / 100u), 7, 7);
  }
  text(s, 4, 96, tr(s, AXS_PLEASE_KEEP_THE_CALCULATOR_ON), 7);
  present(s);
}
static void update_runtime(struct shell* s, const char* path) {
  struct ax_install_info info;
  zero(&info, sizeof(info));
  ax_status status = s->api->storage->inspect(s->api->context, path, &info);
  if (!status && info.kind != AX_INSTALL_AXRT)
    status = AX_E_TYPE;
  if (status) {
    message(s, tr(s, AXS_RUNTIME_CHECK_FAILED), path, status);
    return;
  }
  char line[256];
  version_text(append(line, tr(s, AXS_INSTALL_VERSION)), info.version, 0);
  if (!confirm(s, tr(s, AXS_UPDATE_ASPEX_RUNTIME_QUESTION), line,
               tr(s, AXS_ACTIVATES_AFTER_REOPENING_ASPEX)))
    return;
  invalidate_capacity(s);
  if (s->api->storage->size >= AX_STORAGE_PROGRESS_BYTES && s->api->storage->install_progress)
    status = s->api->storage->install_progress(s->api->context, path, &info, update_progress, s);
  else {
    update_progress(s, AX_INSTALL_COMMITTING, 0, 0);
    status = s->api->storage->install(s->api->context, path, &info);
  }
  if (status)
    message(s, tr(s, AXS_UPDATE_FAILED_RUNTIME_RETAINED), path, status);
  else
    message(s, tr(s, AXS_UPDATE_COMMITTED), tr(s, AXS_EXIT_AND_REOPEN_ASPEX_TO_ACTIVATE), AX_OK);
}
static void application_returned(struct shell* s, ax_status status, ax_i32 result) {
  invalidate_capacity(s);
  original_language(s);
  s->screen = s->api->managed_surface(s->api->context);
  if (status)
    message(s, tr(s, AXS_APPLICATION_COULD_NOT_START), error_text(s, status), status);
  else if (result) {
    char line[128];
    char* p = append(line, tr(s, AXS_APPLICATION_RETURNED));
    if (result < 0)
      p = append(p, "-");
    number(p, result < 0 ? 0u - (ax_u32)result : (ax_u32)result);
    notice(s, line);
  } else
    notice(s, tr(s, AXS_APPLICATION_FINISHED));
}
static void run_application(struct shell* s, const char* path) {
  invalidate_pages(s);
  struct ax_install_info info;
  zero(&info, sizeof(info));
  busy(s, tr(s, AXS_CHECKING_FILE), path);
  ax_status checked = s->api->storage->inspect(s->api->context, path, &info);
  if (checked) {
    message(s, tr(s, AXS_APPLICATION_CHECK_FAILED), path, checked);
    return;
  }
  if (info.kind != AX_INSTALL_AXF) {
    message(s, tr(s, AXS_APPLICATION_CHECK_FAILED), path, AX_E_TYPE);
    return;
  }
  if (info.app_id == AX_DIAGNOSTIC_APP_ID) {
    if (!s->ops || !s->ops->arm_diagnostic) {
      message(s, tr(s, AXS_STARTUP_DIAGNOSTICS), tr(s, AXS_BOOTSTRAP_UPDATE_REQUIRED),
              AX_E_UNAVAILABLE);
      return;
    }
    if (!confirm(s, tr(s, AXS_STAGE_STARTUP_DIAGNOSTICS_QUESTION),
                 tr(s, AXS_THE_FILE_MANAGER_WILL_CLOSE), tr(s, AXS_ARCHIVE_ONLY_NO_CONVERSION)))
      return;
    busy(s, tr(s, AXS_STAGING_DIAGNOSTICS), path);
    checked = s->ops->arm_diagnostic(s->ops->context, path);
    if (checked)
      message(s, tr(s, AXS_DIAGNOSTICS_NOT_READY), path, checked);
    else {
      message(s, tr(s, AXS_STAGED_FOR_NEXT_START), tr(s, AXS_RETURN_TO_HP_NORMAL_OFF_THEN_ON),
              AX_OK);
      s->maintenance = AX_SHELL_RESTART;
    }
    return;
  }
  if (info.app_id == AX_MAINTENANCE_APP_ID) {
    message(s, tr(s, AXS_LEGACY_TOOL_CANNOT_RUN), tr(s, AXS_USE_THE_CURRENT_DIAGNOSTICS_KIT),
            AX_E_CAPABILITY);
    return;
  }

  if (s->migration_status) {
    if (s->migration_status == AX_MIGRATION_NEEDS_VOLUME)
      message(s, tr(s, AXS_CREATE_DISK_TO_RUN_APPS), tr(s, AXS_DISK_CREATE_OR_RETRY_MIGRATION),
              AX_OK);
    else
      message(s, tr(s, AXS_DATA_MIGRATION_REQUIRED), tr(s, AXS_DISK_GROW_OR_RETRY_MIGRATION),
              s->migration_status);
    return;
  }
  int deferred = s->ops &&
                 s->ops->size >= __builtin_offsetof(struct ax_shell_ops, defer_launch) +
                                     sizeof(s->ops->defer_launch) &&
                 s->ops->defer_launch;
  if (!s->ops || (!s->ops->launch && !deferred)) {
    message(s, tr(s, AXS_RUN), tr(s, AXS_APPLICATION_LOADER_UNAVAILABLE), AX_E_UNAVAILABLE);
    return;
  }
  busy(s, tr(s, AXS_STARTING_APPLICATION), path);
  if (deferred) {
    ax_status status = defer_application(s, path);
    if (status)
      message(s, tr(s, AXS_APPLICATION_COULD_NOT_START), path, status);
    else
      s->maintenance = AX_SHELL_LAUNCH;
    return;
  }
  ax_i32 result = 0;
  ax_status status = s->ops->launch(s->ops->context, path, &result);
  /* The child may have changed pixels, resources and FAT contents. Reacquire
   * the borrowed surface and rescan around the same path and selected name. */
  application_returned(s, status, result);
  refresh(s, 1, 0);
}
static void requirements(struct shell* s, const struct ax_package_info* package) {
  const char* const labels[6] = {"", "", "", "", "", tr(s, AXS_BACK)};
  if (!clear(s))
    return;
  title(s, tr(s, AXS_FILE_REQUIREMENTS));
  char line[256];
  version_text(append(line, tr(s, AXS_APPLICATION_ABI)), package->minimum_abi, 1);
  text(s, 4, 24, line, 7);
  version_text(append(line, tr(s, AXS_RUNTIME_CORE)), package->minimum_core, 1);
  text(s, 4, 42, line, 7);
  version_text(append(line, tr(s, AXS_BOOTSTRAP)), package->minimum_bootstrap, 1);
  text(s, 4, 60, line, 7);
  softkeys(s, labels);
  ax_u32 k;
  do {
    k = key(s);
  } while (k != AX_KEY_F6 && k != AX_KEY_ON_C && k != KEY_ENTER);
}
static void details(struct shell* s, const char* path) {
  struct ax_path_info info;
  ax_status status = s->api->paths->stat(s->api->context, path, &info);
  if (status) {
    message(s, tr(s, AXS_FILE_DETAILS), path, status);
    return;
  }
  int app = type_is(path, "AXF"), runtime = type_is(path, "AXRT");
  struct ax_package_info* package = 0;
  ax_status package_status = AX_E_UNAVAILABLE;
  if ((app || runtime) && !(info.attributes & AX_PATH_DIRECTORY) &&
      s->api->storage->size >= AX_STORAGE_DESCRIPTION_BYTES && s->api->storage->describe) {
    package = allocate(s, sizeof(*package));
    if (package) {
      zero(package, sizeof(*package));
      package->size = sizeof(*package);
      busy(s, tr(s, AXS_CHECKING_FILE), path);
      package_status = s->api->storage->describe(s->api->context, path, package);
    }
  }
  for (;;) {
    if (!clear(s))
      break;
    title(s, tr(s, AXS_FILE_DETAILS));
    char line[256];
    fill(s, 0, 15, 256, 13, AX_LCD_LIGHT);
    shorten(line, leaf_name(path), sizeof(line) - 1u, 0);
    text(s, 4, 16, line, 7);
    if (package && package->name[0]) {
      shorten(line, package->name, sizeof(line) - 1u, 0);
      text(s, 26, 29, line, 7);
    }
    if (package)
      metadata_icon(s, package, 4, 26, 16, 7);
    number(append(line, tr(s, AXS_BYTES)), info.bytes);
    text(s, 4, 43, line, 7);
    text(s, 150, 43,
         info.attributes & AX_PATH_DIRECTORY   ? tr(s, AXS_DIRECTORY)
         : info.attributes & AX_PATH_READ_ONLY ? tr(s, AXS_READ_ONLY)
                                               : tr(s, AXS_FILE),
         7);
    char* p = number(append(line, tr(s, AXS_MODIFIED)), 1980u + (info.modified_date >> 9));
    p = two_digits(append(p, "-"), (info.modified_date >> 5) & 15u);
    p = two_digits(append(p, "-"), info.modified_date & 31u);
    p = two_digits(append(p, " "), info.modified_time >> 11);
    two_digits(append(p, ":"), (info.modified_time >> 5) & 63u);
    text(s, 4, 58, info.modified_date ? line : tr(s, AXS_MODIFIED_DATE_UNAVAILABLE), 7);
    if (package) {
      version_text(append(line, tr(s, AXS_VERSION)), package->package.version, 0);
      text(s, 4, 74, line, 7);
      text(s, 4, 92,
           package_status ? error_text(s, package_status) : tr(s, AXS_VALIDATED_FOR_THIS_RUNTIME),
           7);
    } else {
      text_tail(s, 4, 80, 248, path, 7);
    }
    const char* labels[6] = {app       ? tr(s, AXS_RUN)
                             : runtime ? tr(s, AXS_UPDATE)
                                       : tr(s, AXS_VIEW),
                             package ? tr(s, AXS_NEEDS) : "",
                             "",
                             "",
                             "",
                             tr(s, AXS_BACK)};
    softkeys(s, labels);
    ax_u32 k = key(s);
    if (k == AX_KEY_F6 || k == AX_KEY_ON_C)
      break;
    if (k == AX_KEY_F2 && package)
      requirements(s, package);
    if (k == AX_KEY_F1 && !(info.attributes & AX_PATH_DIRECTORY)) {
      if (app)
        run_application(s, path);
      else if (runtime)
        update_runtime(s, path);
      else
        preview(s, path);
      break;
    }
  }
  release(s, package);
}
static void open_selected(struct shell* s, int mode) {
  if (!s->rows)
    return;
  struct ax_directory_entry* entry = &s->entries[s->selected];
  char* path = join(s, s->path, entry->name);
  if (!path) {
    message(s, tr(s, AXS_OPEN), tr(s, AXS_PATH_ALLOCATION_FAILED), AX_E_RESOURCE);
    return;
  }
  if (mode == 1)
    details(s, path);
  else if (entry->info.attributes & AX_PATH_DIRECTORY) {
    change_path(s, path, 0);
    return;
  } else if (mode == 2)
    preview(s, path);
  else if (type_is(entry->name, "AXF"))
    run_application(s, path);
  else if (type_is(entry->name, "AXRT")) {
    update_runtime(s, path);
    refresh(s, 1, 0);
  } else
    preview(s, path);
  release(s, path);
}
/* Hierarchical directory picker: the displayed ASPEX:/ breadcrumb is the
 * current branch; OPEN expands it, UP collapses it, ROOT selects its root.
 * It shares the bounded paging algorithm, so no full recursive tree exists. */
static void directory_tree(struct shell* s) {
  char* saved = duplicate(s, s->path);
  if (!saved) {
    message(s, tr(s, AXS_DIRECTORY_TREE), tr(s, AXS_CANNOT_SAVE_CURRENT_DIRECTORY), AX_E_RESOURCE);
    return;
  }
  clear_marks(s);
  refresh(s, 0, 1);
  for (;;) {
    draw(s, 1);
    ax_u32 k = key(s);
    if (k == AX_KEY_ON_C) {
      change_path(s, saved, 0);
      return;
    }
    if (k == AX_KEY_F6 || k == KEY_ENTER)
      break;
    if (k == AX_KEY_F2 || k == AX_KEY_LEFT)
      parent_directory(s, 1);
    else if (k == AX_KEY_F3)
      change_path(s, duplicate(s, "/"), 1);
    else if (k == AX_KEY_F4)
      page(s, 0, 1);
    else if (k == AX_KEY_F5)
      page(s, 1, 1);
    else if ((k == AX_KEY_F1 || k == AX_KEY_RIGHT) && s->rows)
      change_path(s, join(s, s->path, s->entries[s->selected].name), 1);
    else
      navigate(s, k, 1);
  }
  release(s, saved);
  refresh(s, 0, 0);
}
static void sort_directory(struct shell* s) {
  const char* const items[] = {tr(s, AXS_NAME_A_Z), tr(s, AXS_FILE_TYPE),
                               tr(s, AXS_SIZE_SMALL_TO_LARGE), tr(s, AXS_NEWEST_FIRST)};
  int selected = choice(s, tr(s, AXS_SORT_DIRECTORIES_FIRST), items, 4);
  if (selected >= 0) {
    s->sort = (ax_u32)selected;
    s->preferences.sort = s->sort;
    s->selected = 0;
    refresh(s, 0, 0);
  }
}
static void load_settings(struct shell* s) {
  s->settings_status = ax_shell_settings_load(s->api, &s->settings);
  s->preferences = s->settings.values;
  s->sort = s->preferences.sort;
  original_language(s);
}
static const char* settings_error(struct shell* s, ax_status status) {
  if (status == AX_E_ABI)
    return tr(s, AXS_UNSUPPORTED_SETTINGS_VERSION);
  if (status == AX_E_BUSY || (status == AX_E_DIRTY && s->settings.blocked))
    return tr(s, AXS_SETTINGS_CONFLICT_REOPEN_PAGE);
  return tr(s, AXS_SETTINGS_NOT_SAVED);
}
static void settings_page(struct shell* s) {
  struct ax_shell_preferences previous = s->preferences;
  s->notice[0] = 0;
  invalidate_capacity(s);
  /* Opening/reloading is read-only. Save alone creates the settings path. */
  load_settings(s);
  ax_u32 selected = 0;
  for (;;) {
    if (!clear(s))
      break;
    title(s, tr(s, AXS_SETTINGS));
    const char* const languages[] = {tr(s, AXS_FOLLOW_ORIGINAL_OS), tr(s, AXS_ENGLISH),
                                     tr(s, AXS_SIMPLIFIED_CHINESE)};
    const char* const statuses[] = {tr(s, AXS_FREE_CAPACITY),
                                    tr(s, AXS_FREE_PERCENTAGE),
                                    tr(s, AXS_AVAILABLE_TOTAL),
                                    tr(s, AXS_TWO_VOLUME_BARS),
                                    tr(s, AXS_HIDDEN),
                                    tr(s, AXS_BATTERY),
                                    tr(s, AXS_CPU),
                                    tr(s, AXS_CLOCK)};
    const char* const sorts[] = {tr(s, AXS_NAME_A_Z), tr(s, AXS_FILE_TYPE),
                                 tr(s, AXS_SIZE_SMALL_TO_LARGE), tr(s, AXS_NEWEST_FIRST)};
    const char* const names[] = {tr(s, AXS_LANGUAGE), tr(s, AXS_STATUS_BAR), tr(s, AXS_SORT_ORDER)};
    const char* const values[] = {languages[s->preferences.language],
                                  statuses[s->preferences.status], sorts[s->preferences.sort]};
    fill(s, 0, 15, 256, 12, AX_LCD_LIGHT);
    fill(s, 0, 63, 256, 12, AX_LCD_LIGHT);
    text(s, 5, 15, tr(s, AXS_APPEARANCE), AX_LCD_BLACK);
    text(s, 5, 63, tr(s, AXS_FILES_CATEGORY), AX_LCD_BLACK);
    const ax_i32 rows[] = {29, 45, 77};
    for (ax_u32 i = 0; i < 3u; ++i) {
      ax_i32 y = rows[i];
      if (i == selected)
        fill(s, 1, y - 1, 254, 14, AX_LCD_DARK);
      ax_u32 shade = i == selected ? 0u : 7u;
      text_box(s, 5, y, 89, 14, names[i], shade);
      text_box(s, 98, y, 143, 14, values[i], shade);
      text_box(s, 246, y, 8, 14, ">", shade);
    }
    if (selected == 1 && s->preferences.status >= AX_SHELL_STATUS_BATTERY) {
      struct ax_shell_telemetry data;
      char line[64];
      read_telemetry(s, &data);
      telemetry_text(s, line, &data);
      text(s, 5, 98, line, AX_LCD_DARK);
    } else if (s->preferences.language != s->settings.values.language ||
               s->preferences.status != s->settings.values.status ||
               s->preferences.sort != s->settings.values.sort)
      text(s, 5, 98, tr(s, AXS_UNSAVED_CHANGES), AX_LCD_DARK);
    else if (selected == 2)
      text(s, 5, 98, tr(s, AXS_FOLDERS_FIRST), AX_LCD_DARK);
    const char* const labels[] = {tr(s, AXS_CHANGE), tr(s, AXS_REVERT), "", "",
                                  tr(s, AXS_SAVE),   tr(s, AXS_BACK)};
    softkeys(s, labels);
    ax_u32 k = key(s);
    if (k == AX_KEY_ON_C || k == AX_KEY_F6)
      break;
    if (k == AX_KEY_UP && selected)
      --selected;
    if (k == AX_KEY_DOWN && selected < 2u)
      ++selected;
    if (k == AX_KEY_F2) {
      load_settings(s);
      invalidate_capacity(s);
    }
    if (k == AX_KEY_F1 || k == KEY_ENTER || k == AX_KEY_RIGHT) {
      const char* const* items = selected == 0 ? languages : selected == 1 ? statuses : sorts;
      ax_u32 current = selected == 0   ? s->preferences.language
                       : selected == 1 ? s->preferences.status
                                       : s->preferences.sort;
      int value = choice_at(s, names[selected], items,
                            selected == 0   ? 3u
                            : selected == 1 ? 8u
                                            : 4u,
                            current);
      if (value >= 0) {
        if (!selected) {
          s->preferences.language = (ax_u32)value;
          resolve_language(s);
          if (!s->text_service &&
              ax_shell_resolve_language(s->preferences.language, s->stock_language_status,
                                        s->stock_language) == AX_SHELL_LANGUAGE_CHINESE)
            message(s, tr(s, AXS_LANGUAGE), tr(s, AXS_CHINESE_FONT_UNAVAILABLE), AX_E_UNAVAILABLE);
        } else if (selected == 1)
          s->preferences.status = (ax_u32)value;
        else
          s->preferences.sort = (ax_u32)value;
      }
    }
    if (k == AX_KEY_F5) {
      ax_status status = ax_shell_settings_save(s->api, &s->settings, &s->preferences);
      invalidate_capacity(s);
      if (status) {
        notice(s, settings_error(s, status));
        message(s, tr(s, AXS_SETTINGS), settings_error(s, status), status);
      } else {
        s->sort = s->preferences.sort;
        s->settings_status = AX_OK;
        notice(s, tr(s, AXS_SETTINGS_SAVED));
        refresh(s, 0, 0);
        return;
      }
    }
  }
  s->preferences = previous;
  s->sort = previous.sort;
  resolve_language(s);
  refresh(s, 0, 0);
}
static ax_u32 disk_size_choice(struct shell* s, int grow) {
  const char* const sizes[] = {tr(s, AXS_32_MIB_DEFAULT), tr(s, AXS_16_MIB), tr(s, AXS_64_MIB),
                               tr(s, AXS_CUSTOM_SIZE_IN_MIB)};
  char heading[128];
  append(heading, grow ? tr(s, AXS_GROW_DISK_TO) : tr(s, AXS_CREATE_DISK_SIZE));
  capacity(s, 1);
  if (!s->original_space_status)
    size_text(append(heading, grow ? tr(s, AXS_GROW_OS_FREE) : tr(s, AXS_CREATE_OS_FREE)),
              s->original_space.free_bytes);
  int selected = choice(s, heading, sizes, 4);
  if (selected < 0)
    return 0;
  if (selected < 3)
    return selected == 1   ? DEFAULT_SECTORS / 2u
           : selected == 2 ? DEFAULT_SECTORS * 2u
                           : DEFAULT_SECTORS;
  char* value = input_name(s, tr(s, AXS_DISK_SIZE_IN_MIB), "32");
  if (!value)
    return 0;
  ax_u32 mib = 0;
  int valid = 1;
  for (const char* p = value; *p; ++p) {
    if (*p < '0' || *p > '9' || mib > 204u || (mib == 204u && *p > '7')) {
      valid = 0;
      break;
    }
    mib = mib * 10u + (ax_u32)(*p - '0');
  }
  release(s, value);
  if (!valid || !mib) {
    message(s, tr(s, AXS_INVALID_DISK_SIZE), tr(s, AXS_ENTER_A_POSITIVE_WHOLE_NUMBER), AX_E_RANGE);
    return 0;
  }
  return mib * 2048u;
}
static void storage_row(struct shell*, ax_i32, enum ax_shell_string_id, int, ax_u32, int);
static ax_status confirm_storage_plan(struct shell* s, ax_u32 sectors, int grow) {
  struct ax_shell_storage_plan plan = {.size = sizeof(plan), .requested_sectors = sectors};
  ax_status status = AX_E_UNAVAILABLE;
  if (s->ops &&
      s->ops->size >=
          __builtin_offsetof(struct ax_shell_ops, storage_plan) + sizeof(s->ops->storage_plan) &&
      s->ops->storage_plan)
    status = s->ops->storage_plan(s->ops->context, sectors, grow, &plan);
  if (status == AX_E_UNAVAILABLE)
    plan.known = 0;
  else if (status)
    return status;
  else if (plan.size != sizeof(plan) || plan.requested_sectors != sectors)
    return AX_E_TYPE;
  if ((plan.known & (AX_SHELL_PLAN_FREE_AFTER | AX_SHELL_PLAN_RESERVE)) ==
          (AX_SHELL_PLAN_FREE_AFTER | AX_SHELL_PLAN_RESERVE) &&
      plan.original_free_after < plan.reserve_bytes)
    return AX_E_NO_SPACE;
  if (!clear(s))
    return AX_E_UNAVAILABLE;
  title(s, tr(s, grow ? AXS_GROW_ASPEX_DISK_QUESTION : AXS_CREATE_ASPEX_DISK_QUESTION));
  char line[32];
  append(number(line, sectors / 2048u), " MiB");
  text(s, 5, 18, tr(s, AXS_CAPACITY), 7);
  ax_u32 width = text_width(s, line);
  text_box(s, 250 - (ax_i32)width, 18, width, 12, line, 7);
  const enum ax_shell_string_id names[] = {AXS_DEVICE_FOOTPRINT, AXS_ADDITIONAL_SPACE,
                                           AXS_DEVICE_FREE_AFTER, AXS_PROTECTED_RESERVE};
  const ax_u32 amounts[] = {plan.allocated_bytes, plan.additional_bytes, plan.original_free_after,
                            plan.reserve_bytes};
  for (ax_u32 i = 0; i < 4u; ++i) {
    if (plan.known & (1u << i))
      append(number(line, amounts[i] / 1024u), " KiB");
    else
      append(line, "--");
    ax_i32 y = 34 + (ax_i32)i * 16;
    width = text_width(s, line);
    text_box(s, i == 3u ? 15 : 5, y, 164, 12, tr(s, names[i]),
             i == 3u ? AX_LCD_DARK : AX_LCD_BLACK);
    text_box(s, 250 - (ax_i32)width, y, width, 12, line, 7);
  }
  text(s, 5, 100,
       tr(s, grow ? AXS_EXISTING_FILES_WILL_BE_RETAINED : AXS_NEW_FILESYSTEM_FOR_APPS_AND_DATA),
       AX_LCD_DARK);
  const char* const labels[6] = {tr(s, AXS_YES), "", "", "", "", tr(s, AXS_CANCEL)};
  softkeys(s, labels);
  for (;;) {
    ax_u32 k = key(s);
    if (k == AX_KEY_F1 || k == KEY_ENTER)
      return AX_OK;
    if (k == AX_KEY_F6 || k == AX_KEY_ON_C)
      return AX_E_CANCELLED;
  }
}
/* Presentation code and strings live with the Shell, and disappear before an
 * AXF runs. USB owns only the borrowed synchronous callback during this call. */
static void storage_draw(void* context, const struct ax_storage_view* view) {
  struct shell* s = context;
  if (!view || view->size < sizeof(*view) || view->phase > AX_STORAGE_VIEW_CREATE)
    return;
  int full = (view->flags & AX_STORAGE_VIEW_FULL) || view->phase != AX_STORAGE_VIEW_USB;
  if (full) {
    if (!clear(s))
      return;
    title(s, tr(s, view->phase == AX_STORAGE_VIEW_CREATE ? AXS_CREATING_ASPEX_DISK
                                                         : AXS_USB_TRANSFER));
    int confirmation = view->phase == AX_STORAGE_VIEW_CONFIRM;
    const char* labels[6] = {confirmation ? tr(s, AXS_USB_RESUME) : "",
                             "",
                             "",
                             "",
                             "",
                             confirmation                         ? tr(s, AXS_USB_STOP)
                             : view->phase == AX_STORAGE_VIEW_USB ? tr(s, AXS_EXIT)
                                                                  : ""};
    softkeys(s, labels);
  }
  if (view->phase == AX_STORAGE_VIEW_USB) {
    if (full) {
      text_box(s, 12, 28, 232, 14,
               tr(s, view->flags & AX_STORAGE_VIEW_CONNECTED ? AXS_USB_CONNECTED
                                                             : AXS_USB_CONNECT_CABLE),
               AX_LCD_BLACK);
      text_box(s, 12, 46, 232, 14,
               tr(s, view->flags & AX_STORAGE_VIEW_ERROR   ? AXS_USB_TRANSFER_ERROR
                     : view->flags & AX_STORAGE_VIEW_DIRTY ? AXS_USB_REPAIR_COMPUTER
                                                           : AXS_USB_EJECT_COMPUTER),
               AX_LCD_DARK);
      text_box(s, 12, 68, 112, 14, tr(s, AXS_USB_READ_KIB), AX_LCD_DARK);
      text_box(s, 140, 68, 104, 14, tr(s, AXS_USB_WRITTEN_KIB), AX_LCD_DARK);
    }
    char value[11];
    if (full || (view->flags & AX_STORAGE_VIEW_READ)) {
      fill(s, 12, 86, 112, 14, AX_LCD_WHITE);
      number(value, view->read_kib);
      text_box(s, 12, 86, 112, 14, value, AX_LCD_BLACK);
    }
    if (full || (view->flags & AX_STORAGE_VIEW_WRITTEN)) {
      fill(s, 140, 86, 104, 14, AX_LCD_WHITE);
      number(value, view->written_kib);
      text_box(s, 140, 86, 104, 14, value, AX_LCD_BLACK);
    }
  } else if (view->phase == AX_STORAGE_VIEW_CONFIRM) {
    text_box(s, 12, 28, 232, 14,
             tr(s, view->flags & AX_STORAGE_VIEW_DISCONNECTED ? AXS_USB_DISCONNECTED
                                                              : AXS_USB_STOP_WITHOUT_EJECT),
             AX_LCD_BLACK);
    text_box(s, 12, 51, 232, 14, tr(s, AXS_USB_UNFINISHED_LOST), AX_LCD_BLACK);
    text_box(s, 12, 69, 232, 14, tr(s, AXS_USB_CHECK_REQUIRED), AX_LCD_DARK);
  } else {
    text_box(
        s, 12, 32, 232, 14,
        tr(s, view->phase == AX_STORAGE_VIEW_CREATE ? AXS_CREATING_ASPEX_DISK : AXS_USB_FINISHING),
        AX_LCD_BLACK);
    text_box(s, 12, 52, 232, 14, tr(s, AXS_PLEASE_KEEP_THE_CALCULATOR_ON), AX_LCD_DARK);
    if (view->phase == AX_STORAGE_VIEW_CREATE) {
      char value[16];
      append(number(value, view->read_kib), " KiB");
      text_box(s, 12, 76, 112, 14, tr(s, AXS_CAPACITY), AX_LCD_DARK);
      text_box(s, 140, 76, 104, 14, value, AX_LCD_BLACK);
    }
  }
  present(s);
}
static ax_status storage_session(struct shell* s, ax_u32 sectors) {
  /* The cold maintenance image is checked before it can publish USB callbacks.
   * Retire the old menu immediately; only the active session may invite a cable
   * connection. No exit key is offered during this synchronous preparation. */
  if (!sectors)
    busy(s, tr(s, AXS_USB_TRANSFER), tr(s, AXS_USB_PREPARING));
  if (s->ops &&
      s->ops->size >= __builtin_offsetof(struct ax_shell_ops, storage_session) +
                          sizeof(s->ops->storage_session) &&
      s->ops->storage_session) {
    const struct ax_storage_presenter presenter = {sizeof(presenter), s, storage_draw};
    return s->ops->storage_session(s->ops->context, sectors, &presenter);
  }
  return sectors ? s->api->storage->create(s->api->context, sectors)
                 : s->api->storage->transfer(s->api->context);
}
static ax_status create_volume(struct shell* s) {
  ax_u32 sectors = disk_size_choice(s, 0);
  if (!sectors)
    return AX_MIGRATION_NEEDS_VOLUME;
  char description[128];
  append(number(append(description, tr(s, AXS_CAPACITY)), sectors / 2048u), " MiB");
  ax_status status = confirm_storage_plan(s, sectors, 0);
  if (status)
    return status == AX_E_CANCELLED ? AX_MIGRATION_NEEDS_VOLUME : status;
  busy(s, tr(s, AXS_CREATING_ASPEX_DISK), description);
  invalidate_capacity(s);
  return storage_session(s, sectors);
}
static void read_storage_usage(struct shell* s) {
  zero(&s->usage, sizeof(s->usage));
  s->usage.size = sizeof(s->usage);
  if (!s->ops ||
      s->ops->size <
          __builtin_offsetof(struct ax_shell_ops, storage_usage) + sizeof(s->ops->storage_usage) ||
      !s->ops->storage_usage || s->ops->storage_usage(s->ops->context, &s->usage) ||
      s->usage.size != sizeof(s->usage)) {
    s->usage.known = 0;
    return;
  }
  if (!s->original_space_status) {
    ax_u32 left = s->original_space.total_bytes - s->original_space.free_bytes;
    const ax_u32 amounts[] = {s->usage.active_bytes, s->usage.backup_bytes, s->usage.other_bytes};
    int valid = 1;
    for (ax_u32 i = 0; i < 3u; ++i)
      if (s->usage.known & (1u << i)) {
        if (amounts[i] > left)
          valid = 0;
        else
          left -= amounts[i];
      }
    if (!valid || ((s->usage.known & 7u) == 7u && left))
      s->usage.known &= ~7u;
    if (s->usage.reserve_bytes > s->original_space.free_bytes)
      s->usage.known &= ~AX_SHELL_USAGE_RESERVE;
  }
}
static void storage_row(struct shell* s, ax_i32 y, enum ax_shell_string_id label, int known,
                        ax_u32 value, int nested) {
  char line[32];
  if (known)
    size_text(line, value);
  else
    append(line, "--");
  ax_i32 x = nested == 1 ? 25 : nested == 2 ? 15 : 5;
  text_box(s, x, y, 181u - (ax_u32)x, 12, tr(s, label), nested == 1 ? AX_LCD_DARK : AX_LCD_BLACK);
  ax_u32 width = text_width(s, line);
  text_box(s, 250 - (ax_i32)width, y, width, 12, line, 7);
}
static void storage_bar(struct shell* s, ax_u32 free, ax_u32 total, int known) {
  fill(s, 5, 32, 246, 8, AX_LCD_DARK);
  fill(s, 6, 33, 244, 6, 0);
  if (known && total) {
    ax_u32 width = capacity_ratio(total - free, total, 242);
    if (width)
      fill(s, 7, 34, (ax_i32)width, 4, AX_LCD_DARK);
  } else
    text_box(s, 121, 30, 16, 12, "--", AX_LCD_DARK);
}
static int storage_segments(struct shell* s) {
  if (s->original_space_status || !s->original_space.total_bytes || (s->usage.known & 7u) != 7u)
    return 0;
  const ax_u32 amounts[] = {s->usage.active_bytes, s->usage.backup_bytes, s->usage.other_bytes};
  const ax_u32 shades[] = {AX_LCD_BLACK, AX_LCD_DARK, AX_LCD_LIGHT};
  ax_u32 total = s->original_space.total_bytes, remaining = total, cumulative = 0, previous = 0;
  for (ax_u32 i = 0; i < 3u; ++i) {
    if (amounts[i] > remaining)
      return 0;
    remaining -= amounts[i];
  }
  if (remaining != s->original_space.free_bytes)
    return 0;
  for (ax_u32 i = 0; i < 3u; ++i) {
    cumulative += amounts[i];
    ax_u32 edge = capacity_ratio(cumulative, total, 242);
    if (edge > previous)
      fill(s, 7 + (ax_i32)previous, 34, (ax_i32)(edge - previous), 4, shades[i]);
    fill(s, 5, 47 + (ax_i32)i * 14, 6, 6, shades[i]);
    previous = edge;
  }
  fill(s, 5, 89, 6, 6, AX_LCD_DARK);
  fill(s, 6, 90, 4, 4, 0);
  return 1;
}
static void disk_information_frame(struct shell* s, int original) {
  if (!clear(s))
    return;
  title(s, original ? tr(s, AXS_ORIGINAL_VOLUME) : tr(s, AXS_ASPEX_CONTAINER));
  text_box(s, 232, s->text_service ? 0 : 2, 22, 12, original ? "2/2" : "1/2", 0);
  int total_known = original ? !s->original_space_status && s->original_space.total_bytes
                             : !s->disk_status && s->disk.sectors;
  int free_known =
      original ? total_known : total_known && s->disk.free_sectors != AX_STORAGE_UNKNOWN_FREE;
  ax_u32 total = original ? s->original_space.total_bytes : s->disk.sectors;
  ax_u32 free = original ? s->original_space.free_bytes : s->disk.free_sectors;
  ax_u32 used = !free_known ? 0
                : original  ? s->original_space.total_bytes - s->original_space.free_bytes
                            : s->disk.sectors - s->disk.free_sectors;
  char line[128], amount[24];
  char* p = append(line, tr(s, AXS_USED));
  p = append(p, " ");
  if (free_known) {
    if (original)
      size_text(amount, used);
    else
      sector_size(amount, used);
  } else
    append(amount, "--");
  p = append(p, amount);
  p = append(p, " / ");
  if (total_known) {
    if (original)
      size_text(amount, total);
    else
      sector_size(amount, total);
  } else
    append(amount, "--");
  append(p, amount);
  text_box(s, 5, 17, 200, 12, line, 7);
  if (free_known) {
    append(number(amount, capacity_ratio(used, total, 100)), "%");
    ax_u32 width = text_width(s, amount);
    text_box(s, 250 - (ax_i32)width, 17, width, 12, amount, AX_LCD_DARK);
  }
  storage_bar(s, free, total, free_known);
  if (original) {
    storage_row(s, 44, AXS_ASPEX_CONTAINER, s->usage.known & AX_SHELL_USAGE_ACTIVE,
                s->usage.active_bytes, 2);
    storage_row(s, 58, AXS_OLD_BACKUPS, s->usage.known & AX_SHELL_USAGE_BACKUPS,
                s->usage.backup_bytes, 2);
    storage_row(s, 72, AXS_OTHER_DATA, s->usage.known & AX_SHELL_USAGE_OTHER, s->usage.other_bytes,
                2);
    storage_row(s, 86, AXS_FREE_WITH_RESERVE, free_known, free, 2);
    storage_row(s, 100, AXS_PROTECTED_RESERVE, s->usage.known & AX_SHELL_USAGE_RESERVE,
                s->usage.reserve_bytes, 1);
    (void)storage_segments(s);
  } else {
    /* Values inside the container are a nested view. They are never added to
     * original-volume occupancy, where the whole backing file is counted. */
    p = append(line, tr(s, AXS_FREE_PREFIX));
    if (free_known)
      sector_size(p, free);
    else
      append(p, "--");
    text(s, 5, 48, line, 7);
    text(s, 5, 68,
         s->disk_status  ? error_text(s, s->disk_status)
         : s->disk.dirty ? tr(s, AXS_REPAIR_DISK_ON_COMPUTER)
                         : tr(s, AXS_FILESYSTEM_CLEAN),
         7);
    if (!s->disk_status && s->disk.host_owned)
      text(s, 5, 84, tr(s, AXS_USB_COMPUTER_OWNS_DISK), AX_LCD_DARK);
    text(s, 5, 101, tr(s, AXS_PART_OF_ORIGINAL), AX_LCD_DARK);
  }
  const char* const labels[6] = {tr(s, AXS_PREV), tr(s, AXS_NEXT), "", "", "", tr(s, AXS_BACK)};
  softkeys(s, labels);
}
static void disk_information(struct shell* s) {
  invalidate_capacity(s);
  capacity(s, 1);
  read_storage_usage(s);
  int original = 0;
  for (;;) {
    disk_information_frame(s, original);
    if (!s->screen)
      return;
    ax_u32 k = key(s);
    if (k == AX_KEY_F6 || k == AX_KEY_ON_C || k == KEY_ENTER)
      return;
    if (k == AX_KEY_F1 || k == AX_KEY_LEFT)
      original = 0;
    if (k == AX_KEY_F2 || k == AX_KEY_RIGHT)
      original = 1;
  }
}
static void disk_menu(struct shell* s) {
  invalidate_pages(s);
  const char* items[5] = {tr(s, AXS_USB_TRANSFER), tr(s, AXS_DISK_INFORMATION),
                          tr(s, AXS_CREATE_ASPEX_DISK), 0, 0};
  int has_capacity = s->api->storage->size >= AX_STORAGE_CAPACITY_BYTES;
  int grow_choice = -1, migration_choice = -1;
  ax_u32 count = 3;
  if (has_capacity && s->api->storage->resize) {
    grow_choice = (int)count;
    items[count++] = tr(s, AXS_GROW_ASPEX_DISK);
  }
  if (s->ops && s->ops->migrate) {
    migration_choice = (int)count;
    items[count++] = tr(s, AXS_RETRY_DATA_MIGRATION);
  }
  int selected = choice(s, tr(s, AXS_ASPEX_DISK), items, count);
  ax_status status;
  if (selected == 0) {
    status = storage_session(s, 0);
    invalidate_capacity(s);
    original_language(s);
    s->screen = s->api->managed_surface(s->api->context);
    if (status)
      message(s, tr(s, AXS_USB_TRANSFER), tr(s, AXS_TRANSFER_ENDED), status);
    clear_marks(s);
    refresh(s, 1, 0);
  } else if (selected == 1) {
    disk_information(s);
  } else if (selected >= 0 && selected == migration_choice) {
    migrate_data(s, 1);
    refresh(s, 1, 0);
  } else if (selected == 2 || (selected >= 0 && selected == grow_choice)) {
    int growing = selected == grow_choice;
    if (!growing) {
      invalidate_capacity(s);
      capacity(s, 0);
      status = s->disk_status;
      if (!status) {
        message(s, tr(s, AXS_ASPEX_DISK_ALREADY_EXISTS), tr(s, AXS_USE_GROW_TO_INCREASE_CAPACITY),
                AX_E_EXISTS);
        return;
      }
      if (status != AX_E_NOT_FOUND ||
          (s->ops && s->ops->migrate && s->migration_status != AX_MIGRATION_NEEDS_VOLUME)) {
        message(s, tr(s, AXS_DISK_RECOVERY_REQUIRED), tr(s, AXS_RETRY_DATA_MIGRATION_FIRST),
                status);
        return;
      }
      status = create_volume(s);
      if (status == AX_MIGRATION_NEEDS_VOLUME)
        return;
    } else {
      ax_u32 sectors = disk_size_choice(s, 1);
      if (!sectors)
        return;
      char description[128];
      append(number(append(description, tr(s, AXS_CAPACITY)), sectors / 2048u), " MiB");
      status = confirm_storage_plan(s, sectors, 1);
      if (status) {
        if (status != AX_E_CANCELLED)
          message(s, tr(s, AXS_GROW_DISK), error_text(s, status), status);
        return;
      }
      busy(s, tr(s, AXS_GROWING_ASPEX_DISK), description);
      invalidate_capacity(s);
      status = s->api->storage->resize(s->api->context, sectors);
    }
    if (status)
      message(s, growing ? tr(s, AXS_GROW_DISK) : tr(s, AXS_CREATE_DISK), tr(s, AXS_ASPEX_DISK),
              status);
    else {
      notice(s, growing ? tr(s, AXS_DISK_GROWN_FILES_RETAINED) : tr(s, AXS_ASPEX_DISK_READY));
      if (selected == 2)
        change_path(s, duplicate(s, "/Apps"), 0);
      migrate_data(s, 0);
    }
    refresh(s, growing, 0);
  }
}
static void context_menu(struct shell* s) {
  const char* const items[] = {tr(s, AXS_OPEN_RUN_UPDATE),
                               tr(s, AXS_FILE_DETAILS),
                               tr(s, AXS_TEXT_PREVIEW),
                               tr(s, AXS_COPY),
                               tr(s, AXS_MOVE),
                               tr(s, AXS_PASTE),
                               tr(s, AXS_RENAME),
                               tr(s, AXS_DELETE),
                               tr(s, AXS_NEW_DIRECTORY),
                               tr(s, AXS_MARK_ALL),
                               tr(s, AXS_CLEAR_MARKS),
                               tr(s, AXS_DIRECTORY_TREE),
                               tr(s, AXS_SORT),
                               tr(s, AXS_ASPEX_DISK),
                               tr(s, AXS_SETTINGS),
                               tr(s, AXS_REFRESH),
                               tr(s, AXS_EXIT)};
  int selected = choice(s, tr(s, AXS_FILE_MENU), items, sizeof(items) / sizeof(items[0]));
  switch (selected) {
  case 0:
    open_selected(s, 0);
    break;
  case 1:
    open_selected(s, 1);
    break;
  case 2:
    open_selected(s, 2);
    break;
  case 3:
  case 4:
    capture(s, selected == 4);
    break;
  case 5:
    paste(s);
    break;
  case 6:
    rename_entry(s);
    break;
  case 7:
    delete_entries(s);
    break;
  case 8:
    create_directory(s);
    break;
  case 9:
    mark_all(s);
    break;
  case 10:
    clear_marks(s);
    break;
  case 11:
    directory_tree(s);
    break;
  case 12:
    sort_directory(s);
    break;
  case 13:
    disk_menu(s);
    break;
  case 14:
    settings_page(s);
    break;
  case 15:
    invalidate_capacity(s);
    original_language(s);
    refresh(s, 1, 0);
    break;
  case 16:
    s->exiting = 1;
    break;
  default:
    break;
  }
}
ax_status ax_shell_run(const struct ax_api* api, const struct ax_shell_ops* ops) {
  if (!api || api->major != AX_ABI_MAJOR || api->size < AX_API_V1_6_BYTES || !api->paths ||
      !api->storage || !api->mem_alloc || !api->mem_free || !api->managed_surface ||
      !api->managed_redraw || !api->key_wait || !api->line || !api->pixel || !api->file_read ||
      !api->file_write || !api->file_close || !api->file_seek || !api->file_size ||
      !api->storage->status || !api->storage->create || !api->storage->transfer ||
      !api->storage->inspect || !api->storage->install ||
      (ops && ops->size < __builtin_offsetof(struct ax_shell_ops, preview)))
    return AX_E_ABI;
  struct shell* s = api->mem_alloc(api->context, sizeof(*s));
  if (!s)
    return AX_E_RESOURCE;
  zero(s, sizeof(*s));
  s->api = api;
  s->ops = ops;
  ax_shell_settings_defaults(&s->settings);
  s->preferences = s->settings.values;
  presentation(s);
  s->path = duplicate(s, "/Apps");
  if (!s->path) {
    release(s, s);
    return AX_E_RESOURCE;
  }
  int resumed = ops &&
                ops->size >= __builtin_offsetof(struct ax_shell_ops, launch_result) +
                                 sizeof(ops->launch_result) &&
                (ops->resume || ops->resume_bytes);
  ax_status status = AX_OK;
  if (resumed) {
    load_settings(s);
    status = restore_snapshot(s, ops->resume, ops->resume_bytes);
    if (status)
      goto finish;
    application_returned(s, ops->launch_status, ops->launch_result);
  } else {
    migrate_data(s, 0);
    load_settings(s);
  }
  if (s->settings_status && !s->notice[0])
    notice(s, s->settings_status == AX_E_ABI ? tr(s, AXS_UNSUPPORTED_SETTINGS_VERSION)
              : s->settings.valid_slots      ? tr(s, AXS_SETTINGS_READ_FAILED)
                                             : tr(s, AXS_DEFAULT_SETTINGS_IN_USE));
  if (!s->notice[0] && !s->text_service &&
      ax_shell_resolve_language(s->preferences.language, s->stock_language_status,
                                s->stock_language) == AX_SHELL_LANGUAGE_CHINESE)
    notice(s, tr(s, AXS_CHINESE_FONT_UNAVAILABLE));
  if (!resumed)
    refresh(s, 0, 0);
  if (s->directory_status == AX_E_NOT_FOUND && !s->disk_status)
    change_path(s, duplicate(s, "/"), 0);
  while (!s->maintenance && !s->exiting) {
    draw(s, 0);
    if (s->text_status) {
      status = s->text_status;
      break;
    }
    if (!s->screen) {
      status = AX_E_UNAVAILABLE;
      break;
    }
    ax_u32 k = key(s);
    s->notice[0] = 0;
    if (k == AX_KEY_ON_C)
      break;
    if (k == AX_KEY_F6 || k == KEY_SHIFT) {
      s->menu = (s->menu + 1u) % 3u;
      continue;
    }
    if (k == AX_KEY_LEFT) {
      parent_directory(s, 0);
      continue;
    }
    if (k == AX_KEY_RIGHT || k == KEY_ENTER) {
      open_selected(s, 0);
      continue;
    }
    if (k == KEY_ALPHA) {
      mark(s);
      continue;
    }
    if (k == KEY_DELETE) {
      delete_entries(s);
      continue;
    }
    if (k > AX_KEY_F5) {
      navigate(s, k, 0);
      continue;
    }
    if (!s->menu) {
      if (k == AX_KEY_F1) {
        if (s->disk_status == AX_E_NOT_FOUND)
          disk_menu(s);
        else
          open_selected(s, 0);
      } else if (k == AX_KEY_F2)
        mark(s);
      else if (k == AX_KEY_F3 || k == AX_KEY_F4)
        capture(s, k == AX_KEY_F4);
      else if (k == AX_KEY_F5)
        context_menu(s);
    } else if (s->menu == 1) {
      if (k == AX_KEY_F1)
        paste(s);
      else if (k == AX_KEY_F2)
        rename_entry(s);
      else if (k == AX_KEY_F3)
        delete_entries(s);
      else if (k == AX_KEY_F4)
        create_directory(s);
      else if (k == AX_KEY_F5)
        directory_tree(s);
    } else {
      if (k == AX_KEY_F1)
        sort_directory(s);
      else if (k == AX_KEY_F2)
        open_selected(s, 1);
      else if (k == AX_KEY_F3)
        open_selected(s, 2);
      else if (k == AX_KEY_F4)
        disk_menu(s);
      else if (k == AX_KEY_F5)
        settings_page(s);
    }
  }
  if (s->maintenance)
    status = s->maintenance;
  if (s->text_status)
    status = s->text_status;
finish:
  free_names(s, &s->marks);
  free_names(s, &s->clipboard);
  release(s, s->path);
  release(s, s->icon_path);
  invalidate_pages(s);
  release(s, s);
  return status;
}
