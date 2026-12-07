#include "aspex_services.h"
#include "system_services.h"
#include "text19148.h"
#include "stock19148_profile.h"
#include <assert.h>
#include <string.h>

static ax_u32 surface[12];
static unsigned borrowed, restored, painted, prepared, begun, ended;
static ax_u32 language_id = 2;
static ax_status language_status;
ax_status ax_services_stock_language(void* context, ax_u32* output) {
  assert(ax_resource_scope(context) && output);
  if (language_status)
    return language_status;
  *output = language_id;
  return AX_OK;
}
static void* surface_get(void) {
  borrowed++;
  return surface;
}
static void surface_restore(void* p) {
  assert(p == surface);
  restored++;
}
static const struct ax_resource_backend resources = {.surface = surface_get,
                                                     .redraw = surface_restore};

static ax_status font(void* context, ax_u32 id, struct ax_text_font_info* output) {
  (void)context;
  if (id != 1 || !output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  *output = (struct ax_text_font_info){sizeof(*output), 1, 8, 7};
  return AX_OK;
}
static ax_status glyph(void* context, ax_u32 id, ax_u32 scalar, struct ax_text_glyph* output) {
  (void)context;
  static const ax_u8 bits[] = {0xe0};
  if (id != 1 || (scalar != 'A' && scalar != '?'))
    return AX_E_NOT_FOUND;
  *output = (struct ax_text_glyph){bits, 1, 3, 1, 4, 0, 0};
  return AX_OK;
}
static ax_status begin(void* opaque) {
  struct ax_text19148_context* context = opaque;
  assert(context->surface == surface && !context->active);
  context->saved_child = surface[6];
  surface[6] = 0;
  context->active = 1;
  begun++;
  return AX_OK;
}
static void pixel(void* opaque, ax_i32 x, ax_i32 y, ax_u32 shade) {
  struct ax_text19148_context* context = opaque;
  assert(context->active && !surface[6]);
  assert(x >= 0 && x < 256 && y >= 0 && y < 127 && shade == 7);
  painted++;
}
static void end(void* opaque) {
  struct ax_text19148_context* context = opaque;
  assert(context->active);
  surface[6] = context->saved_child;
  context->active = 0;
  ended++;
}

/* A synthetic target backend isolates ownership/query behavior. Exact original
 * font decoding has its own fixtures; this test never embeds original bytes. */
ax_status ax_text19148_target(struct ax_text19148_context* context, ax_u32* initial_surface) {
  assert(!initial_surface);
  prepared++;
  *context = (struct ax_text19148_context){0};
  context->backend = (struct ax_text_backend){context, 256, 127, font, glyph, begin, pixel, end};
  return AX_OK;
}

int main(void) {
  struct ax_service_scope scope;
  ax_resource_scope_begin(&scope, 123, &resources);
  surface[2] = AX19148_G0_WIDTH;
  surface[3] = AX19148_G0_HEIGHT;
  surface[4] = AX19148_G0_PIXELS;
  surface[9] = AX19148_G0_STRIDE;
  surface[11] = AX19148_G0_VTABLE;
  surface[6] = 0x12345678;
  struct ax_service result = {.size = sizeof(result), .id = 99, .flags = 0xa5};
  const struct ax_service unchanged = result;
  assert(ax_system_query(&scope, 999, 1, &result) == AX_E_UNAVAILABLE);
  assert(!memcmp(&result, &unchanged, sizeof(result)));
  assert(ax_system_query(&scope, AX_SERVICE_TEXT, 2, &result) == AX_E_ABI);
  assert(!memcmp(&result, &unchanged, sizeof(result)));
  assert(ax_system_query(NULL, AX_SERVICE_TEXT, 1, &result) == AX_E_HANDLE);
  assert(ax_system_query(&scope, AX_SERVICE_TEXT, 0, &result) == AX_E_ARGUMENT);
  assert(ax_system_query(&scope, AX_SERVICE_TEXT, 1, NULL) == AX_E_ARGUMENT);
  result.size--;
  assert(ax_system_query(&scope, AX_SERVICE_TEXT, 1, &result) == AX_E_ARGUMENT);
  result = unchanged;

  struct ax_api api = {.magic = AX_API_MAGIC,
                       .major = 1,
                       .minor = 7,
                       .size = AX_API_V1_6_BYTES,
                       .capabilities = AX_CAP_SYSTEM_SERVICES,
                       .context = &scope,
                       .query_service = ax_system_query};
  assert(aspex_query_service(&api, AX_SERVICE_TEXT, 1, &result) == AX_E_UNAVAILABLE);
  api.minor = 8;
  assert(aspex_query_service(&api, AX_SERVICE_TEXT, 1, &result) == AX_E_UNAVAILABLE);
  api.size = AX_API_V1_8_BYTES;
  api.capabilities = 0;
  assert(aspex_query_service(&api, AX_SERVICE_TEXT, 1, &result) == AX_E_UNAVAILABLE);
  api.capabilities = AX_CAP_SYSTEM_SERVICES;
#ifdef ASPEX_EXPERIMENTAL_SERVICES
  assert(aspex_query_service(&api, AX_SERVICE_TEXT, 1, &result) == AX_OK);
  assert(result.id == AX_SERVICE_TEXT && result.version == 1 && result.context == &scope);
  assert(result.table == &ax_scoped_text && result.table_bytes == sizeof(ax_scoped_text));
  assert(result.flags == (AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD));
  assert(!borrowed && !prepared);
  const struct ax_text_service* text = result.table;
  struct ax_text_language_info language = {.size = sizeof(language)};
  assert(text->current_language(result.context, &language) == AX_OK);
  assert(!strcmp(language.tag, "zh-Hans") && !borrowed && !prepared);
  const char* expected_tags[] = {"en", "zh-Hans", "fr", "de", "es", "nl", "it"};
  for (language_id = 1; language_id <= 7; language_id++) {
    assert(text->current_language(result.context, &language) == AX_OK);
    assert(!strcmp(language.tag, expected_tags[language_id - 1]));
  }
  const struct ax_text_language_info retained_language = language;
  assert(text->current_language(result.context, &language) == AX_E_UNAVAILABLE);
  assert(!memcmp(&language, &retained_language, sizeof(language)));
  language_status = AX_E_IO;
  assert(text->current_language(result.context, &language) == AX_E_IO);
  assert(!memcmp(&language, &retained_language, sizeof(language)));
  language_status = AX_OK;
  struct ax_text_font_info info = {.size = sizeof(info)};
  assert(text->font_info(result.context, 1, &info) == AX_OK && info.line_height == 8);
  struct ax_text_style style = {sizeof(style), 1, 7, AX_TEXT_MISSING_ERROR, 0};
  struct ax_text_metrics metrics = {.size = sizeof(metrics)};
  assert(text->measure(result.context, "A", 1, &style, 100, &metrics) == AX_OK);
  assert(metrics.advance == 4 && !borrowed && !scope.surface);
  struct ax_text_rect rect = {sizeof(rect), 3, 5, 80, 10};
  assert(text->draw(result.context, "\xc0\x80", 2, &style, &rect, &metrics) == AX_E_ARGUMENT);
  assert(text->draw(result.context, "B", 1, &style, &rect, &metrics) == AX_E_NOT_FOUND);
  assert(!borrowed && !painted && !begun && !ended);
  struct ax_service graphics_result = {.size = sizeof(graphics_result)};
  assert(aspex_query_service(&api, AX_SERVICE_GRAPHICS, 1, &graphics_result) == AX_OK);
  assert(graphics_result.table == &ax_scoped_graphics &&
         graphics_result.table_bytes == sizeof(ax_scoped_graphics));
  const struct ax_graphics_api* graphics = graphics_result.table;
  struct ax_graphics_info description = {.size = sizeof(description)};
  assert(graphics->describe(graphics_result.context, NULL) == AX_E_ARGUMENT);
  ax_u8 source = 128;
  struct ax_graphics_blit request = {
      sizeof(request), {&source, 1, 1, 1, 1, AX_GRAPHICS_GRAY8}, {0, 0, 1, 1}, 256, 0, 1};
  assert(graphics->submit(graphics_result.context, &request) == AX_E_ARGUMENT);
  request.flags = 0;
  assert(graphics->submit(graphics_result.context, &request) == AX_OK);
  assert(!borrowed);
  scope.child_scopes = 1;
  assert(text->current_language(result.context, &language) == AX_E_BUSY);
  assert(text->draw(result.context, "A", 1, &style, &rect, &metrics) == AX_E_BUSY);
  assert(graphics->describe(graphics_result.context, &description) == AX_E_BUSY);
  assert(graphics->submit(graphics_result.context, &request) == AX_E_BUSY);
  assert(!borrowed && !painted && !begun && !ended);
  scope.child_scopes = 0;
  assert(graphics->describe(graphics_result.context, &description) == AX_OK);
  assert(description.width == 256 && description.height == 127 &&
         description.mapping == AX_GRAPHICS_MAPPING_STOCK_332);
  surface[4]++;
  const struct ax_graphics_info retained = description;
  assert(graphics->describe(graphics_result.context, &description) == AX_E_UNAVAILABLE);
  assert(!memcmp(&description, &retained, sizeof(description)));
  surface[4]--;
  assert(text->draw(result.context, "A", 1, &style, &rect, &metrics) == AX_OK);
  assert(borrowed == 1 && painted == 3 && begun == 1 && ended == 1);
  assert(surface[6] == 0x12345678);
  assert(ax_services_end(&scope) == AX_OK && restored == 1);
  unsigned before = prepared;
  assert(text->measure(result.context, "A", 1, &style, 100, &metrics) == AX_E_HANDLE);
  assert(text->current_language(result.context, &language) == AX_E_HANDLE);
  assert(graphics->submit(graphics_result.context, &request) == AX_E_HANDLE);
  assert(prepared == before);
#else
  assert(aspex_query_service(&api, AX_SERVICE_TEXT, 1, &result) == AX_E_UNAVAILABLE);
  assert(!memcmp(&result, &unchanged, sizeof(result)));
  assert(!borrowed && !prepared && !painted);
  assert(ax_services_end(&scope) == AX_OK && !restored);
#endif
  assert(ax_system_query(&scope, AX_SERVICE_TEXT, 1, &result) == AX_E_HANDLE);
  assert(ax_services_end(&scope) == AX_OK);
  return 0;
}
