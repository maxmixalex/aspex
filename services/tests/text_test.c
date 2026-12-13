#include "text19148.h"
#include "stock19148_profile.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

/* Entirely synthetic font data, independently specified as pixel coordinates.
 * No original firmware instructions, font bytes or screenshots are fixtures. */
#define IMAGE_BASE 0x10000u
#define PAGE0 2096u
#define PAGE20 2520u
#define PAGE4E 2944u
#define GLYPHS 4096u
static ax_u8 image_bytes[8192];
static ax_u32 surface[12], original_surface[12];
static ax_u8 pixels[127][256];
static ax_u32 pixel_calls;
static struct ax_text19148_context context;
static struct ax_text_style style = {sizeof(style), 1, 7, AX_TEXT_MISSING_ERROR, 0};
static struct ax_text_rect rect = {sizeof(rect), 0, 0, 256, 127};

static void clear_bytes(void* data, size_t count) {
  /* Test-owned exact extents; portable C has no required Annex K memset_s. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(data, 0, count);
}
static void word(ax_u32 offset, ax_u32 value) {
  for (ax_u32 i = 0; i < 4; ++i)
    image_bytes[offset + i] = (ax_u8)(value >> (8u * i));
}
static void index_entry(ax_u32 page, ax_u32 scalar, ax_u32 value) {
  ax_u32 bits = image_bytes[page + 4u], position = (scalar & 255u) * bits;
  for (ax_u32 i = 0; i < bits; ++i) {
    ax_u32 bit = position + i;
    if (value & (1u << i))
      image_bytes[page + 5u + bit / 8u] |= (ax_u8)(1u << (bit & 7u));
  }
}
static void make_glyph(ax_u32 offset, ax_u32 width, ax_u32 height, ax_u32 advance, ax_i32 left,
                       ax_i32 bottom, ax_u32 bits) {
  ax_u32 packed = width | (height << 5) | ((ax_u32)(left + 2) << 10) |
                  ((ax_u32)(bottom + 4) << 15) | (advance << 19);
  for (ax_u32 i = 0; i < 3; ++i)
    image_bytes[GLYPHS + offset + i] = (ax_u8)(packed >> (8u * i));
  image_bytes[GLYPHS + offset + 3u] = (ax_u8)(bits >> 8);
  image_bytes[GLYPHS + offset + 4u] = (ax_u8)bits;
}
static void pixel(void* borrowed, ax_i32 x, ax_i32 y, ax_u32 shade) {
  assert(borrowed == surface && !surface[6]);
  assert(x >= 0 && x < 256 && y >= 0 && y < 127 && shade <= 7u);
  ++pixel_calls;
  pixels[y][x] = (ax_u8)(shade + 1u);
}
static void reset(void) {
  clear_bytes(image_bytes, sizeof(image_bytes));
  clear_bytes(pixels, sizeof(pixels));
  pixel_calls = 0;
  style = (struct ax_text_style){sizeof(style), 1, 7, AX_TEXT_MISSING_ERROR, 0};
  rect = (struct ax_text_rect){sizeof(rect), 0, 0, 256, 127};
  for (ax_u32 i = 0; i < 2; ++i) {
    ax_u32 font = i * 1040u;
    image_bytes[font] = (ax_u8)(5u + 2u * i);
    image_bytes[font + 1u] = (ax_u8)(3u + 2u * i);
    word(font + 8u, IMAGE_BASE + PAGE0);
    word(font + 8u + 0x20u * 4u, IMAGE_BASE + PAGE20);
    word(font + 8u + 0x4Eu * 4u, IMAGE_BASE + PAGE4E);
  }
  const ax_u32 pages[] = {PAGE0, PAGE20, PAGE4E};
  for (ax_u32 i = 0; i < 3; ++i) {
    word(pages[i], IMAGE_BASE + GLYPHS);
    image_bytes[pages[i] + 4u] = 8;
  }
  /* A: 010 / 101 / 111; ?: 11 / 10 / 01; 中: 111 / 010 / 111. */
  make_glyph(0, 3, 3, 4, 0, 0, 0x5780u);
  make_glyph(8, 2, 3, 3, 0, 0, 0xE400u);
  make_glyph(16, 0, 0, 2, 0, 0, 0);
  make_glyph(24, 3, 1, 4, 0, 0, 0xA000u);
  make_glyph(32, 3, 3, 4, 0, 0, 0xEB80u);
  make_glyph(40, 1, 1, 0, 0, 0, 0x8000u);
  make_glyph(48, 3, 3, 3, -1, 0, 0x5780u);
  make_glyph(56, 5, 1, 2, 0, 0, 0xF800u);
  index_entry(PAGE0, 'A', 1);
  index_entry(PAGE0, '?', 9);
  index_entry(PAGE0, ' ', 17);
  index_entry(PAGE0, '^', 41);
  index_entry(PAGE0, 'j', 49);
  index_entry(PAGE0, 'O', 57);
  index_entry(PAGE20, 0x2026, 25);
  index_entry(PAGE4E, 0x4E2D, 33);
  for (ax_u32 i = 0; i < 12; ++i)
    surface[i] = 0xD000u + i;
  surface[0] = surface[1] = surface[5] = 0;
  surface[2] = AX19148_G0_WIDTH;
  surface[3] = AX19148_G0_HEIGHT;
  surface[4] = 0xDEAD0000u;
  surface[9] = AX19148_G0_STRIDE;
  surface[11] = AX19148_G0_VTABLE;
  for (ax_u32 i = 0; i < 12; ++i)
    original_surface[i] = surface[i];
  const struct ax_text19148_image image = {
      image_bytes, IMAGE_BASE, sizeof(image_bytes), {IMAGE_BASE, IMAGE_BASE + 1040u}};
  assert(ax_text19148_init(&context, &image, surface, pixel) == AX_OK);
}
static void restored(void) {
  assert(!context.active);
  for (ax_u32 i = 0; i < 12; ++i)
    assert(surface[i] == original_surface[i]);
}
static struct ax_text_metrics measured(const char* text, ax_u32 bytes, ax_u32 width) {
  struct ax_text_metrics out = {.size = sizeof(out)};
  assert(ax_text_measure(&context.backend, text, bytes, &style, width, &out) == AX_OK);
  assert(!pixel_calls);
  restored();
  return out;
}
static struct ax_text_metrics drawn(const char* text, ax_u32 bytes) {
  struct ax_text_metrics out = {.size = sizeof(out)};
  assert(ax_text_draw(&context.backend, text, bytes, &style, &rect, &out) == AX_OK);
  restored();
  return out;
}
static void failure(const char* text, ax_u32 bytes, ax_status expected) {
  struct ax_text_metrics out = {.size = sizeof(out), .advance = 0x12345678u};
  struct ax_text_metrics before = out;
  assert(ax_text_draw(&context.backend, text, bytes, &style, &rect, &out) == expected);
  assert(!memcmp(&out, &before, sizeof(out)) && !pixel_calls);
  restored();
}

