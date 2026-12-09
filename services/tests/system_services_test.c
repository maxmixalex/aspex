#include "aspex_services.h"
#include "system_services.h"
#include "text19148.h"
#include "stock19148_profile.h"
#include "hardware.h"
#include <assert.h>
#include <string.h>
#include <stdlib.h>
#ifdef ASPEX_EXPERIMENTAL_THREADS
#include "threads.h"
static unsigned foreground_token, background_token;
static void* running_thread = &foreground_token;
static void* current_thread(void) {
  return running_thread;
}
static const struct ax_thread_backend query_threads = {.current = current_thread};
/* This fixture exercises the real resource foreground check, not task
 * creation. Thread ownership/retirement has its own independent host suite. */
ax_status ax_threads_query(void* context, struct ax_service* out) {
  assert(ax_resource_scope(context) && out);
  return AX_E_UNAVAILABLE;
}
ax_status ax_threads_context_query(void* context, struct ax_service* out) {
  assert(ax_resource_scope(context) && out);
  return AX_E_UNAVAILABLE;
}
ax_status ax_threads_end(struct ax_service_scope* scope) {
  assert(!scope->thread_backend && !scope->threads && !scope->mutexes);
  return AX_OK;
}
#endif

static ax_u32 surface[12];
static unsigned borrowed, restored, painted, prepared, begun, ended;
static ax_u32 language_id = 2;
static ax_status language_status;
static unsigned status_calls, space_calls;
static ax_status information_failure;
static unsigned display_requests;
static unsigned code_publications;
static unsigned allocations, language_reads;
#ifdef ASPEX_EXPERIMENTAL_HARDWARE
/* Query wiring only; the provider's read-only MMIO contract runs separately. */
ax_status ax_hardware_snapshot(void* context, struct ax_hardware_snapshot* output) {
  assert(ax_resource_scope(context) && output);
  return AX_E_UNAVAILABLE;
}
ax_status ax_hardware_microseconds(void* context, ax_u32* output) {
  assert(ax_resource_scope(context) && output);
  *output = 123u;
  return AX_OK;
}
#endif
void ax_stock_publish_code(void* memory, unsigned int bytes) {
  assert(memory && bytes);
  ++code_publications;
}
static void* allocate(ax_u32 bytes) {
  ++allocations;
  return malloc(bytes);
}
ax_status ax_services_display_present(void* context) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  if (scope->child_scopes)
    return AX_E_BUSY;
  if (!scope->surface)
    return AX_E_UNAVAILABLE;
  ++display_requests;
  return AX_OK;
}
/* Explicit existing-storage service boundaries. No fixed original MMIO is
 * dereferenced by this scope/discovery test. Real FatFs has separate tests. */
