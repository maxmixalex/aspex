#include "ax_shell.h"
#include "aspex_text.h"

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
struct shell {
  int maintenance;
  const struct ax_api* api;
  const struct ax_shell_ops* ops;
  void* screen;
  char* path;
  struct shell_name *marks, *clipboard;
  struct ax_directory_entry entries[ROWS], work, anchor;
  struct ax_package_info icon_info;
  char* icon_path;
  struct ax_storage_status disk;
  ax_u32 rows, first, count, selected, menu, sort, moving, marked;
  ax_status directory_status, disk_status, migration_status;
  char notice[43];
  ax_u8 transfer_buffer[512];
};
struct walk_frame {
  struct walk_frame* parent;
  char *source, *destination, *after;
};

static ax_u32 length(const char* s) {
  ax_u32 n = 0;
  while (s[n])
    ++n;
  return n;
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
static const char* kind(const struct ax_directory_entry* entry) {
  if (entry->info.attributes & AX_PATH_DIRECTORY)
    return "DIR";
  const char* ext = extension(entry->name);
  return *ext ? ext : "FILE";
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
  if (n > capacity && tail) {
    skip = n - capacity + 2u;
    while (((unsigned char)in[skip] & 0xC0u) == 0x80u)
      ++skip;
    *out++ = '.';
    *out++ = '.';
    capacity -= 2;
  }
  in += skip;
  ax_u32 used = 0;
  while (*in && used < capacity)
    out[used++] = *in++;
  if (*in && !tail && used >= 2) {
    out[used - 2] = '.';
    out[used - 1] = '.';
  }
  out[used] = 0;
}
static ax_u32 key(struct shell* s) {
  ax_u32 value;
  do {
    value = s->api->key_wait(100);
  } while (value == AX_KEY_NONE || value == AX_KEY_INTERNAL);
  return value;
}
static void fill(struct shell* s, ax_i32 x, ax_i32 y, ax_i32 w, ax_i32 h, ax_u32 shade) {
  for (ax_i32 row = y; row < y + h; ++row)
    s->api->line(s->screen, x, row, x + w - 1, row, shade);
}
static void text(struct shell* s, ax_i32 x, ax_i32 y, const char* value, ax_u32 shade) {
  aspex_draw_text(s->api, s->screen, x, y, value, shade);
}
static void rule(struct shell* s, ax_i32 y) {
  s->api->line(s->screen, 0, y, 255, y, 7);
}
static int clear(struct shell* s) {
  s->screen = s->api->managed_surface(s->api->context);
  if (!s->screen)
    return 0;
  fill(s, 0, 0, 256, 127, 0);
  return 1;
}
static void title(struct shell* s, const char* value) {
  fill(s, 0, 0, 256, 12, 7);
  text(s, 3, 2, value, 0);
}
static void softkeys(struct shell* s, const char* const labels[6]) {
  rule(s, 115);
  for (ax_u32 i = 0; i < 6; ++i) {
    ax_i32 x = (ax_i32)(i * 256u / 6u);
    ax_i32 right = (ax_i32)((i + 1u) * 256u / 6u);
    fill(s, x + 1, 117, right - x - 2, 10, 7);
    ax_i32 width = (ax_i32)length(labels[i]) * 6 - 1;
    text(s, x + (right - x - width) / 2, 118, labels[i], 0);
  }
}
static void notice(struct shell* s, const char* message) {
  shorten(s->notice, message, sizeof(s->notice) - 1, 0);
}
static const char* error_text(ax_status status) {
  switch (status) {
  case AX_E_RESOURCE:
    return "NOT ENOUGH FREE MEMORY";
  case AX_E_NO_SPACE:
    return "DISK FULL";
  case AX_E_NOT_FOUND:
    return "FILE OR DISK NOT FOUND";
  case AX_E_BUSY:
    return "CLOSE FILES AND EJECT USB FIRST";
  case AX_E_DIRTY:
    return "REPAIR DISK ON COMPUTER";
  case AX_E_READ_ONLY:
    return "FILE OR DISK IS READ ONLY";
  case AX_E_EXISTS:
    return "DESTINATION EXISTS - KEEP BOTH NAMES";
  case AX_E_TYPE:
    return "INVALID OR INCOMPATIBLE FILE";
  case AX_E_RANGE:
    return "NAME OR FILE EXCEEDS FORMAT LIMIT";
  case AX_E_ABI:
    return "NEWER RUNTIME REQUIRED";
  case AX_E_NOT_DIR:
    return "NOT A DIRECTORY";
  default:
    return "OPERATION COULD NOT BE COMPLETED";
  }
}
static void message(struct shell* s, const char* heading, const char* detail, ax_status status) {
  static const char* const labels[6] = {"", "", "", "", "", "BACK"};
  if (!clear(s))
    return;
  title(s, heading);
  char line[43];
  shorten(line, detail, 41, 0);
  text(s, 4, 31, line, 7);
  if (status) {
    text(s, 4, 51, error_text(status), 7);
    append(number(append(line, "ERROR "), (ax_u32)-status), "");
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
  static const char* const labels[6] = {"YES", "", "", "", "", "CANCEL"};
  if (!clear(s))
    return 0;
  title(s, heading);
  char line[43];
  shorten(line, detail, 41, 0);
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
    c = compare_text(kind(a), kind(b));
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
/* Keep seven order statistics, not the whole directory. Forward/backward
 * paging each needs one scan regardless of directory length. Handles close
 * before rendering, launching, mutating or entering the USB owner. */
static ax_status scan_page(struct shell* s, ax_u32 mode, int directories_only) {
  s->rows = s->first = s->count = 0;
  ax_i32 fd = s->api->paths->dir_open(s->api->context, s->path);
  if (fd < 0)
    return fd;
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
    while (at < s->rows && compare_entry(s, &s->entries[at], &s->work) < 0)
      ++at;
    if (s->rows < ROWS) {
      for (ax_u32 i = s->rows; i > at; --i)
        s->entries[i] = s->entries[i - 1];
      ++s->rows;
      s->entries[at] = s->work;
    } else if (mode == PAGE_BEFORE && at) {
      for (ax_u32 i = 1; i < at; ++i)
        s->entries[i - 1] = s->entries[i];
      s->entries[at - 1] = s->work;
    } else if (mode != PAGE_BEFORE && at < ROWS) {
      for (ax_u32 i = ROWS - 1; i > at; --i)
        s->entries[i] = s->entries[i - 1];
      s->entries[at] = s->work;
    }
  }
  ax_status closed = s->api->paths->dir_close(s->api->context, fd);
  ax_status status = result < 0 ? result : closed;
  if (status) {
    s->rows = s->first = s->count = s->selected = 0;
    return status;
  }
  if (mode == PAGE_BEFORE)
    s->first = eligible - s->rows;
  if (s->selected >= s->rows)
    s->selected = s->rows ? s->rows - 1 : 0;
  return AX_OK;
}
static void refresh(struct shell* s, int preserve, int tree) {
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
  s->disk_status = s->api->storage->status(s->api->context, &s->disk);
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
      message(s, "SELECT", name, AX_E_RESOURCE);
  }
}
static void mark_all(struct shell* s) {
  struct shell_name* list = 0;
  ax_u32 count = 0;
  ax_i32 fd = s->api->paths->dir_open(s->api->context, s->path);
  if (fd < 0) {
    message(s, "SELECT ALL", s->path, fd);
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
    message(s, "SELECT ALL", s->path, status);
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
      s->ops->size < sizeof(*s->ops) || !s->ops->preview) {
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
}
static void draw(struct shell* s, int tree) {
  static const char* const labels[3][6] = {{"OPEN", "MARK", "COPY", "MOVE", "MENU", "MORE"},
                                           {"PASTE", "RENAME", "DELETE", "MKDIR", "TREE", "MORE"},
                                           {"SORT", "DETAIL", "VIEW", "DISK", "EXIT", "MORE"}};
  static const char* const tree_labels[6] = {"OPEN", "UP", "ROOT", "PREV", "NEXT", "USE"};
  if (!tree)
    selected_metadata(s);
  if (!clear(s))
    return;
  title(s, tree ? "DIRECTORY TREE" : "ASPEX 3.0");
  char line[43];
  if (!s->disk_status && s->disk.free_sectors != AX_STORAGE_UNKNOWN_FREE) {
    size_text(line, s->disk.free_sectors <= 0x7FFFFFu ? s->disk.free_sectors * 512u : 0xFFFFFFFFu);
    append(line + length(line), " FREE");
    text(s, 254 - (ax_i32)length(line) * 6, 2, line, 0);
  }
  text(s, 2, 15, "ASPEX:", 7);
  shorten(line, s->path, 35, 1);
  text(s, 38, 15, line, 7);
  text(s, 18, 27, tree ? "FOLDERS" : "NAME", 7);
  text(s, 166, 27, "TYPE", 7);
  text(s, 214, 27, "SIZE", 7);
  rule(s, 35);
  for (ax_u32 i = 0; i < s->rows; ++i) {
    ax_i32 y = 38 + (ax_i32)i * 9;
    ax_u32 shade = i == s->selected ? 0 : 7;
    if (i == s->selected)
      fill(s, 0, y - 1, 250, 9, 7);
    if (is_marked(s, s->entries[i].name)) {
      fill(s, 1, y + 1, 5, 5, shade);
      s->api->pixel(s->screen, 3, y + 3, 7u - shade);
    }
    if (!tree && i == s->selected && type_is(s->entries[i].name, "AXF") && s->icon_info.icon_width)
      metadata_icon(s, &s->icon_info, 9, y, 7, shade);
    else
      icon(s, 9, y, &s->entries[i], shade);
    shorten(line, s->entries[i].name, 24, 0);
    text(s, 18, y, line, shade);
    shorten(line, kind(&s->entries[i]), 5, 0);
    text(s, 166, y, line, shade);
    if (s->entries[i].info.attributes & AX_PATH_DIRECTORY)
      append(line, "-");
    else
      size_text(line, s->entries[i].info.bytes);
    text(s, 247 - (ax_i32)length(line) * 6, y, line, shade);
  }
  if (!s->rows)
    text(s, 8, 58, s->directory_status ? error_text(s->directory_status) : "EMPTY DIRECTORY", 7);
  s->api->line(s->screen, 252, 38, 252, 98, 3);
  if (s->count) {
    ax_u32 height = s->count <= ROWS ? 61u : 61u * ROWS / s->count;
    if (height < 3)
      height = 3;
    ax_u32 offset = s->count <= ROWS ? 0 : (61u - height) * s->first / (s->count - ROWS);
    if (offset + height > 61u)
      offset = 61u - height;
    fill(s, 251, 38 + (ax_i32)offset, 3, (ax_i32)height, 7);
  }
  rule(s, 101);
  if (s->notice[0])
    text(s, 2, 105, s->notice, 7);
  else {
    char* p = number(line, s->count ? s->first + s->selected + 1 : 0);
    p = append(p, "/");
    p = number(p, s->count);
    if (s->marked) {
      p = append(p, "  MARKED ");
      number(p, s->marked);
    } else if (s->clipboard)
      append(p, s->moving ? "  MOVE READY" : "  COPY READY");
    else if (s->disk.dirty)
      append(p, "  REPAIR DISK");
    else if (!tree && s->rows && !(s->entries[s->selected].info.attributes & AX_PATH_DIRECTORY) &&
             type_is(s->entries[s->selected].name, "AXF"))
      append(p, "  UNVERIFIED PREVIEW");
    else
      append(p, "  +/- PAGE");
    text(s, 2, 105, line, 7);
  }
  if (tree)
    softkeys(s, tree_labels);
  else {
    const char* current[6];
    for (ax_u32 i = 0; i < 6; ++i)
      current[i] = labels[s->menu][i];
    if (!s->menu && s->rows && !(s->entries[s->selected].info.attributes & AX_PATH_DIRECTORY)) {
      if (type_is(s->entries[s->selected].name, "AXF"))
        current[0] = "RUN";
      else if (type_is(s->entries[s->selected].name, "AXRT"))
        current[0] = "UPDATE";
    }
    softkeys(s, current);
  }
}

static void page(struct shell* s, int forward, int tree) {
  if (!s->rows || (forward ? s->first + s->rows >= s->count : !s->first))
    return;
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
    message(s, "OPEN DIRECTORY", "PATH ALLOCATION FAILED", AX_E_RESOURCE);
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
static int choice(struct shell* s, const char* heading, const char* const* items, ax_u32 count) {
  static const char* const labels[6] = {"OK", "", "", "", "", "BACK"};
  ax_u32 selected = 0;
  for (;;) {
    if (!clear(s))
      return -1;
    title(s, heading);
    ax_u32 first = selected / 8u * 8u;
    for (ax_u32 i = first; i < count && i < first + 8u; ++i) {
      ax_i32 y = 18 + (ax_i32)(i - first) * 11;
      if (i == selected)
        fill(s, 1, y - 1, 254, 10, 7);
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
      selected = selected >= 8 ? selected - 8 : 0;
    if (k == AX_KEY_RIGHT && count)
      selected = selected + 8 < count ? selected + 8 : count - 1;
  }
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
  static const char* const labels[6] = {"ADD", "DEL", "CASE", "CLEAR", "OK", "BACK"};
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
    char shown[42];
    shorten(shown, value, 40, 1);
    text(s, 5, 20, shown, 7);
    ax_i32 cursor = 5 + (ax_i32)length(shown) * 6;
    s->api->line(s->screen, cursor, 27, cursor + 4, 27, 7);
    rule(s, 31);
    text(s, 4, 36, alpha ? (lower ? "ALPHA: abc" : "ALPHA: ABC") : "ALPHA LETTERS / DIGITS DIRECT",
         7);
    ax_u32 first = selected / 39u * 39u;
    for (ax_u32 i = first; i < choices && i < first + 39u; ++i) {
      ax_i32 x = 7 + (ax_i32)((i - first) % 13u) * 19;
      ax_i32 y = 51 + (ax_i32)((i - first) / 13u) * 13;
      char c[2] = {characters[i], 0};
      if (lower && c[0] >= 'A' && c[0] <= 'Z')
        c[0] = (char)(c[0] - 'A' + 'a');
      if (i == selected)
        fill(s, x - 3, y - 2, 13, 11, 7);
      text(s, x, y, c, i == selected ? 0 : 7);
      if (c[0] == ' ')
        s->api->line(s->screen, x, y + 6, x + 4, y + 6, i == selected ? 0 : 7);
    }
    text(s, 4, 96, "ARROWS PICK / ADD / ENTER SAVES", 7);
    softkeys(s, labels);
    ax_u32 k = key(s);
    if (k == AX_KEY_F6 || k == AX_KEY_ON_C)
      break;
    if (k == AX_KEY_F5 || k == KEY_ENTER) {
      if (valid_leaf(value))
        return value;
      message(s, "INVALID NAME", "USE A NAME WITHOUT / : * ?", AX_E_RANGE);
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
  s->disk_status = s->api->storage->status(s->api->context, &s->disk);
  release(s, s->icon_path);
  s->icon_path = 0;
}
static void create_directory(struct shell* s) {
  char* name = input_name(s, "NEW DIRECTORY", "");
  if (!name)
    return;
  char* path = join(s, s->path, name);
  ax_status status = path ? s->api->paths->mkdir(s->api->context, path) : AX_E_RESOURCE;
  if (status)
    message(s, "CREATE DIRECTORY", name, status);
  else
    notice(s, "DIRECTORY CREATED");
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
  char* name = input_name(s, "RENAME", s->entries[s->selected].name);
  if (!name)
    return;
  char* source = join(s, s->path, s->entries[s->selected].name);
  char* target = join(s, s->path, name);
  ax_status status =
      source && target ? s->api->paths->rename(s->api->context, source, target) : AX_E_RESOURCE;
  if (status)
    message(s, "RENAME", name, status);
  else {
    clear_marks(s);
    notice(s, "RENAMED");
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
    message(s, "CLIPBOARD", "SELECTION RETAINED", status);
  } else {
    free_names(s, &s->clipboard);
    s->clipboard = list;
    s->moving = (ax_u32)moving;
    notice(s, moving ? "MOVE READY - OPEN TARGET AND PASTE" : "COPY READY - OPEN TARGET AND PASTE");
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
  char line[43];
  shorten(line, path, 41, 1);
  text(s, 4, 42, line, 7);
  text(s, 4, 77, "PLEASE KEEP THE CALCULATOR ON", 7);
}
static ax_status create_volume(struct shell* s);
static void migrate_data(struct shell* s, int announce_success) {
  if (!s->ops || !s->ops->migrate)
    return;
  busy(s, "MIGRATING LEGACY DATA", "PREPARING ASPEX FILES");
  s->migration_status = s->ops->migrate(s->ops->context);
  s->screen = s->api->managed_surface(s->api->context);
  if (s->migration_status == AX_MIGRATION_NEEDS_VOLUME) {
    s->migration_status = create_volume(s);
    if (s->migration_status == AX_MIGRATION_NEEDS_VOLUME) {
      notice(s, "DISK NOT CREATED - RUN IS LOCKED");
      return;
    }
    if (!s->migration_status) {
      busy(s, "MIGRATING LEGACY DATA", "PREPARING ASPEX FILES");
      s->migration_status = s->ops->migrate(s->ops->context);
      s->screen = s->api->managed_surface(s->api->context);
    }
  }
  if (s->migration_status == AX_MIGRATION_NEEDS_VOLUME) {
    notice(s, "DISK UNAVAILABLE - RETRY MIGRATION");
    return;
  }
  if (s->migration_status)
    message(s, "DATA MIGRATION INCOMPLETE", "ORIGINAL FILES RETAINED", s->migration_status);
  else if (announce_success)
    notice(s, "DATA MIGRATION COMPLETE");
}
static void paste(struct shell* s) {
  if (!s->clipboard) {
    notice(s, "CLIPBOARD IS EMPTY");
    return;
  }
  ax_status status = AX_OK;
  struct shell_name** link = &s->clipboard;
  while (*link) {
    struct shell_name* item = *link;
    char* target = join(s, s->path, leaf_name(item->text));
    busy(s, s->moving ? "MOVING" : "COPYING", item->text);
    if (!target)
      status = AX_E_RESOURCE;
    else if (descendant(item->text, target))
      status = AX_E_ARGUMENT;
    else
      status = s->moving ? s->api->paths->rename(s->api->context, item->text, target)
                         : walk(s, item->text, target);
    release(s, target);
    if (status) {
      message(s, s->moving ? "MOVE STOPPED" : "COPY STOPPED - CHECK DESTINATION", item->text,
              status);
      break;
    }
    if (s->moving) {
      *link = item->next;
      release(s, item);
    } else
      link = &item->next;
  }
  if (!status)
    notice(s, s->moving ? "MOVE COMPLETE" : "COPY COMPLETE");
  refresh(s, 1, 0);
}
static void delete_entries(struct shell* s) {
  if (!s->rows && !s->marks)
    return;
  if (!confirm(s, s->marks ? "DELETE MARKED ITEMS?" : "DELETE THIS ITEM?",
               s->marks ? "ALL MARKED FILES AND FOLDERS" : s->entries[s->selected].name,
               "FOLDER CONTENTS WILL ALSO BE REMOVED"))
    return;
  struct shell_name* item = s->marks;
  ax_status status;
  do {
    const char* name = item ? item->text : s->entries[s->selected].name;
    char* path = join(s, s->path, name);
    busy(s, "DELETING", name);
    status = path ? walk(s, path, 0) : AX_E_RESOURCE;
    release(s, path);
    if (status) {
      message(s, "DELETE STOPPED", name, status);
      break;
    }
    if (item)
      item = item->next;
  } while (item);
  clear_marks(s);
  if (!status)
    notice(s, "DELETED");
  refresh(s, 1, 0);
}

static ax_i32 preview_page(struct shell* s, ax_i32 fd, ax_u32 offset, int render) {
  ax_i32 positioned = s->api->file_seek(s->api->context, fd, (ax_i32)offset, AX_SEEK_SET);
  if (positioned < 0)
    return positioned;
  ax_i32 bytes =
      s->api->file_read(s->api->context, fd, s->transfer_buffer, sizeof(s->transfer_buffer));
  if (bytes < 0 || bytes > (ax_i32)sizeof(s->transfer_buffer))
    return bytes < 0 ? bytes : AX_E_IO;
  ax_u32 used = 0;
  for (ax_u32 row = 0; row < 8 && used < (ax_u32)bytes; ++row) {
    char line[41];
    ax_u32 column = 0;
    while (used < (ax_u32)bytes && column < 40) {
      unsigned char c = s->transfer_buffer[used++];
      if (c == '\n')
        break;
      if (c == '\r') {
        if (used < (ax_u32)bytes && s->transfer_buffer[used] == '\n')
          ++used;
        break;
      }
      line[column++] = c == '\t' ? ' ' : c >= 32 && c < 127 ? (char)c : '.';
    }
    line[column] = 0;
    if (render)
      text(s, 4, 23 + (ax_i32)row * 10, line, 7);
  }
  return (ax_i32)used;
}
static void preview(struct shell* s, const char* path) {
  static const char* const labels[6] = {"PREV", "NEXT", "TOP", "", "", "BACK"};
  ax_i32 fd = s->api->paths->open(s->api->context, path, AX_PATH_READ);
  if (fd < 0) {
    message(s, "OPEN TEXT", path, fd);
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
    char line[43];
    shorten(line, leaf_name(path), 41, 0);
    title(s, line);
    ax_i32 consumed = preview_page(s, fd, offset, 1);
    if (consumed < 0) {
      status = consumed;
      break;
    }
    char* p = number(append(line, "BYTE "), offset);
    number(append(p, "/"), (ax_u32)size);
    text(s, 4, 105, line, 7);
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
    message(s, "TEXT PREVIEW", path, status);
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
  title(s, "UPDATE ASPEX RUNTIME");
  text(s, 4, 29,
       phase == AX_INSTALL_CHECKING   ? "CHECKING RUNTIME FORMAT"
       : phase == AX_INSTALL_COPYING  ? "WRITING INACTIVE RUNTIME BANK"
       : phase == AX_INSTALL_COMPLETE ? "UPDATE COMMITTED"
                                      : "COMMITTING VERIFIED RUNTIME",
       7);
  if (total) {
    ax_u32 percent = done >= total   ? 100u
                     : total >= 100u ? done / (total / 100u)
                                     : done * 100u / total;
    if (percent > 100u)
      percent = 100u;
    char line[16];
    number(append(line, "PERCENT "), percent);
    text(s, 4, 51, line, 7);
    fill(s, 5, 68, 246, 11, 7);
    fill(s, 6, 69, 244, 9, 0);
    if (percent)
      fill(s, 7, 70, (ax_i32)(242u * percent / 100u), 7, 7);
  }
  text(s, 4, 96, "PLEASE KEEP THE CALCULATOR ON", 7);
}
static void update_runtime(struct shell* s, const char* path) {
  struct ax_install_info info;
  zero(&info, sizeof(info));
  ax_status status = s->api->storage->inspect(s->api->context, path, &info);
  if (!status && info.kind != AX_INSTALL_AXRT)
    status = AX_E_TYPE;
  if (status) {
    message(s, "RUNTIME CHECK FAILED", path, status);
    return;
  }
  char line[43];
  version_text(append(line, "INSTALL VERSION "), info.version, 0);
  if (!confirm(s, "UPDATE ASPEX RUNTIME?", line, "ACTIVATES AFTER REOPENING ASPEX"))
    return;
  if (s->api->storage->size >= AX_STORAGE_PROGRESS_BYTES && s->api->storage->install_progress)
    status = s->api->storage->install_progress(s->api->context, path, &info, update_progress, s);
  else {
    update_progress(s, AX_INSTALL_COMMITTING, 0, 0);
    status = s->api->storage->install(s->api->context, path, &info);
  }
  if (status)
    message(s, "UPDATE FAILED - RUNTIME RETAINED", path, status);
  else
    message(s, "UPDATE COMMITTED", "EXIT AND REOPEN ASPEX TO ACTIVATE", AX_OK);
}
static void run_application(struct shell* s, const char* path) {
  struct ax_install_info info;
  zero(&info, sizeof(info));
  ax_status checked = s->api->storage->inspect(s->api->context, path, &info);
  if (checked) {
    message(s, "APPLICATION CHECK FAILED", path, checked);
    return;
  }
  if (info.kind != AX_INSTALL_AXF) {
    message(s, "APPLICATION CHECK FAILED", path, AX_E_TYPE);
    return;
  }
  if (info.app_id == AX_DIAGNOSTIC_APP_ID) {
    if (!s->ops || !s->ops->arm_diagnostic) {
      message(s, "STARTUP DIAGNOSTICS", "BOOTSTRAP UPDATE REQUIRED", AX_E_UNAVAILABLE);
      return;
    }
    if (!confirm(s, "STAGE STARTUP DIAGNOSTICS?", "THE FILE MANAGER WILL CLOSE",
                 "ARCHIVE ONLY; NO CONVERSION"))
      return;
    busy(s, "STAGING DIAGNOSTICS", path);
    checked = s->ops->arm_diagnostic(s->ops->context, path);
    if (checked)
      message(s, "DIAGNOSTICS NOT READY", path, checked);
    else {
      message(s, "STAGED FOR NEXT START", "RETURN TO HP; NORMAL OFF, THEN ON", AX_OK);
      s->maintenance = AX_SHELL_RESTART;
    }
    return;
  }
  if (info.app_id == AX_MAINTENANCE_APP_ID) {
    message(s, "LEGACY TOOL CANNOT RUN", "USE THE CURRENT DIAGNOSTICS KIT", AX_E_CAPABILITY);
    return;
  }

  if (s->migration_status) {
    if (s->migration_status == AX_MIGRATION_NEEDS_VOLUME)
      message(s, "CREATE DISK TO RUN APPS", "DISK: CREATE OR RETRY MIGRATION", AX_OK);
    else
      message(s, "DATA MIGRATION REQUIRED", "DISK: GROW OR RETRY MIGRATION", s->migration_status);
    return;
  }
  if (!s->ops || !s->ops->launch) {
    message(s, "RUN", "APPLICATION LOADER UNAVAILABLE", AX_E_UNAVAILABLE);
    return;
  }
  busy(s, "STARTING APPLICATION", path);
  ax_i32 result = 0;
  ax_status status = s->ops->launch(s->ops->context, path, &result);
  /* The child may have changed pixels, resources and FAT contents. Reacquire
   * the borrowed surface and rescan around the same path and selected name. */
  s->screen = s->api->managed_surface(s->api->context);
  if (status)
    message(s, "APPLICATION COULD NOT START", path, status);
  else if (result) {
    char line[43];
    char* p = append(line, "APPLICATION RETURNED ");
    if (result < 0)
      p = append(p, "-");
    number(p, result < 0 ? 0u - (ax_u32)result : (ax_u32)result);
    notice(s, line);
  } else
    notice(s, "APPLICATION FINISHED");
  refresh(s, 1, 0);
}
static void requirements(struct shell* s, const struct ax_package_info* package) {
  static const char* const labels[6] = {"", "", "", "", "", "BACK"};
  if (!clear(s))
    return;
  title(s, "FILE REQUIREMENTS");
  char line[43];
  version_text(append(line, "APPLICATION ABI "), package->minimum_abi, 1);
  text(s, 4, 24, line, 7);
  version_text(append(line, "RUNTIME CORE "), package->minimum_core, 1);
  text(s, 4, 42, line, 7);
  version_text(append(line, "BOOTSTRAP "), package->minimum_bootstrap, 1);
  text(s, 4, 60, line, 7);
  number(append(line, "CAPABILITIES "), package->required_capabilities);
  text(s, 4, 78, line, 7);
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
    message(s, "FILE DETAILS", path, status);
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
      busy(s, "CHECKING FILE", path);
      package_status = s->api->storage->describe(s->api->context, path, package);
    }
  }
  for (;;) {
    if (!clear(s))
      break;
    title(s, "FILE DETAILS");
    char line[43];
    shorten(line, leaf_name(path), 41, 0);
    text(s, 4, 16, line, 7);
    if (package && package->name[0]) {
      shorten(line, package->name, 37, 0);
      text(s, 26, 29, line, 7);
    }
    if (package)
      metadata_icon(s, package, 4, 26, 16, 7);
    number(append(line, "BYTES "), info.bytes);
    text(s, 4, 43, line, 7);
    text(s, 150, 43,
         info.attributes & AX_PATH_DIRECTORY   ? "DIRECTORY"
         : info.attributes & AX_PATH_READ_ONLY ? "READ ONLY"
                                               : "FILE",
         7);
    char* p = number(append(line, "MODIFIED "), 1980u + (info.modified_date >> 9));
    p = number(append(p, "-"), (info.modified_date >> 5) & 15u);
    p = number(append(p, "-"), info.modified_date & 31u);
    p = number(append(p, " "), info.modified_time >> 11);
    number(append(p, ":"), (info.modified_time >> 5) & 63u);
    text(s, 4, 58, info.modified_date ? line : "MODIFIED DATE UNAVAILABLE", 7);
    if (package) {
      version_text(append(line, "VERSION "), package->package.version, 0);
      text(s, 4, 74, line, 7);
      text(s, 4, 92, package_status ? error_text(package_status) : "VALIDATED FOR THIS RUNTIME", 7);
    } else {
      shorten(line, path, 41, 1);
      text(s, 4, 80, line, 7);
    }
    const char* labels[6] = {
        app ? "RUN" : runtime ? "UPDATE" : "VIEW", package ? "NEEDS" : "", "", "", "", "BACK"};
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
    message(s, "OPEN", "PATH ALLOCATION FAILED", AX_E_RESOURCE);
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
    message(s, "DIRECTORY TREE", "CANNOT SAVE CURRENT DIRECTORY", AX_E_RESOURCE);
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
  static const char* const items[] = {"NAME A-Z", "FILE TYPE", "SIZE SMALL TO LARGE",
                                      "NEWEST FIRST"};
  int selected = choice(s, "SORT - DIRECTORIES FIRST", items, 4);
  if (selected >= 0) {
    s->sort = (ax_u32)selected;
    s->selected = 0;
    refresh(s, 0, 0);
  }
}
static ax_u32 disk_size_choice(struct shell* s, int grow) {
  static const char* const sizes[] = {"32 MIB (DEFAULT)", "16 MIB", "64 MIB", "CUSTOM SIZE IN MIB"};
  char heading[43];
  append(heading, grow ? "GROW DISK TO" : "CREATE DISK SIZE");
  if (s->api->storage->size >= AX_STORAGE_CAPACITY_BYTES && s->api->storage->original_space) {
    struct ax_storage_space space;
    if (!s->api->storage->original_space(s->api->context, &space))
      size_text(append(heading, grow ? "GROW - OS FREE " : "CREATE - OS FREE "), space.free_bytes);
  }
  int selected = choice(s, heading, sizes, 4);
  if (selected < 0)
    return 0;
  if (selected < 3)
    return selected == 1   ? DEFAULT_SECTORS / 2u
           : selected == 2 ? DEFAULT_SECTORS * 2u
                           : DEFAULT_SECTORS;
  char* value = input_name(s, "DISK SIZE IN MIB", "32");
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
    message(s, "INVALID DISK SIZE", "ENTER A POSITIVE WHOLE NUMBER", AX_E_RANGE);
    return 0;
  }
  return mib * 2048u;
}
static ax_status create_volume(struct shell* s) {
  ax_u32 sectors = disk_size_choice(s, 0);
  if (!sectors)
    return AX_MIGRATION_NEEDS_VOLUME;
  char description[43];
  append(number(append(description, "CAPACITY "), sectors / 2048u), " MIB");
  if (!confirm(s, "CREATE ASPEX DISK?", description, "NEW FILESYSTEM FOR APPS AND DATA"))
    return AX_MIGRATION_NEEDS_VOLUME;
  busy(s, "CREATING ASPEX DISK", description);
  return s->api->storage->create(s->api->context, sectors);
}
static void disk_menu(struct shell* s) {
  const char* items[5] = {"USB TRANSFER", "DISK INFORMATION", "CREATE ASPEX DISK", 0, 0};
  int capacity = s->api->storage->size >= AX_STORAGE_CAPACITY_BYTES;
  int grow_choice = -1, migration_choice = -1;
  ax_u32 count = 3;
  if (capacity && s->api->storage->resize) {
    grow_choice = (int)count;
    items[count++] = "GROW ASPEX DISK";
  }
  if (s->ops && s->ops->migrate) {
    migration_choice = (int)count;
    items[count++] = "RETRY DATA MIGRATION";
  }
  int selected = choice(s, "ASPEX DISK", items, count);
  ax_status status;
  if (selected == 0) {
    status = s->api->storage->transfer(s->api->context);
    s->screen = s->api->managed_surface(s->api->context);
    if (status)
      message(s, "USB TRANSFER", "TRANSFER ENDED", status);
    clear_marks(s);
    refresh(s, 1, 0);
  } else if (selected == 1) {
    static const char* const labels[6] = {"", "", "", "", "", "BACK"};
    status = s->api->storage->status(s->api->context, &s->disk);
    if (status) {
      message(s, "DISK INFORMATION", "ASPEX DISK", status);
      return;
    }
    if (!clear(s))
      return;
    title(s, "ASPEX DISK");
    char line[43];
    number(append(line, "CAPACITY KIB "), s->disk.sectors / 2u);
    text(s, 4, 27, line, 7);
    if (s->disk.free_sectors != AX_STORAGE_UNKNOWN_FREE) {
      number(append(line, "FREE KIB "), s->disk.free_sectors / 2u);
      text(s, 4, 45, line, 7);
    }
    text(s, 4, 64, s->disk.dirty ? "REPAIR DISK ON COMPUTER" : "FILESYSTEM CLEAN", 7);
    text(s, 4, 82, s->disk.host_owned ? "USB COMPUTER OWNS DISK" : "CALCULATOR OWNS DISK", 7);
    if (capacity && s->api->storage->original_space) {
      struct ax_storage_space space;
      if (!s->api->storage->original_space(s->api->context, &space)) {
        size_text(append(line, "ORIGINAL OS FREE "), space.free_bytes);
        text(s, 4, 100, line, 7);
      }
    }
    softkeys(s, labels);
    ax_u32 k;
    do {
      k = key(s);
    } while (k != AX_KEY_F6 && k != AX_KEY_ON_C && k != KEY_ENTER);
  } else if (selected >= 0 && selected == migration_choice) {
    migrate_data(s, 1);
    refresh(s, 1, 0);
  } else if (selected == 2 || (selected >= 0 && selected == grow_choice)) {
    int growing = selected == grow_choice;
    if (!growing) {
      status = s->api->storage->status(s->api->context, &s->disk);
      if (!status) {
        message(s, "ASPEX DISK ALREADY EXISTS", "USE GROW TO INCREASE CAPACITY", AX_E_EXISTS);
        return;
      }
      if (status != AX_E_NOT_FOUND ||
          (s->ops && s->ops->migrate && s->migration_status != AX_MIGRATION_NEEDS_VOLUME)) {
        message(s, "DISK RECOVERY REQUIRED", "RETRY DATA MIGRATION FIRST", status);
        return;
      }
      status = create_volume(s);
      if (status == AX_MIGRATION_NEEDS_VOLUME)
        return;
    } else {
      ax_u32 sectors = disk_size_choice(s, 1);
      if (!sectors)
        return;
      char description[43];
      append(number(append(description, "CAPACITY "), sectors / 2048u), " MIB");
      if (!confirm(s, "GROW ASPEX DISK?", description, "EXISTING FILES WILL BE RETAINED"))
        return;
      busy(s, "GROWING ASPEX DISK", description);
      status = s->api->storage->resize(s->api->context, sectors);
    }
    if (status)
      message(s, growing ? "GROW DISK" : "CREATE DISK", "ASPEX DISK", status);
    else {
      notice(s, growing ? "DISK GROWN - FILES RETAINED" : "ASPEX DISK READY");
      if (selected == 2)
        change_path(s, duplicate(s, "/Apps"), 0);
      migrate_data(s, 0);
    }
    refresh(s, growing, 0);
  }
}
static void context_menu(struct shell* s) {
  static const char* const items[] = {"OPEN / RUN / UPDATE",
                                      "FILE DETAILS",
                                      "TEXT PREVIEW",
                                      "COPY",
                                      "MOVE",
                                      "PASTE",
                                      "RENAME",
                                      "DELETE",
                                      "NEW DIRECTORY",
                                      "MARK ALL",
                                      "CLEAR MARKS",
                                      "DIRECTORY TREE",
                                      "SORT",
                                      "ASPEX DISK"};
  int selected = choice(s, "FILE MENU", items, sizeof(items) / sizeof(items[0]));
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
  default:
    break;
  }
}
ax_status ax_shell_run(const struct ax_api* api, const struct ax_shell_ops* ops) {
  if (!api || api->major != AX_ABI_MAJOR || api->size < AX_API_V1_6_BYTES || !api->paths ||
      !api->storage || !api->mem_alloc || !api->mem_free || !api->managed_surface ||
      !api->key_wait || !api->line || !api->pixel || !api->file_read || !api->file_write ||
      !api->file_close || !api->file_seek || !api->file_size || !api->storage->status ||
      !api->storage->create || !api->storage->transfer || !api->storage->inspect ||
      !api->storage->install ||
      (ops && ops->size < __builtin_offsetof(struct ax_shell_ops, preview)))
    return AX_E_ABI;
  struct shell* s = api->mem_alloc(api->context, sizeof(*s));
  if (!s)
    return AX_E_RESOURCE;
  zero(s, sizeof(*s));
  s->api = api;
  s->ops = ops;
  s->path = duplicate(s, "/Apps");
  if (!s->path) {
    release(s, s);
    return AX_E_RESOURCE;
  }
  migrate_data(s, 0);
  refresh(s, 0, 0);
  if (s->directory_status == AX_E_NOT_FOUND && !s->disk_status)
    change_path(s, duplicate(s, "/"), 0);
  ax_status status = AX_OK;
  while (!s->maintenance) {
    draw(s, 0);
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
        break;
    }
  }
  if (s->maintenance)
    status = s->maintenance;
  free_names(s, &s->marks);
  free_names(s, &s->clipboard);
  release(s, s->path);
  release(s, s->icon_path);
  release(s, s);
  return status;
}