static void basic_layout(void) {
  reset();
  struct ax_text_font_info info = {.size = sizeof(info)};
  assert(ax_text_font_info(&context.backend, 1, &info) == AX_OK);
  assert(info.line_height == 5 && info.baseline == 3);
  assert(ax_text_font_info(&context.backend, 2, &info) == AX_OK);
  assert(info.line_height == 7 && info.baseline == 5);
  struct ax_text_metrics out = measured("A\xE4\xB8\xAD", 4, 8);
  assert(out.scalar_count == 2 && out.utf16_units == 2 && !out.missing_count);
  assert(out.advance == 8 && out.fit_scalars == 2 && out.fit_bytes == 4);
  assert(out.fit_advance == 8 && out.draw_advance == 8 && !out.flags);
  assert(out.ink_left == 0 && out.ink_top == 0 && out.ink_right == 7 && out.ink_bottom == 3);
  out = drawn("A\xE4\xB8\xAD", 4);
  assert(pixel_calls == 13 && out.advance == 8);
  const ax_u32 expected[][2] = {{1, 0}, {0, 1}, {2, 1}, {0, 2}, {1, 2}, {2, 2}, {4, 0},
                                {5, 0}, {6, 0}, {5, 1}, {4, 2}, {5, 2}, {6, 2}};
  for (ax_u32 i = 0; i < 13; ++i)
    assert(pixels[expected[i][1]][expected[i][0]] == 8);
  reset();
  style.font = 2;
  drawn("A", 1);
  assert(pixel_calls == 6 && pixels[2][1] && !pixels[0][1]);
  reset();
  drawn("^", 1); /* Visible ink with zero advance must still be painted. */
  assert(pixel_calls == 1 && pixels[2][0]);
  reset();
  out = drawn("j", 1); /* Negative bearings are clipped at the caller rectangle. */
  assert(pixel_calls == 4 && out.ink_left == -1 && out.ink_right == 2 && out.advance == 3);
}