ax_status ax_storage_status(void* context, struct ax_storage_status* out) {
  assert(ax_resource_scope(context));
  ++status_calls;
  if (!out)
    return AX_E_ARGUMENT;
  if (information_failure)
    return information_failure;
  *out = (struct ax_storage_status){8192, AX_STORAGE_UNKNOWN_FREE, 0, 1};
  return AX_OK;
}
ax_status ax_storage_original_space(void* context, struct ax_storage_space* out) {
  assert(ax_resource_scope(context));
  ++space_calls;
  if (!out)
    return AX_E_ARGUMENT;
  if (information_failure)
    return information_failure;
  *out = (struct ax_storage_space){1048576, 524288, 4096};
  return AX_OK;
}
ax_status ax_services_stock_language(void* context, ax_u32* output) {
  assert(ax_resource_scope(context) && output);
  ++language_reads;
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
static const struct ax_resource_backend resources = {
    .allocate = allocate, .release = free, .surface = surface_get, .redraw = surface_restore};
static ax_status unused_open(void* context, const char* path, ax_u32 flags, void** output) {
  (void)context;
  (void)path;
  (void)flags;
  (void)output;
  assert(0);
  return AX_E_IO;
}
static ax_status unused_close(void* stream) {
  (void)stream;
  assert(0);
  return AX_E_IO;
}
static ax_status unused_path(void* context, const char* path) {
  (void)context;
  (void)path;
  assert(0);
  return AX_E_IO;
}
static ax_status unused_stat(void* context, const char* path, struct ax_path_info* info) {
  (void)context;
  (void)path;
  (void)info;
  assert(0);
  return AX_E_IO;
}
static const struct ax_path_backend query_paths = {.open = unused_open,
                                                   .close = unused_close,
                                                   .stat = unused_stat,
                                                   .mkdir = unused_path,
                                                   .unlink = unused_path};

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
  assert(aspex_query_service(&api, AX_SERVICE_DISPLAY, 2, &result) == AX_E_ABI);
  assert(aspex_display_present(NULL) == AX_E_UNAVAILABLE);
  assert(aspex_query_service(&api, AX_SERVICE_TRANSIENT_FILES, 1, &result) == AX_E_UNAVAILABLE);
  assert(aspex_query_service(&api, AX_SERVICE_THREADS, 1, &result) == AX_E_UNAVAILABLE);
  assert(aspex_query_service(&api, AX_SERVICE_ORIGINAL_OBJECTS, 1, &result) == AX_E_UNAVAILABLE);
  assert(aspex_query_service(&api, AX_SERVICE_HARDWARE, 2, &result) == AX_E_ABI);
#ifdef ASPEX_EXPERIMENTAL_HARDWARE
  assert(aspex_query_service(&api, AX_SERVICE_HARDWARE, 1, &result) == AX_OK);
  assert(result.id == AX_SERVICE_HARDWARE && result.context == &scope &&
         result.flags == (AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD) &&
         result.table_bytes == sizeof(struct ax_hardware_api));
  const struct ax_hardware_api* observed_hardware = result.table;
  ax_u32 sample = 0;
  assert(observed_hardware->size == sizeof(*observed_hardware) &&
         observed_hardware->version == AX_HARDWARE_VERSION &&
         observed_hardware->microseconds(result.context, &sample) == AX_OK && sample == 123u);
#else
  assert(aspex_query_service(&api, AX_SERVICE_HARDWARE, 1, &result) == AX_E_UNAVAILABLE);
#endif
  scope.paths = &query_paths;
  assert(aspex_query_service(&api, AX_SERVICE_TRANSIENT_FILES, 2, &result) == AX_E_ABI);
  assert(aspex_query_service(&api, AX_SERVICE_TRANSIENT_FILES, 1, &result) == AX_OK);
  assert(result.id == AX_SERVICE_TRANSIENT_FILES && result.version == 1 &&
         result.flags == AX_SERVICE_UI_THREAD && result.context == &scope &&
         result.table_bytes == sizeof(struct ax_transient_api));
  const struct ax_transient_api* temporary = result.table;
  assert(temporary && temporary->size == sizeof(*temporary) &&
         temporary->open == ax_app_transient_open);
  scope.paths = NULL;
  assert(aspex_query_service(&api, AX_SERVICE_SYSTEM_INFORMATION, 2, &result) == AX_E_ABI);
  assert(aspex_query_service(&api, AX_SERVICE_SYSTEM_INFORMATION, 1, &result) == AX_OK);
  assert(result.id == AX_SERVICE_SYSTEM_INFORMATION && result.flags == AX_SERVICE_UI_THREAD &&
         result.table_bytes == sizeof(struct ax_system_information_api) && !api.storage);
  const struct ax_system_information_api* information = result.table;
  ax_u32 preferred = 99;
  unsigned previous_allocations = allocations, previous_languages = language_reads;
  assert(!scope.ui_language && information->ui_language(&scope, &preferred) == AX_E_UNAVAILABLE);
  assert(preferred == 99);
  for (ax_u32 selected = AX_UI_LANGUAGE_ENGLISH; selected <= AX_UI_LANGUAGE_CHINESE; ++selected) {
    scope.ui_language = selected;
    assert(information->ui_language(&scope, &preferred) == AX_OK && preferred == selected);
  }
  preferred = 99;
  scope.ui_language = 7; /* A raw original-language ID is not a UI preference. */
  assert(information->ui_language(&scope, &preferred) == AX_E_UNAVAILABLE && preferred == 99);
  scope.ui_language = AX_UI_LANGUAGE_CHINESE;
  scope.child_scopes = 1;
  assert(information->ui_language(&scope, &preferred) == AX_E_BUSY && preferred == 99);
  scope.child_scopes = 0;
  assert(information->ui_language(NULL, &preferred) == AX_E_HANDLE && preferred == 99);
  assert(information->ui_language(&scope, NULL) == AX_E_ARGUMENT);
#ifdef ASPEX_EXPERIMENTAL_THREADS
  scope.thread_backend = &query_threads;
  scope.foreground_thread = &foreground_token;
  running_thread = &background_token;
  struct ax_service rejected = unchanged;
  assert(ax_system_query(&scope, AX_SERVICE_SYSTEM_INFORMATION, 1, &rejected) == AX_E_HANDLE);
  assert(!memcmp(&rejected, &unchanged, sizeof(rejected)));
  assert(information->ui_language(&scope, &preferred) == AX_E_HANDLE && preferred == 99);
  running_thread = &foreground_token;
  assert(information->ui_language(&scope, &preferred) == AX_OK &&
         preferred == AX_UI_LANGUAGE_CHINESE);
  scope.thread_backend = NULL;
#endif
  assert(allocations == previous_allocations && language_reads == previous_languages &&
         !status_calls && !space_calls && !borrowed);
  struct ax_storage_status observed;
  struct ax_storage_space space;
  assert(information->size == sizeof(*information));
  assert(information->status(result.context, &observed) == AX_OK);
  assert(observed.host_owned == 1 && observed.free_sectors == AX_STORAGE_UNKNOWN_FREE);
  assert(information->original_space(result.context, &space) == AX_OK &&
         space.free_bytes == 524288);
  assert(status_calls == 1 && space_calls == 1);
  scope.child_scopes = 1;
  assert(information->status(result.context, &observed) == AX_E_BUSY);
  assert(information->original_space(result.context, &space) == AX_E_BUSY);
  assert(status_calls == 1 && space_calls == 1);
  scope.child_scopes = 0;
  information_failure = AX_E_UNAVAILABLE;
  assert(information->original_space(result.context, &space) == AX_E_UNAVAILABLE);
  information_failure = AX_E_IO;
  assert(information->status(result.context, &observed) == AX_E_IO);
  information_failure = AX_OK;
  assert(information->status(NULL, &observed) == AX_E_HANDLE);
  assert(information->original_space(NULL, &space) == AX_E_HANDLE);
  result = unchanged;
#ifdef ASPEX_EXPERIMENTAL_SERVICES
  assert(aspex_query_service(&api, AX_SERVICE_EXECUTABLE_MEMORY, 1, &result) == AX_OK);
  const struct ax_executable_memory_api* executable = result.table;
  assert(executable->size == sizeof(*executable) && executable->version == 1);
  void* code = ax_app_mem_alloc(&scope, 64);
  assert(code && executable->publish(&scope, code, 64) == AX_OK && code_publications == 1);
  assert(executable->publish(&scope, code, 65) != AX_OK && code_publications == 1);
  assert(executable->publish(&scope, &scope, sizeof(scope)) != AX_OK);
  assert(executable->publish(&scope, code, 0) != AX_OK);
  assert(executable->publish(NULL, code, 1) != AX_OK);
  ax_app_mem_free(&scope, code);
  assert(executable->publish(&scope, code, 1) != AX_OK && code_publications == 1);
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
  assert(aspex_display_present(&api) == AX_OK && display_requests == 1);
  assert(scope.surface == surface && !restored);
  scope.child_scopes = 1;
  assert(aspex_display_present(&api) == AX_E_BUSY && display_requests == 1);
  scope.child_scopes = 0;
  assert(ax_services_end(&scope) == AX_OK && restored == 1);
  assert(aspex_display_present(&api) == AX_E_HANDLE && display_requests == 1);
  unsigned before = prepared;
  assert(text->measure(result.context, "A", 1, &style, 100, &metrics) == AX_E_HANDLE);
  assert(text->current_language(result.context, &language) == AX_E_HANDLE);
  assert(graphics->submit(graphics_result.context, &request) == AX_E_HANDLE);
  assert(prepared == before);
#else
  assert(aspex_display_present(&api) == AX_E_UNAVAILABLE && !display_requests);
  assert(aspex_query_service(&api, AX_SERVICE_TEXT, 1, &result) == AX_E_UNAVAILABLE);
  assert(!memcmp(&result, &unchanged, sizeof(result)));
  assert(!borrowed && !prepared && !painted);
  assert(ax_services_end(&scope) == AX_OK && !restored);
#endif
  assert(ax_system_query(&scope, AX_SERVICE_TEXT, 1, &result) == AX_E_HANDLE);
  preferred = 99;
  assert(information->ui_language(&scope, &preferred) == AX_E_HANDLE && preferred == 99);
  assert(ax_services_end(&scope) == AX_OK);
  ax_resource_scope_begin(&scope, 124, &resources);
  assert(!scope.ui_language && information->ui_language(&scope, &preferred) == AX_E_UNAVAILABLE &&
         preferred == 99);
  assert(ax_services_end(&scope) == AX_OK);
  return 0;
}
