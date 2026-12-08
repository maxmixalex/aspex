#include "graphics19148.h"
#include "stock19148_profile.h"
#include <limits.h>
#include <stdint.h>
#ifndef AX_GRAPHICS_ARM_FIXTURE
#include <stdio.h>
#endif

#define PIXEL_BYTES (86u * 127u)
static ax_u32 prefix[12];
_Alignas(8) static ax_u8 pixels[PIXEL_BYTES + 32], expected[PIXEL_BYTES], source[65536];
static struct ax_service_scope scope;
static struct ax_graphics_binding binding;
static ax_status borrow_error, release_error;
static ax_u32 loan_mode, borrows, releases, saved_child = 0xdeadbeefu;
ax_u32 fixture_checks, fixture_failure, fixture_random_cases, fixture_gray8_positions;
static ax_u32 random_state = 0x84213975u;
#define CHECK(test)                                                                                \
  do {                                                                                             \
    ++fixture_checks;                                                                              \
    if (!(test)) {                                                                                 \
      fixture_failure = __LINE__;                                                                  \
      return 1;                                                                                    \
    }                                                                                              \
  } while (0)

static ax_u32 random_word(void) {
  random_state = random_state * 1664525u + 1013904223u;
  return random_state;
}
static void copy(ax_u8* d, const ax_u8* s, ax_u32 n) {
  for (ax_u32 i = 0; i < n; ++i)
    d[i] = s[i];
}
static int equal(const ax_u8* a, const ax_u8* b, ax_u32 n) {
  for (ax_u32 i = 0; i < n; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static ax_status borrow(void* context, struct ax_service_scope* owner,
                        struct ax_graphics19148_lease* lease) {
  ++borrows;
  if (context != &scope || owner != &scope || borrow_error)
    return AX_E_IO;
  *lease =
      (struct ax_graphics19148_lease){prefix, sizeof(prefix), pixels + 16, PIXEL_BYTES, &scope};
  if (loan_mode == 1)
    lease->prefix_bytes = 47;
  if (loan_mode == 2)
    lease->prefix = (void*)0;
  if (loan_mode == 3)
    lease->pixel_bytes = PIXEL_BYTES - 1;
  if (loan_mode == 4)
    // Deliberately invalid extent; validation must reject it before dereferencing.
    // NOLINTNEXTLINE(performance-no-int-to-ptr)
    lease->pixels = (ax_u8*)(uintptr_t)(UINTPTR_MAX - 15u);
  if (loan_mode == 5)
    lease->prefix = (volatile ax_u32*)((ax_u8*)prefix + 1);
  if (loan_mode == 6)
    // Deliberately invalid extent; validation must reject it before dereferencing.
    // NOLINTNEXTLINE(performance-no-int-to-ptr)
    lease->prefix = (volatile ax_u32*)(uintptr_t)(UINTPTR_MAX - 15u);
  if (loan_mode == 7)
    lease->pixels = (ax_u8*)prefix;
  if (loan_mode == 8)
    lease->pixels = (void*)0;
  return AX_OK;
}
static ax_status release(void* context, struct ax_service_scope* owner,
                         const struct ax_graphics19148_lease* lease) {
  ++releases;
  if (context != &scope || owner != &scope || lease->token != &scope || prefix[6] != saved_child)
    return AX_E_HANDLE;
  return release_error;
}
static const struct ax_graphics19148_broker broker = {sizeof(broker), borrow, release};
static void initialize_pixels(void) {
  for (ax_u32 i = 0; i < sizeof(pixels); ++i)
    pixels[i] = (ax_u8)random_word();
  for (ax_u32 i = 0; i < sizeof(source); ++i)
    source[i] = (ax_u8)random_word();
  copy(expected, pixels + 16, PIXEL_BYTES);
}
static void reference(const struct ax_graphics_blit* r) {
  for (ax_u32 y = 0; y < 127; ++y)
    for (ax_u32 x = 0; x < 256; ++x) {
      int64_t ox = (int64_t)x - r->destination_x, oy = (int64_t)y - r->destination_y;
      int64_t sx = (int64_t)r->source.x + ox, sy = (int64_t)r->source.y + oy;
      if (ox < 0 || oy < 0 || (uint64_t)ox >= r->source.width || (uint64_t)oy >= r->source.height ||
          sx < 0 || sy < 0 || (uint64_t)sx >= r->image.width || (uint64_t)sy >= r->image.height)
        continue;
      const ax_u8* row = r->image.pixels + (ax_u32)sy * r->image.stride;
      const ax_u32 panel_codes[] = {0, 2, 4, 7};
      ax_u32 value = r->image.format == AX_GRAPHICS_GRAY8
                         ? panel_codes[((ax_u32)row[sx] * 3u + 127u) / 255u]
                     : (row[(ax_u32)sx / 8u] & (0x80u >> ((ax_u32)sx & 7u))) ? 7u
                                                                             : 0u;
      int shift = x % 3u == 0 ? 5 : x % 3u == 1 ? 2 : -1;
      ax_u32 mask = (7u << (shift + 8)) >> 8, shade = (value << (shift + 8)) >> 8;
      ax_u32 at = y * 86u + x / 3u;
      expected[at] = (ax_u8)((expected[at] & ~mask) | shade);
    }
}
static int trial(struct ax_graphics_blit* r) {
  ax_u8 guard_before[16], guard_after[16];
  copy(guard_before, pixels, 16);
  copy(guard_after, pixels + 16 + PIXEL_BYTES, 16);
  reference(r);
  CHECK(ax_graphics_services.submit(&binding, r) == AX_OK);
  CHECK(equal(expected, pixels + 16, PIXEL_BYTES));
  CHECK(equal(guard_before, pixels, 16));
  CHECK(equal(guard_after, pixels + 16 + PIXEL_BYTES, 16));
  CHECK(prefix[6] == saved_child);
  return 0;
}
static ax_i32 panel_level(ax_u8 packed, ax_u32 position) {
  if (position == 2)
    return packed & 3u;
  ax_u32 code = position ? (packed >> 2) & 7u : packed >> 5;
  switch (code) {
  case 0:
    return 0;
  case 2:
    return 1;
  case 4:
    return 2;
  case 7:
    return 3;
  default:
    return -1; /* Reserved code, never a shade. */
  }
}
int fixture_run(void) {
  CHECK((uintptr_t)(pixels + 16) <= UINT32_MAX);
  ax_resource_scope_begin(&scope, 0x47584631u, (void*)0);
  prefix[2] = 256;
  prefix[3] = 127;
  prefix[4] = (ax_u32)(uintptr_t)(pixels + 16);
  prefix[6] = saved_child;
  prefix[9] = 86;
  prefix[11] = AX19148_G0_VTABLE;
  CHECK(ax_graphics_bind(&binding, &scope, &broker, &scope) == AX_OK);
  struct ax_graphics_info info = {.size = sizeof(info)};
  CHECK(ax_graphics_services.describe(&binding, &info) == AX_OK);
  CHECK(info.width == 256 && info.height == 127 && info.precision_bits[2] == 2 &&
        info.mapping == AX_GRAPHICS_MAPPING_STOCK_332 && info.logical_shade_max == 7);
  CHECK(borrows == 1 && releases == 1);
  CHECK(ax_graphics_services.describe(&binding, (void*)0) == AX_E_ARGUMENT);
  info.size = sizeof(info) - 1;
  CHECK(ax_graphics_services.describe(&binding, &info) == AX_E_ARGUMENT);
  info.size = sizeof(info);
  struct ax_graphics_info* aliased_info = (struct ax_graphics_info*)(void*)(pixels + 16);
  aliased_info->size = sizeof(*aliased_info);
  CHECK(ax_graphics_services.describe(&binding, aliased_info) == AX_E_ARGUMENT);
  struct ax_graphics_blit r = {
      sizeof(r), {source, sizeof(source), 300, 300, 160, AX_GRAPHICS_GRAY8}, {0, 0, 256, 127}, 0, 0,
      0};
  initialize_pixels();
  CHECK(trial(&r) == 0);
  CHECK(ax_graphics_services.submit(&binding, (void*)0) == AX_E_ARGUMENT);
  r.size = sizeof(r) - 1;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.size = sizeof(r);
  for (ax_u32 gray = 0; gray < 256; ++gray) {
    source[0] = source[1] = source[2] = (ax_u8)gray;
    r.source.width = 3;
    r.source.height = 1;
    CHECK(ax_graphics_services.submit(&binding, &r) == AX_OK);
    const ax_u32 codes[] = {0, 2, 4, 7};
    ax_u32 level = (gray * 3u + 127u) / 255u, q = codes[level];
    CHECK(pixels[16] == (ax_u8)((q << 5) | (q << 2) | (q >> 1)));
    for (ax_u32 position = 0; position < 3; ++position) {
      CHECK(panel_level(pixels[16], position) == (ax_i32)level);
      ++fixture_gray8_positions;
    }
    CHECK(prefix[6] == saved_child);
  }
#ifdef AX_GRAPHICS_ARM_FIXTURE
  const ax_u32 random_cases = 64;
#else
  const ax_u32 random_cases = 2000;
#endif
  for (ax_u32 i = 0; i < random_cases; ++i) {
    initialize_pixels();
    r.image.format = (i & 1u) ? AX_GRAPHICS_GRAY8 : AX_GRAPHICS_MONO1_MSB;
    r.image.width = random_word() % 300u + 1u;
    r.image.height = random_word() % 150u + 1u;
    r.image.stride =
        (r.image.format == AX_GRAPHICS_GRAY8 ? r.image.width : (r.image.width + 7u) / 8u) +
        random_word() % 8u;
    r.source = (struct ax_graphics_rectangle){(ax_i32)(random_word() % 120u) - 40,
                                              (ax_i32)(random_word() % 90u) - 30,
                                              random_word() % 400u, random_word() % 180u};
    r.destination_x = (ax_i32)(random_word() % 320u) - 40;
    r.destination_y = (ax_i32)(random_word() % 180u) - 30;
    CHECK(trial(&r) == 0);
    ++fixture_random_cases;
  }
  r = (struct ax_graphics_blit){
      sizeof(r), {source, sizeof(source), 300, 300, 160, AX_GRAPHICS_GRAY8}, {0, 0, 256, 127}, 0, 0,
      0};
  initialize_pixels();
  r.source.x = INT32_MIN;
  r.source.y = INT32_MIN;
  r.source.width = UINT32_MAX;
  r.source.height = UINT32_MAX;
  CHECK(trial(&r) == 0);
  r.source.x = 0;
  r.source.y = 0;
  r.destination_x = INT32_MIN;
  r.destination_y = INT32_MIN;
  CHECK(trial(&r) == 0);
  r.destination_x = INT32_MAX;
  r.destination_y = INT32_MAX;
  CHECK(trial(&r) == 0);
  r.destination_x = 0;
  r.destination_y = 0;
  ax_u32 before_borrow = borrows;
  r.source.width = 0;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_OK && borrows == before_borrow);
  r.source.width = 256;
  r.image.format = 0;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.format = 99;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.format = AX_GRAPHICS_GRAY8;
  r.image.pixels = (void*)0;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.pixels = source;
  r.image.width = 0;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.width = 300;
  r.image.height = 0;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.height = 160;
  r.flags = 1;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.flags = 0;
  r.image.stride = 299;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.stride = 300;
  r.image.bytes = 47999;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.bytes = sizeof(source);
  r.image.height = UINT32_MAX;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.height = 160;
  r.image.width = INT32_MAX;
  r.image.stride = UINT32_MAX;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.width = r.image.stride = 300;
  // Deliberately invalid extent; validation must reject it before dereferencing.
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  r.image.pixels = (const ax_u8*)(uintptr_t)(UINTPTR_MAX - 15u);
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image.pixels = source;
  struct ax_graphics_image saved_image = r.image;
  r.image =
      (struct ax_graphics_image){pixels + 16, PIXEL_BYTES, 32, 256, 127, AX_GRAPHICS_MONO1_MSB};
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image = (struct ax_graphics_image){(const ax_u8*)prefix, 48, 4, 4, 12, AX_GRAPHICS_GRAY8};
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  r.image = saved_image;
  for (loan_mode = 1; loan_mode <= 8; ++loan_mode)
    CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_ARGUMENT);
  loan_mode = 0;
  const ax_u32 bad_fields[] = {0, 1, 2, 3, 4, 5, 9, 11};
  for (ax_u32 i = 0; i < sizeof(bad_fields) / sizeof(bad_fields[0]); ++i) {
    ax_u32 field = bad_fields[i], saved = prefix[field];
    prefix[field] = 0xbaadf00du;
    CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_UNAVAILABLE);
    CHECK(prefix[6] == saved_child);
    prefix[field] = saved;
  }
  ax_u32 before = releases;
  borrow_error = AX_E_IO;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_IO && releases == before);
  borrow_error = 0;
  release_error = AX_E_IO;
  info.version = 0xbaadf00du;
  CHECK(ax_graphics_services.describe(&binding, &info) == AX_E_IO && info.version == 0xbaadf00du);
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_IO && prefix[6] == saved_child);
  prefix[5] = 0xdeadbeefu;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_UNAVAILABLE);
  prefix[5] = 0;
  release_error = 0;
  scope.child_scopes = 1;
  before = borrows;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_BUSY && borrows == before);
  CHECK(ax_graphics_services.describe(&binding, &info) == AX_E_BUSY && borrows == before);
  scope.child_scopes = 0;
  scope.magic = 0;
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_UNAVAILABLE);
  CHECK(ax_graphics_services.describe(&binding, &info) == AX_E_UNAVAILABLE);
  ax_graphics_unbind(&binding);
  CHECK(!binding.scope && !binding.broker && !binding.broker_context);
  CHECK(ax_graphics_services.submit(&binding, &r) == AX_E_UNAVAILABLE);
  return 0;
}
#ifndef AX_GRAPHICS_ARM_FIXTURE
int main(void) {
  int result = fixture_run();
  printf("{\"status\":\"%s\",\"checks\":%u,\"random_clipped_blits\":%u,\"failure_line\":%u}\n",
         result ? "failed" : "passed", fixture_checks, fixture_random_cases, fixture_failure);
  return result;
}
#endif