static void truncation_and_clip(void) {
  reset();
  style.flags = AX_TEXT_ELLIPSIS;
  rect.width = 8;
  struct ax_text_metrics out = drawn("A\xE4\xB8\xAD"
                                     "A",
                                     5);
  assert(out.advance == 12 && out.fit_scalars == 1 && out.fit_bytes == 1);
  assert(out.fit_advance == 4 && out.draw_advance == 8 && out.flags == 3);
  assert(pixel_calls == 8 && pixels[2][4] && pixels[2][6]);
  reset();
  rect.width = 4;
  out = drawn("\xE4\xB8\xAD"
              "A",
              4);
  assert(out.fit_bytes == 3 && out.fit_scalars == 1 && out.flags == AX_TEXT_TRUNCATED);
  assert(pixel_calls == 7);
  reset();
  style.flags = AX_TEXT_ELLIPSIS;
  rect.width = 3;
  out = drawn("AA", 2);
  assert(!out.fit_scalars && !out.draw_advance && out.flags == AX_TEXT_TRUNCATED);
  assert(!pixel_calls);
  reset();
  rect.x = rect.y = -1;
  rect.width = 4;
  rect.height = 3;
  drawn("A", 1);
  assert(pixel_calls == 3 && pixels[0][1] && pixels[1][0] && pixels[1][1]);
  reset();
  rect.x = 255;
  drawn("A", 1);
  assert(pixel_calls == 2 && pixels[1][255] && pixels[2][255]);
  reset();
  rect.x = 300;
  drawn("A", 1);
  assert(!pixel_calls);
  reset();
  rect.width = 0;
  drawn("A", 1);
  assert(!pixel_calls);
  reset();
  rect.width = 4;
  out = drawn("O", 1); /* Ink overhang, even though the advance fits. */
  assert(out.advance == 2 && out.ink_right == 5 && !out.fit_scalars && out.flags == 1);
  assert(!pixel_calls);
}

static void input_policy_and_limits(void) {
  reset();
  failure("A\xF0\x9F", 3, AX_E_ARGUMENT);
  failure("A\xC0\x80", 3, AX_E_ARGUMENT);
  failure("A\0A", 3, AX_E_ARGUMENT);
  failure("A\n", 2, AX_E_ARGUMENT);
  failure("A\t", 2, AX_E_ARGUMENT);
  failure("A\xC2\x80", 3, AX_E_ARGUMENT);
  failure("A\xF0\x9F\x98\x80", 5, AX_E_NOT_FOUND);
  rect.width = 0;
  failure("A\xF0\x9F", 3, AX_E_ARGUMENT); /* Hidden suffix still validated. */
  reset();
  style.missing = AX_TEXT_MISSING_QUESTION;
  struct ax_text_metrics out = measured("A\xF0\x9F\x98\x80", 5, 100);
  assert(out.scalar_count == 2 && out.utf16_units == 3 && out.missing_count == 1);
  assert(out.advance == 7 && out.fit_bytes == 5);
  out = measured("A\xF0\x9F\x98\x80", 5, 4);
  assert(out.fit_bytes == 1 && out.missing_count == 1 && out.flags == AX_TEXT_TRUNCATED);
  drawn("A\xF0\x9F\x98\x80", 5);
  assert(pixel_calls == 10);
  reset();
  char ascii[256];
  for (ax_u32 i = 0; i < sizeof(ascii); ++i)
    ascii[i] = 'A';
  out = measured(ascii, 255, 1020);
  assert(out.scalar_count == 255 && out.utf16_units == 255 && out.advance == 1020);
  failure(ascii, 256, AX_E_RANGE);
  char supplementary[1024];
  for (ax_u32 i = 0; i < 256; ++i) {
    supplementary[i * 4] = (char)0xF0;
    supplementary[i * 4 + 1] = (char)0x9F;
    supplementary[i * 4 + 2] = (char)0x98;
    supplementary[i * 4 + 3] = (char)0x80;
  }
  style.missing = AX_TEXT_MISSING_QUESTION;
  out = measured(supplementary, 1020, 1020);
  assert(out.scalar_count == 255 && out.utf16_units == 510 && out.missing_count == 255);
  assert(out.fit_bytes == 1020 && out.advance == 765);
  failure(supplementary, sizeof(supplementary), AX_E_RANGE);
  out = measured(0, 0, 0);
  assert(!out.scalar_count && !out.utf16_units && !out.advance);
  failure(0, 1, AX_E_ARGUMENT);
}

