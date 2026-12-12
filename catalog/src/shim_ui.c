#include "stock_profile.h"
#include "ax_catalog.h"
#include "aspex_boot.h"
#include "stock_memory.h"

/* These UI callbacks are permanent. Neither a widget nor an App object may
 * retain a callback or text pointer into a temporary AXRT allocation. */
static uint8_t* stock_manager(void) {
  return ax_catalog_stock_manager();
}

#define CATALOG_VIEW_BYTES 412u
#define CATALOG_CACHE_MAGIC 0x43565841u /* AXVC */
#define CATALOG_CACHE_UNKNOWN UINT32_MAX
struct view_cache {
  uint32_t magic, runtime_state;
};
/* The exact Apps factory allocation is extended by this small tail. The
 * original widget owns and frees the whole block; no mutable Bootstrap
 * global, permanent heap pointer or AXRT callback is retained. */
uintptr_t ax_catalog_view_factory(void) {
  /* The original factory builds its sorted directory before allocating the
   * widget. Registering in the allocation veneer would leave that directory
   * one element shorter than the original manager's count. */
  (void)ax_platform_entry_ensure();
  return ((uintptr_t (*)(void))AX_STOCK(CATALOG_VIEW_FACTORY))();
}
void* ax_catalog_view_allocate(void) {
  uint8_t* widget = ax_stock_allocate(CATALOG_VIEW_BYTES + sizeof(struct view_cache));
  if (widget) {
    struct view_cache* cache = (struct view_cache*)(widget + CATALOG_VIEW_BYTES);
    *cache = (struct view_cache){CATALOG_CACHE_MAGIC, CATALOG_CACHE_UNKNOWN};
  }
  return widget;
}
static struct view_cache* view_cache(void* widget) {
  /* This descriptor is referenced only by the patched Apps factory. Other
   * original widgets keep their unmodified allocations and are never read
   * beyond their original layout. */
  if (!widget ||
      *(const void**)((uint8_t*)widget + 0xB8) != (const void*)AX_STOCK(CATALOG_VIEW_DESCRIPTOR))
    return 0;
  struct view_cache* cache = (struct view_cache*)((uint8_t*)widget + CATALOG_VIEW_BYTES);
  return cache->magic == CATALOG_CACHE_MAGIC ? cache : 0;
}
void ax_catalog_invalidate_view(void) {
  void* surface = ax_catalog_stock_surface();
  void* widget = surface ? ((void* (*)(void*))AX_STOCK(UI_CURRENT_CHOOSE))(surface) : 0;
  struct view_cache* cache = view_cache(widget);
  if (cache)
    cache->runtime_state = CATALOG_CACHE_UNKNOWN;
}
static uint32_t runtime_state(void* widget) {
  struct view_cache* cache = view_cache(widget);
  if (!cache)
    return ax_boot_catalog_state();
  if (cache->runtime_state == CATALOG_CACHE_UNKNOWN)
    cache->runtime_state = ax_boot_catalog_state();
  return cache->runtime_state;
}

struct ax_catalog_body* ax_catalog_load_body(struct ax_stock_app* app) {
  if (!app || app->meta.type != AX_CATALOG_TYPE)
    return 0;
  if (!app->meta.body) {
    uint32_t angle = app->meta.angle, format = app->meta.format;
    uint32_t digits = app->meta.digits, complex_mode = app->meta.complex_mode;
    ((void (*)(struct ax_stock_app*))AX_STOCK(APP_LOAD_BODY))(app);
    app->meta.angle = angle;
    app->meta.format = format;
    app->meta.digits = digits;
    app->meta.complex_mode = complex_mode;
  }
  struct ax_catalog_body* body = app->meta.body;
  return body && ax_catalog_body_valid(body, body->bytes) ? body : 0;
}

static uint32_t append_ascii(uint16_t* out, uint32_t at, const char* text) {
  while (*text && at < 127)
    out[at++] = (uint8_t)*text++;
  out[at] = 0;
  return at;
}
static uint32_t append_number(uint16_t* out, uint32_t at, uint32_t value) {
  static const uint32_t places[] = {1000000000u, 100000000u, 10000000u, 1000000u, 100000u,
                                    10000u,      1000u,      100u,      10u,      1u};
  int started = 0;
  for (uint32_t i = 0; i < 10; ++i) {
    uint32_t digit = 0;
    while (value >= places[i]) {
      value -= places[i];
      ++digit;
    }
    if (digit || started || i == 9) {
      if (at < 127)
        out[at++] = (uint16_t)('0' + digit);
      started = 1;
    }
  }
  out[at] = 0;
  return at;
}

