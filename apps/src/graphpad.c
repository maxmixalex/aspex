#include "aspex.h"
#include "aspex_display.h"
#include "aspex_objects.h"

/* GraphPad: a persistent 120 x 48 sketch sheet, displayed at 2x scale.
 * All drawing, input, storage and allocations use the public application ABI.
 * Two independently checked save banks preserve the previous complete page. */
enum { WIDTH = 120, HEIGHT = 48, PIXELS = 720, INK = 7 };
enum {
  KEY_F1 = 0,
  KEY_F2 = 1,
  KEY_F3 = 2,
  KEY_F4 = 3,
  KEY_F5 = 4,
  KEY_F6 = 5,
  KEY_UP = 9,
  KEY_LEFT = 14,
  KEY_DOWN = 15,
  KEY_RIGHT = 10,
  KEY_ONE = 42
};
struct page {
  ax_u32 magic, version, sequence, width, height, x, y, checksum;
  ax_u8 bits[PIXELS];
};
struct state {
  struct page page, verify;
  ax_u8 undo[PIXELS];
  ax_u32 bank, dirty, can_undo, mode, notice;
};

/* Compact original 5 x 7 glyphs; each row occupies five bits. */
static const ax_u8 letters[26][7] = {
    {14, 17, 17, 31, 17, 17, 17}, {30, 17, 17, 30, 17, 17, 30}, {14, 17, 16, 16, 16, 17, 14},
    {30, 17, 17, 17, 17, 17, 30}, {31, 16, 16, 30, 16, 16, 31}, {31, 16, 16, 30, 16, 16, 16},
    {14, 17, 16, 23, 17, 17, 15}, {17, 17, 17, 31, 17, 17, 17}, {31, 4, 4, 4, 4, 4, 31},
    {7, 2, 2, 2, 2, 18, 12},      {17, 18, 20, 24, 20, 18, 17}, {16, 16, 16, 16, 16, 16, 31},
    {17, 27, 21, 21, 17, 17, 17}, {17, 25, 21, 19, 17, 17, 17}, {14, 17, 17, 17, 17, 17, 14},
    {30, 17, 17, 30, 16, 16, 16}, {14, 17, 17, 17, 21, 18, 13}, {30, 17, 17, 30, 20, 18, 17},
    {15, 16, 16, 14, 1, 1, 30},   {31, 4, 4, 4, 4, 4, 4},       {17, 17, 17, 17, 17, 17, 14},
    {17, 17, 17, 17, 17, 10, 4},  {17, 17, 17, 21, 21, 27, 17}, {17, 17, 10, 4, 10, 17, 17},
    {17, 17, 10, 4, 4, 4, 4},     {31, 1, 2, 4, 8, 16, 31}};