static ax_status (*saved_glyph)(void*, ax_u32, ax_u32, struct ax_text_glyph*);
static ax_status fail_active(void* opaque, ax_u32 font, ax_u32 scalar,
                             struct ax_text_glyph* glyph) {
  const struct ax_text19148_context* owner = opaque;
  return owner->active && scalar == '?' ? AX_E_IO : saved_glyph(opaque, font, scalar, glyph);
}
static void backend_and_owner_failures(void) {
  reset();
  style.font = 0;
  failure("A", 1, AX_E_ARGUMENT);
  style.font = 3;
  failure("A", 1, AX_E_ARGUMENT);
  style.font = 1;
  style.shade = 8;
  failure("A", 1, AX_E_ARGUMENT);
  style.shade = 7;
  rect.x = 0x7FFFFFFF;
  failure("A", 1, AX_E_RANGE);
  rect.x = 0;
  rect.width = 0x80000000u;
  failure("A", 1, AX_E_RANGE);
  reset();
  context.image.bytes = GLYPHS + 4u; /* A needs a 3-byte header plus 2 bitmap bytes. */
  failure("A", 1, AX_E_FIRMWARE);
  reset();
  word(8, 0xFFFFFFFEu);
  failure("A", 1, AX_E_FIRMWARE);
  reset();
  image_bytes[PAGE0 + 4u] = 0;
  failure("A", 1, AX_E_FIRMWARE);
  reset();
  image_bytes[PAGE0 + 4u] = 17;
  failure("A", 1, AX_E_FIRMWARE);
  reset();
  clear_bytes(image_bytes + PAGE0 + 5u, 416);
  image_bytes[PAGE0 + 4u] = 13; /* Cross-byte 13-bit indices, as in stock pages. */
  index_entry(PAGE0, 'A', 1);
  drawn("A", 1);
  assert(pixel_calls == 6);
  reset();
  context.stock_pixel = 0;
  failure("A", 1, AX_E_UNAVAILABLE);
  reset();
  surface[5] = original_surface[5] = 1; /* Only root G0 is accepted; no parent traversal. */
  failure("A", 1, AX_E_FIRMWARE);
  reset();
  context.active = 1;
  struct ax_text_metrics out = {.size = sizeof(out), .advance = 0xABCDEFu};
  assert(ax_text_draw(&context.backend, "A", 1, &style, &rect, &out) == AX_E_BUSY);
  assert(context.active && surface[6] == original_surface[6] && !pixel_calls);
  context.active = 0;
  reset();
  saved_glyph = context.backend.glyph;
  context.backend.glyph = fail_active;
  assert(ax_text_draw(&context.backend, "A?", 2, &style, &rect, &out) == AX_E_IO);
  assert(pixel_calls == 6 && out.advance == 0xABCDEFu);
  restored();
}

int main(void) {
  basic_layout();
  truncation_and_clip();
  input_policy_and_limits();
  backend_and_owner_failures();
  puts("text: synthetic glyphs, Unicode bounds, layout, clipping and owner restoration passed");
  return 0;
}