void ax_catalog_message(const char* message, int32_t status) {
  void* surface = ax_catalog_stock_surface();
  if (!surface)
    return;
  /* Original message-widget constructor copies at most127 UTF-16 units
   * into its own400-byte object before returning (stock10D46E). */
  void* widget = ax_stock_allocate(400);
  if (!widget)
    return;
  uint16_t text[128];
  uint32_t n = append_ascii(text, 0, message);
  if (status) {
    n = append_ascii(text, n, "\nStatus: ");
    if (status < 0)
      n = append_ascii(text, n, "-");
    append_number(text, n, status < 0 ? 0u - (uint32_t)status : (uint32_t)status);
  }
  ((void* (*)(void*, void*, const uint16_t*, const uint16_t*, const void*, void*, uint32_t,
              uint32_t))AX_STOCK(MESSAGE_WIDGET))(widget, surface, text, 0,
                                                  (const void*)AX_STOCK(MESSAGE_FONT), 0, 0, 1);
}

static struct ax_stock_app* app_at(uint32_t index) {
  uint8_t* manager = stock_manager();
  if (!manager)
    return 0;
  if (index >= *(uint32_t*)(manager + 0x370))
    return 0;
  struct ax_stock_app** apps =
      *(struct ax_stock_app***)(manager + (*(uint32_t*)(manager + 0x374) ? 0x178 : 0x1c));
  return apps ? apps[index] : 0;
}
void ax_catalog_refresh_view(void) {
  uint8_t* manager = stock_manager();
  void* surface = ax_catalog_stock_surface();
  if (!manager || !surface)
    return;
  uint8_t* widget = ((void* (*)(void*))AX_STOCK(UI_CURRENT_CHOOSE))(surface);
  if (!widget || *(const void**)(widget + 0xB8) != (const void*)AX_STOCK(CATALOG_VIEW_DESCRIPTOR))
    return;
  uint32_t count = *(uint32_t*)(manager + 0x370), cached = *(uint32_t*)(widget + 0x78);
  uint32_t mode = *(uint32_t*)(manager + 0x374);
  if (count == cached || mode > 2)
    return;
  /* A cold-restored original widget may predate the platform registration.
   * Its 412-byte original layout is sufficient here: do not read our extended
   * allocation's optional cache tail. Preserve the selected original object
   * while rebuilding a stale sorted directory with the original UI routine. */
  uint32_t selected = *(uint32_t*)(widget + 0x64);
  struct ax_stock_app* app = selected < cached ? app_at(selected) : 0;
  if (mode) {
    ((void (*)(void))AX_STOCK(CATALOG_SORT))();
    if (app)
      for (uint32_t index = 0; index < count; ++index)
        if (app_at(index) == app) {
          *(uint32_t*)(widget + 0x64) = index;
          break;
        }
  }
  /* This recalculates the live row count, visible rows, scroll indicator and
   * selection bounds together. It neither reloads an App nor opens a file. */
  ((void (*)(void*))AX_STOCK(CATALOG_ROWS_REFRESH))(widget);
}
static const uint8_t* icon_field(const struct ax_catalog_body* body, uint32_t* width,
                                 uint32_t* height) {
  if (!body)
    return 0;
  const uint8_t* metadata = (const uint8_t*)(body + 1);
  uint32_t at = 0;
  while (at < body->metadata_bytes) {
    uint32_t remain = body->metadata_bytes - at;
    if (remain < 8)
      return 0;
    const uint8_t* p = metadata + at;
    uint32_t type = (uint32_t)p[0] | ((uint32_t)p[1] << 8), bytes = *(const uint32_t*)(p + 4);
    if (bytes > remain - 8 || bytes > UINT32_MAX - 3)
      return 0;
    if (type == 3) {
      if (bytes < 8)
        return 0;
      *width = (uint32_t)p[8] | ((uint32_t)p[9] << 8);
      *height = (uint32_t)p[10] | ((uint32_t)p[11] << 8);
      if (!*width || !*height || *(const uint32_t*)(p + 12) != 1 ||
          bytes - 8 != ((*width + 7u) >> 3) * (*height))
        return 0;
      return p + 16;
    }
    uint32_t padded = (bytes + 3u) & ~3u;
    if (padded > remain - 8)
      return 0;
    at += 8 + padded;
  }
  return 0;
}