static void copy(void* to, const void* from, ax_u32 n) {
  ax_u8* a = to;
  const ax_u8* b = from;
  while (n--)
    *a++ = *b++;
}
static void zero(void* to, ax_u32 n) {
  ax_u8* a = to;
  while (n--)
    *a++ = 0;
}
static ax_u32 crc(const struct page* p) {
  const ax_u8* bytes = (const ax_u8*)p;
  ax_u32 c = 0xffffffffu;
  for (ax_u32 i = 0; i < sizeof(*p); ++i) {
    c ^= (i >= 28 && i < 32) ? 0 : bytes[i];
    for (ax_u32 j = 0; j < 8; ++j)
      c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
  }
  return ~c;
}
static ax_u32 pixel(const struct page* p, ax_u32 x, ax_u32 y) {
  ax_u32 bit = y * WIDTH + x;
  return (p->bits[bit >> 3] >> (bit & 7u)) & 1u;
}
static void text(const struct ax_api* api, void* surface, ax_i32 x, ax_i32 y, const char* s) {
  static const ax_u8 one[7] = {4, 12, 4, 4, 4, 4, 14};
  while (*s) {
    const ax_u8* glyph = *s >= 'A' && *s <= 'Z' ? letters[(ax_u32)(*s - 'A')] : *s == '1' ? one : 0;
    if (glyph)
      for (ax_u32 row = 0; row < 7; ++row)
        for (ax_u32 col = 0; col < 5; ++col)
          if (glyph[row] & (16u >> col))
            api->pixel(surface, x + (ax_i32)col, y + (ax_i32)row, INK);
    ++s;
    x += 6;
  }
}
static void cell(const struct ax_api* api, void* surface, const struct page* p, ax_u32 x, ax_u32 y,
                 ax_u32 cursor) {
  ax_u32 color = pixel(p, x, y) ? INK : 0;
  ax_i32 px = 8 + (ax_i32)x * 2, py = 16 + (ax_i32)y * 2;
  if (cursor)
    color = INK - color;
  api->line(surface, px, py, px + 1, py, color);
  api->line(surface, px, py + 1, px + 1, py + 1, color);
}
static void paint(const struct ax_api* api, void* surface, const struct state* s) {
  for (ax_i32 y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  text(api, surface, 8, 3, "GRAPHPAD");
  text(api, surface, 66, 3, "1 L1");
  text(api, surface, 100, 3, s->mode == 1 ? "DRAW" : s->mode == 2 ? "ERASE" : "MOVE");
  static const char* const notices[] = {"",         "PLOT L1", "NO API",  "L1 LAZY",
                                        "L1 EMPTY", "L1 TYPE", "L1 ERROR"};
  text(api, surface, 172, 3, s->notice ? notices[s->notice] : s->dirty ? "UNSAVED" : "SAVED");
  api->line(surface, 6, 14, 249, 14, INK);
  api->line(surface, 6, 113, 249, 113, INK);
  api->line(surface, 6, 14, 6, 113, INK);
  api->line(surface, 249, 14, 249, 113, INK);
  for (ax_u32 y = 0; y < HEIGHT; ++y)
    for (ax_u32 x = 0; x < WIDTH; ++x)
      if (pixel(&s->page, x, y))
        cell(api, surface, &s->page, x, y, 0);
  cell(api, surface, &s->page, s->page.x, s->page.y, 1);
  text(api, surface, 3, 119, "DRAW");
  text(api, surface, 44, 119, "ERASE");
  text(api, surface, 89, 119, "UNDO");
  text(api, surface, 130, 119, "CLEAR");
  text(api, surface, 176, 119, "SAVE");
  text(api, surface, 219, 119, "BACK");
}
static int read_page(const struct ax_api* api, ax_u32 bank, struct page* p) {
  ax_i32 h = api->file_open_named(api->context, bank ? "page1.dat" : "page0.dat", AX_FILE_READ);
  if (h < 0)
    return 0;
  ax_i32 n = api->file_read(api->context, h, p, sizeof(*p));
  ax_u8 extra;
  ax_i32 tail = n == (ax_i32)sizeof(*p) ? api->file_read(api->context, h, &extra, 1) : -1;
  ax_status close = api->file_close(api->context, h);
  return n == (ax_i32)sizeof(*p) && tail == 0 && close == AX_OK && p->magic == 0x44505841u &&
         p->version == 1 && p->sequence && p->width == WIDTH && p->height == HEIGHT &&
         p->x < WIDTH && p->y < HEIGHT && p->checksum == crc(p);
}
static int save(const struct ax_api* api, struct state* s) {
  if (s->page.sequence == 0xffffffffu)
    return 0;
  struct page* p = &s->verify;
  copy(p, &s->page, sizeof(*p));
  ++p->sequence;
  p->checksum = crc(p);
  ax_u32 bank = s->bank ^ 1u;
  ax_i32 h = api->file_open_named(api->context, bank ? "page1.dat" : "page0.dat", AX_FILE_WRITE);
  if (h < 0)
    return 0;
  ax_i32 n = api->file_write(api->context, h, p, sizeof(*p));
  ax_status close = api->file_close(api->context, h);
  if (n != (ax_i32)sizeof(*p) || close != AX_OK || !read_page(api, bank, p) ||
      p->sequence != s->page.sequence + 1u)
    return 0;
  copy(&s->page, p, sizeof(*p));
  s->bank = bank;
  s->dirty = 0;
  return 1;
}
static void remember(struct state* s) {
  copy(s->undo, s->page.bits, PIXELS);
  s->can_undo = 1;
  s->dirty = 1;
}
static void mark(struct state* s) {
  ax_u32 bit = s->page.y * WIDTH + s->page.x;
  if (s->mode == 1)
    s->page.bits[bit >> 3] |= (ax_u8)(1u << (bit & 7u));
  if (s->mode == 2)
    s->page.bits[bit >> 3] &= (ax_u8) ~(1u << (bit & 7u));
}

/* Six decimal digits relative to the largest sampled exponent are sufficient
 * for this 120x48 plot. Scaling stays in signed32-bit arithmetic even when the
 * original finite decimals have exponents outside binary floating-point range. */
static ax_i32 plot_value(const struct ax_decimal* value, ax_i32 exponent) {
  if (!value->sign)
    return 0;
  ax_u32 shift = (ax_u32)exponent - (ax_u32)value->exponent;
  if (shift >= 6)
    return 0;
  ax_i32 scaled = 0;
  for (ax_u32 i = 0; i < 6; ++i)
    scaled = 10 * scaled + (i < shift ? 0 : value->digits[i - shift]);
  return value->sign < 0 ? -scaled : scaled;
}
static void plot_segment(struct page* page, ax_i32 x, ax_i32 y, ax_i32 to_x, ax_i32 to_y) {
  ax_i32 dx = to_x - x, dy = to_y >= y ? y - to_y : to_y - y;
  ax_i32 step_y = to_y > y ? 1 : -1, error = dx + dy;
  for (;;) {
    ax_u32 bit = (ax_u32)y * WIDTH + (ax_u32)x;
    page->bits[bit >> 3] |= (ax_u8)(1u << (bit & 7u));
    if (x == to_x && y == to_y)
      return;
    ax_i32 twice = 2 * error;
    if (twice >= dy) {
      error += dy;
      ++x;
    }
    if (twice <= dx) {
      error += dx;
      y += step_y;
    }
  }
}
/* All callers have a positive divisor below two million. Keep this optional
 * importer usable by the existing small freestanding GraphPad build. */
static ax_u32 plot_divide(ax_u32 numerator, ax_u32 divisor) {
  ax_u32 quotient = 0, remainder = 0;
  for (ax_u32 bit = 32; bit--;) {
    remainder = (remainder << 1) | ((numerator >> bit) & 1u);
    if (remainder >= divisor) {
      remainder -= divisor;
      quotient |= 1u << bit;
    }
  }
  return quotient;
}
static ax_status plot_original_list(const struct ax_api* api, struct state* s) {
  s->notice = 2;
  if (api->minor < 8 || api->size < AX_API_V1_8_BYTES || !api->query_service)
    return AX_E_UNAVAILABLE;
  struct ax_service service;
  service.size = sizeof(service);
  ax_status status =
      api->query_service(api->context, AX_SERVICE_ORIGINAL_OBJECTS, AX_OBJECTS_VERSION, &service);
  if (status)
    return status;
  if (!service.table || service.table_bytes < sizeof(struct ax_objects_api))
    return AX_E_ABI;
  const struct ax_objects_api* objects = service.table;
  struct ax_object_path path = {AX_OBJECT_ROOT_LIST + 1u, 0, 0};
  struct ax_object_info info;
  info.size = sizeof(info);
  info.state = AX_OBJECT_READY;
  status = objects->inspect(service.context, &path, &info);
  s->notice = info.state == AX_OBJECT_LAZY ? 3 : 6;
  if (status)
    return status;
  s->notice = 5;
  if (info.kind != AX_OBJECT_LIST || info.count > 65535u)
    return AX_E_TYPE;
  if (!info.count) {
    s->notice = 4;
    return AX_E_RANGE;
  }
  ax_u32 count = info.count < WIDTH ? info.count : WIDTH, index;
  path.depth = 1;
  path.indices = &index;
  struct ax_object_number number;
  number.size = sizeof(number);
  ax_i32 exponent = 0, have_exponent = 0, values[WIDTH];
  /* Two bounded passes avoid allocating a copied original list. Both endpoints
   * are sampled when there are more values than horizontal plot positions. */
  for (ax_u32 pass = 0; pass < 2; ++pass)
    for (ax_u32 i = 0; i < count; ++i) {
      index = count == 1 ? 0 : plot_divide(i * (info.count - 1u), count - 1u);
      status = objects->number(service.context, &path, &number);
      if (status) {
        s->notice = status == AX_E_TYPE ? 5 : 6;
        return status;
      }
      if (number.imaginary.sign)
        return AX_E_TYPE;
      if (!pass) {
        if (number.real.sign && (!have_exponent || number.real.exponent > exponent)) {
          exponent = number.real.exponent;
          have_exponent = 1;
        }
      } else
        values[i] = plot_value(&number.real, exponent);
    }
  ax_i32 low = values[0], high = values[0];
  for (ax_u32 i = 1; i < count; ++i) {
    if (values[i] < low)
      low = values[i];
    if (values[i] > high)
      high = values[i];
  }
  /* Validation and every original read have completed before page mutation. */
  remember(s);
  zero(s->page.bits, PIXELS);
  ax_i32 previous_x = 0, previous_y = 0;
  for (ax_u32 i = 0; i < count; ++i) {
    ax_i32 x = count == 1 ? WIDTH / 2 : (ax_i32)plot_divide(i * (WIDTH - 1u), count - 1u);
    ax_i32 y = high == low ? HEIGHT / 2
                           : HEIGHT - 1 -
                                 (ax_i32)plot_divide((ax_u32)(values[i] - low) * (HEIGHT - 1u),
                                                     (ax_u32)(high - low));
    plot_segment(&s->page, i ? previous_x : x, i ? previous_y : y, x, y);
    previous_x = x;
    previous_y = y;
  }
  s->mode = 0;
  s->notice = 1;
  return AX_OK;
}

ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* out) {
  const ax_u32 required = AX_CAP_TIME_KEY | AX_CAP_DIRECT_GRAPHICS | AX_CAP_MEMORY |
                          AX_CAP_APP_FILES | AX_CAP_MANAGED_GRAPHICS | AX_CAP_NAMED_FILES;
  if (!api || !call || !out || call->argc)
    return AX_E_ARGUMENT;
  if (api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 4 || api->size < 112 ||
      api->negotiate(1, 4, AX_REV19148, required) != AX_OK)
    return AX_E_ABI;
  struct state* s = api->mem_alloc(api->context, sizeof(*s));
  if (!s)
    return AX_E_RESOURCE;
  zero(s, sizeof(*s));
  int a = read_page(api, 0, &s->page), b = read_page(api, 1, &s->verify);
  if (b && (!a || s->verify.sequence > s->page.sequence)) {
    copy(&s->page, &s->verify, sizeof(s->page));
    s->bank = 1;
  } else if (!a) {
    zero(&s->page, sizeof(s->page));
    s->page.magic = 0x44505841u;
    s->page.version = 1;
    s->page.width = WIDTH;
    s->page.height = HEIGHT;
    s->page.x = WIDTH / 2;
    s->page.y = HEIGHT / 2;
  }
  void* surface = api->managed_surface(api->context);
  if (!surface) {
    api->mem_free(api->context, s);
    return AX_E_UNAVAILABLE;
  }
  paint(api, surface, s);
  ax_status display_status = aspex_display_present(api);
  for (;;) {
    if (display_status && display_status != AX_E_UNAVAILABLE)
      break;
    ax_u32 key = api->key_wait(30000);
    if (key == AX_KEY_NONE || key == AX_KEY_INTERNAL)
      continue;
    if (key == AX_KEY_ON_C || key == KEY_F6)
      break;
    s->notice = 0;
    if (key == KEY_ONE) {
      (void)plot_original_list(api, s);
    } else if (key == KEY_F1 || key == KEY_F2) {
      ax_u32 mode = key == KEY_F1 ? 1 : 2;
      s->mode = s->mode == mode ? 0 : mode;
      if (s->mode) {
        remember(s);
        mark(s);
      }
    } else if (key == KEY_F3 && s->can_undo) {
      for (ax_u32 i = 0; i < PIXELS; ++i) {
        ax_u8 tmp = s->page.bits[i];
        s->page.bits[i] = s->undo[i];
        s->undo[i] = tmp;
      }
      s->dirty = 1;
    } else if (key == KEY_F4) {
      remember(s);
      zero(s->page.bits, PIXELS);
    } else if (key == KEY_F5) {
      if (!save(api, s)) {
        paint(api, surface, s);
        text(api, surface, 172, 3, "ERROR");
        display_status = aspex_display_present(api);
        continue;
      }
    } else if (key == KEY_UP || key == KEY_DOWN || key == KEY_LEFT || key == KEY_RIGHT) {
      if (s->mode)
        remember(s);
      if (key == KEY_UP && s->page.y)
        --s->page.y;
      if (key == KEY_DOWN && s->page.y < HEIGHT - 1)
        ++s->page.y;
      if (key == KEY_LEFT && s->page.x)
        --s->page.x;
      if (key == KEY_RIGHT && s->page.x < WIDTH - 1)
        ++s->page.x;
      mark(s);
    } else
      continue;
    paint(api, surface, s);
    display_status = aspex_display_present(api);
  }
  /* Exiting does not overwrite a saved page. SAVE is an explicit action. */
  api->managed_redraw(api->context);
  api->mem_free(api->context, s);
  out->kind = AX_RESULT_U32;
  out->value.number = 0;
  return display_status == AX_E_UNAVAILABLE ? AX_OK : display_status;
}
