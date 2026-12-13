#include "text_services.h"
#include "aspex_unicode.h"

struct text_plan {
  ax_u16 text[AX_TEXT_MAX_UTF16 + 1u];
  struct ax_text_metrics metrics;
  struct ax_text_glyph ellipsis;
};
struct text_clip {
  ax_i32 left, top, right, bottom;
};

static ax_status valid_font(const struct ax_text_backend* backend, ax_u32 font,
                            struct ax_text_font_info* info) {
  if (!backend || !backend->font_info || !backend->glyph || font < 1u || font > 2u)
    return AX_E_ARGUMENT;
  *info = (struct ax_text_font_info){.size = sizeof(*info)};
  ax_status status = backend->font_info(backend->context, font, info);
  if (status != AX_OK)
    return status;
  return info->font == font && info->line_height > 0u && info->line_height <= 31u &&
                 info->baseline <= info->line_height
             ? AX_OK
             : AX_E_FIRMWARE;
}

ax_status ax_text_font_info(const struct ax_text_backend* backend, ax_u32 font,
                            struct ax_text_font_info* out) {
  if (!out || out->size < sizeof(*out))
    return AX_E_ARGUMENT;
  struct ax_text_font_info info;
  ax_status status = valid_font(backend, font, &info);
  if (status == AX_OK) {
    info.size = sizeof(info);
    *out = info;
  }
  return status;
}

static ax_status checked_glyph(const struct ax_text_backend* backend, ax_u32 font, ax_u32 scalar,
                               struct ax_text_glyph* glyph) {
  ax_status status = backend->glyph(backend->context, font, scalar, glyph);
  if (status != AX_OK)
    return status;
  if (glyph->width > 31u || glyph->height > 31u || glyph->advance > 31u || glyph->left < -32 ||
      glyph->left > 32 || glyph->top < -64 || glyph->top > 64)
    return AX_E_FIRMWARE;
  ax_u32 required = (glyph->width * glyph->height + 7u) / 8u;
  return glyph->bytes >= required && (!required || glyph->bits) ? AX_OK : AX_E_FIRMWARE;
}

static ax_status resolved_glyph(const struct ax_text_backend* backend,
                                const struct ax_text_style* style, ax_u32 scalar,
                                struct ax_text_glyph* glyph, ax_u32* missing) {
  ax_status status = checked_glyph(backend, style->font, scalar, glyph);
  *missing = 0;
  if (status != AX_E_NOT_FOUND)
    return status;
  *missing = 1;
  if (style->missing == AX_TEXT_MISSING_ERROR)
    return AX_E_NOT_FOUND;
  return checked_glyph(backend, style->font, '?', glyph);
}

static ax_i32 glyph_right(ax_u32 advance, const struct ax_text_glyph* glyph) {
  return (ax_i32)advance + glyph->left + (ax_i32)glyph->width;
}

static ax_u32 glyph_extent(const struct ax_text_glyph* glyph) {
  ax_i32 right = glyph_right(0, glyph);
  return right > (ax_i32)glyph->advance ? (ax_u32)right : glyph->advance;
}