int ax_catalog_draw_row(void* widget, uint32_t index, uintptr_t opaque2, uintptr_t opaque3,
                        void* surface, int32_t x, int32_t y, int32_t width, int32_t* height,
                        uint32_t selected) {
  struct ax_stock_app* app = app_at(index);
  if (!app || app->meta.type != AX_CATALOG_TYPE || !surface || !height || width < 32 ||
      width > 512 || *height < 1 || *height > 127)
    return ((int (*)(void*, uint32_t, uintptr_t, uintptr_t, void*, int32_t, int32_t, int32_t,
                     int32_t*, uint32_t))AX_STOCK(CATALOG_DRAW_ROW))(
        widget, index, opaque2, opaque3, surface, x, y, width, height, selected);
  struct ax_catalog_body* body = ax_catalog_load_body(app);
  uint32_t foreground = selected ? 0u : 7u, background = selected ? 7u : 0u;
  ((void (*)(void*, int32_t, int32_t, int32_t, int32_t, uint32_t, uint32_t))AX_STOCK(
      FILL_RECTANGLE))(surface, 0, y, width + 2, *height, background, background);
  uint32_t w = 0, h = 0;
  const uint8_t* bits = icon_field(body, &w, &h);
  uint32_t side = (uint32_t)*height;
  if (side > 16)
    side = 16;
  uint32_t shift = 0;
  if (bits)
    while ((w >> shift) > side || (h >> shift) > side)
      ++shift;
  uint32_t dw = bits ? (w >> shift) : side, dh = bits ? (h >> shift) : side;
  if (!dw)
    dw = 1;
  if (!dh)
    dh = 1;
  for (uint32_t row = 0; row < dh; ++row)
    for (uint32_t col = 0; col < dw; ++col) {
      uint32_t ink;
      if (bits) {
        uint32_t px = col << shift, py = row << shift;
        ink = (bits[py * ((w + 7u) >> 3) + (px >> 3)] >> (px & 7u)) & 1u;
      } else
        ink = !row || !col || row + 1 == dh || col + 1 == dw || row == col;
      if (ink)
        ((void (*)(void*, int32_t, int32_t, uint32_t))AX_STOCK(PIXEL))(
            surface, 2 + (int32_t)col, y + (*height - (int32_t)dh) / 2 + (int32_t)row, foreground);
    }
  uint32_t name_width = ((uint32_t)width * 200u) >> 8;
  if (name_width > 22)
    name_width -= 22;
  else
    name_width = 0;
  uint32_t name_format = (selected ? 0x0FE0C200u : 0x0FE0CE00u) + name_width;
  ((int (*)(void*, const uint16_t*, int32_t, int32_t, uint32_t, uint32_t))AX_STOCK(DRAW_TEXT))(
      surface, app->name, 22, y, name_format, 0);
  uint16_t label[128];
  uint32_t n = 0;
  if (!body)
    n = append_ascii(label, 0, "INVALID");
  else if (!(body->state & AX_CATALOG_ENABLED))
    n = append_ascii(label, 0, "OFF");
  else if (body->app_id != AX_PLATFORM_APP_ID && runtime_state(widget) != AX_BOOT_ACTIVE)
    n = append_ascii(label, 0, "NO RT");
  else {
    uint32_t version =
        body->app_id == AX_PLATFORM_APP_ID ? AX_PLATFORM_DISPLAY_VERSION : body->app_version;
    n = append_number(label, 0, version >> 16);
    label[n++] = '.';
    n = append_number(label, n, (version >> 8) & 255u);
    label[n++] = '.';
    n = append_number(label, n, version & 255u);
    label[n] = 0;
  }
  (void)n;
  ((int (*)(void*, const uint16_t*, int32_t, int32_t, uint32_t, uint32_t))AX_STOCK(DRAW_TEXT))(
      surface, label, width, y, 0x41100232u + ((foreground & 6u) << 9), 0);
  return 1;
}