static ax_status prepare(const struct ax_text_backend* backend, const char* text, ax_u32 bytes,
                         const struct ax_text_style* style, ax_u32 width, struct text_plan* plan) {
  if ((!text && bytes) || !style || style->size < sizeof(*style) || style->shade > 7u ||
      style->missing > AX_TEXT_MISSING_QUESTION || (style->flags & ~AX_TEXT_ELLIPSIS))
    return AX_E_ARGUMENT;
  if (bytes > AX_TEXT_MAX_BYTES || width > 0x7FFFFFFFu)
    return AX_E_RANGE;
  struct ax_text_font_info font;
  ax_status status = valid_font(backend, style->font, &font);
  if (status != AX_OK)
    return status;
  struct ax_text_metrics* m = &plan->metrics;
  *m = (struct ax_text_metrics){.size = sizeof(*m)};
  ax_u32 at = 0, have_ink = 0;
  while (at < bytes) {
    ax_u32 scalar, consumed, units;
    status = aspex_utf8_decode(text + at, bytes - at, &scalar, &consumed);
    if (status != AX_OK)
      return status;
    if (scalar < 32u || (scalar >= 127u && scalar < 160u))
      return AX_E_ARGUMENT;
    if (m->scalar_count == AX_TEXT_MAX_SCALARS)
      return AX_E_RANGE;
    struct ax_text_glyph glyph;
    ax_u32 missing;
    status = resolved_glyph(backend, style, scalar, &glyph, &missing);
    if (status != AX_OK)
      return status;
    status = aspex_utf16_encode(scalar, plan->text + m->utf16_units,
                                AX_TEXT_MAX_UTF16 - m->utf16_units, &units);
    if (status != AX_OK)
      return status;
    if (glyph.width && glyph.height) {
      ax_i32 left = (ax_i32)m->advance + glyph.left;
      ax_i32 right = glyph_right(m->advance, &glyph);
      ax_i32 bottom = glyph.top + (ax_i32)glyph.height;
      if (!have_ink || left < m->ink_left)
        m->ink_left = left;
      if (!have_ink || right > m->ink_right)
        m->ink_right = right;
      if (!have_ink || glyph.top < m->ink_top)
        m->ink_top = glyph.top;
      if (!have_ink || bottom > m->ink_bottom)
        m->ink_bottom = bottom;
      have_ink = 1;
    }
    m->advance += glyph.advance; /* At most 255 * 31; never a signed overflow. */
    m->missing_count += missing;
    m->utf16_units += units;
    ++m->scalar_count;
    at += consumed;
  }
  plan->text[m->utf16_units] = 0;
  ax_u32 reserve = 0;
  if (m->advance > width || m->ink_right > (ax_i32)width) {
    m->flags = AX_TEXT_TRUNCATED;
    if (style->flags & AX_TEXT_ELLIPSIS) {
      status = checked_glyph(backend, style->font, 0x2026u, &plan->ellipsis);
      if (status != AX_OK)
        return status;
      reserve = glyph_extent(&plan->ellipsis);
      if (reserve > width)
        return AX_OK; /* Even the ellipsis does not fit: explicit empty prefix. */
      m->flags |= AX_TEXT_USED_ELLIPSIS;
    }
  }
  at = 0;
  ax_i32 ink_right = 0;
  while (at < m->utf16_units) {
    ax_u32 scalar, units, missing;
    status = aspex_utf16_decode(plan->text + at, m->utf16_units - at, &scalar, &units);
    if (status != AX_OK)
      return status;
    struct ax_text_glyph glyph;
    status = resolved_glyph(backend, style, scalar, &glyph, &missing);
    if (status != AX_OK)
      return status;
    ax_u32 advance = m->fit_advance + glyph.advance;
    ax_i32 right = glyph.width && glyph.height ? glyph_right(m->fit_advance, &glyph) : 0;
    if (right < ink_right)
      right = ink_right;
    if (advance > width - reserve || right > (ax_i32)(width - reserve))
      break;
    m->fit_advance = advance;
    ink_right = right;
    m->fit_bytes += scalar < 0x80u ? 1u : scalar < 0x800u ? 2u : scalar < 0x10000u ? 3u : 4u;
    ++m->fit_scalars;
    at += units;
  }
  m->draw_advance = m->fit_advance;
  if (m->flags & AX_TEXT_USED_ELLIPSIS)
    m->draw_advance += plan->ellipsis.advance;
  return AX_OK;
}

ax_status ax_text_measure(const struct ax_text_backend* backend, const char* text, ax_u32 bytes,
                          const struct ax_text_style* style, ax_u32 width,
                          struct ax_text_metrics* out) {
  if (!out || out->size < sizeof(*out))
    return AX_E_ARGUMENT;
  struct text_plan plan;
  ax_status status = prepare(backend, text, bytes, style, width, &plan);
  if (status == AX_OK)
    *out = plan.metrics;
  return status;
}

static ax_status clip_rect(const struct ax_text_backend* backend, const struct ax_text_rect* rect,
                           struct text_clip* clip) {
  if (!backend || !backend->begin || !backend->pixel || !backend->end || !rect ||
      rect->size < sizeof(*rect) || !backend->canvas_width || !backend->canvas_height)
    return AX_E_ARGUMENT;
  if (rect->width > 0x7FFFFFFFu || rect->height > 0x7FFFFFFFu ||
      backend->canvas_width > 0x7FFFFFFFu || backend->canvas_height > 0x7FFFFFFFu)
    return AX_E_RANGE;
  long long right = (long long)rect->x + rect->width;
  long long bottom = (long long)rect->y + rect->height;
  if (right > 0x7FFFFFFFLL || bottom > 0x7FFFFFFFLL)
    return AX_E_RANGE;
  clip->left = rect->x < 0 ? 0 : rect->x;
  clip->top = rect->y < 0 ? 0 : rect->y;
  clip->right = right > backend->canvas_width ? (ax_i32)backend->canvas_width : (ax_i32)right;
  clip->bottom = bottom > backend->canvas_height ? (ax_i32)backend->canvas_height : (ax_i32)bottom;
  return AX_OK;
}

static void blit(const struct ax_text_backend* backend, const struct ax_text_glyph* glyph,
                 long long x, long long y, ax_u32 shade, const struct text_clip* clip) {
  for (ax_u32 row = 0; row < glyph->height; ++row)
    for (ax_u32 column = 0; column < glyph->width; ++column) {
      long long px = x + glyph->left + column, py = y + glyph->top + row;
      if (px < clip->left || px >= clip->right || py < clip->top || py >= clip->bottom)
        continue;
      ax_u32 bit = row * glyph->width + column;
      if (glyph->bits[bit / 8u] & (0x80u >> (bit & 7u)))
        backend->pixel(backend->context, (ax_i32)px, (ax_i32)py, shade);
    }
}

ax_status ax_text_draw(const struct ax_text_backend* backend, const char* text, ax_u32 bytes,
                       const struct ax_text_style* style, const struct ax_text_rect* rect,
                       struct ax_text_metrics* out) {
  if (!out || out->size < sizeof(*out))
    return AX_E_ARGUMENT;
  struct text_clip clip;
  ax_status status = clip_rect(backend, rect, &clip);
  if (status != AX_OK)
    return status;
  struct text_plan plan;
  status = prepare(backend, text, bytes, style, rect->width, &plan);
  if (status != AX_OK)
    return status;
  if (clip.left >= clip.right || clip.top >= clip.bottom ||
      (!plan.metrics.fit_scalars && !(plan.metrics.flags & AX_TEXT_USED_ELLIPSIS))) {
    *out = plan.metrics;
    return AX_OK;
  }
  status = backend->begin(backend->context);
  if (status != AX_OK)
    return status;
  ax_u32 at = 0, advance = 0;
  for (ax_u32 count = 0; count < plan.metrics.fit_scalars; ++count) {
    ax_u32 scalar, units, missing;
    status = aspex_utf16_decode(plan.text + at, plan.metrics.utf16_units - at, &scalar, &units);
    if (status != AX_OK)
      break;
    struct ax_text_glyph glyph;
    status = resolved_glyph(backend, style, scalar, &glyph, &missing);
    if (status != AX_OK)
      break;
    blit(backend, &glyph, (long long)rect->x + advance, rect->y, style->shade, &clip);
    advance += glyph.advance;
    at += units;
  }
  if (status == AX_OK && (plan.metrics.flags & AX_TEXT_USED_ELLIPSIS))
    blit(backend, &plan.ellipsis, (long long)rect->x + advance, rect->y, style->shade, &clip);
  backend->end(backend->context);
  if (status == AX_OK)
    *out = plan.metrics;
  return status;
}
