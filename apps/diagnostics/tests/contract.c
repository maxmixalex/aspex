/* SPDX-License-Identifier: MIT. Public-API fixtures, not original OS execution. */
#include "diagnostics.h"
#include <assert.h>
#include <limits.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#ifdef AX_API_V1_8_BYTES
#include "aspex_graphics_service.h"
#include "aspex_text_service.h"
#include "aspex_system_information_service.h"
#include "aspex_display.h"
#endif

static unsigned checks, scope_token, surface_token, draws, redraws, acquisitions;
static unsigned polls, waits, times, allocations, frees, outstanding, largest;
static unsigned restorations, last_wait_draws, enforce_ui;
static unsigned display_requests, requested_draws, expect_display;
static unsigned cancel_after = UINT_MAX, fail_allocate, fail_free;
static unsigned fat_calls, original_calls;
#ifdef AX_SERVICE_HARDWARE
static unsigned hardware_time_calls, hardware_time_failure;
#endif
static ax_status fat_error, original_error;
static struct ax_storage_status fat_value = {65536, 32768, 0, 0};
static struct ax_storage_space original_value = {100000000, 64000000, 4096};
static ax_u8 allocation[1056];
static const ax_u32* keys;
static unsigned key_count, key_index;
#define CHECK(value)                                                                               \
  do {                                                                                             \
    ++checks;                                                                                      \
    assert(value);                                                                                 \
  } while (0)

static ax_u32 clock_now(void) {
  if (enforce_ui && !(times & 1u)) {
    CHECK(draws > last_wait_draws);
    CHECK(!expect_display || (display_requests && requested_draws == draws));
  }
  return times++ ? 16u : 0xfffffff0u;
}
static ax_u32 wait_key(ax_u32 timeout) {
  if (!timeout) {
    ++polls;
    return polls > cancel_after ? AX_KEY_ON_C : AX_KEY_NONE;
  }
  CHECK(timeout == 100);
  CHECK(!expect_display || (display_requests && requested_draws == draws));
  last_wait_draws = draws;
  ++waits;
  return key_index < key_count ? keys[key_index++] : AX_KEY_F6;
}
static void* surface(void* context) {
  CHECK(context == &scope_token);
  ++acquisitions;
  return &surface_token;
}
static ax_status redraw(void* context) {
  CHECK(context == &scope_token);
  ++redraws;
  return AX_OK;
}
static void present(void* screen) {
  CHECK(screen == &surface_token);
  ++restorations;
}
static void pixel(void* screen, ax_i32 x, ax_i32 y, ax_u32 shade) {
  CHECK(screen == &surface_token && x >= 0 && x < 256 && y >= 0 && y < 127 && shade <= 7);
  ++draws;
}
static void line(void* screen, ax_i32 x, ax_i32 y, ax_i32 x2, ax_i32 y2, ax_u32 shade) {
  CHECK(screen == &surface_token && x >= 0 && x2 >= x && x2 < 256 && y == y2 && y >= 0 && y < 127 &&
        shade <= 7);
  ++draws;
}
static void* allocate(void* context, ax_u32 bytes) {
  CHECK(context == &scope_token && !outstanding && bytes <= 1024 && bytes >= 64);
  ++allocations;
  if (fail_allocate && allocations == fail_allocate)
    return NULL;
  if (bytes > largest)
    largest = bytes;
  for (unsigned i = 0; i < sizeof(allocation); ++i)
    allocation[i] = 0xa5;
  outstanding = bytes;
  return allocation + 16;
}
static ax_status release(void* context, void* memory) {
  CHECK(context == &scope_token && memory == allocation + 16 && outstanding);
  for (unsigned i = 0; i < 16; ++i)
    CHECK(allocation[i] == 0xa5 && allocation[16 + outstanding + i] == 0xa5);
  ++frees;
  if (fail_free && frees == fail_free)
    return AX_E_IO;
  outstanding = 0;
  return AX_OK;
}
static ax_status fat_status(void* context, struct ax_storage_status* value) {
  CHECK(context == &scope_token);
  ++fat_calls;
  *value = fat_value;
  return fat_error;
}
static ax_status original_status(void* context, struct ax_storage_space* value) {
  CHECK(context == &scope_token);
  ++original_calls;
  *value = original_value;
  return original_error;
}
static void reset_run(void) {
  polls = waits = times = allocations = frees = outstanding = largest = 0;
  cancel_after = UINT_MAX;
  fail_allocate = fail_free = key_count = key_index = 0;
  keys = NULL;
#ifdef AX_SERVICE_HARDWARE
  hardware_time_calls = hardware_time_failure = 0;
#endif
}

#ifdef AX_API_V1_8_BYTES
static unsigned queries, descriptions, submissions, invalid_service, submission_error;
static unsigned text_enabled, text_draws, information_invalid, information_unavailable;
static unsigned display_unavailable;
static ax_status display_present(void* context) {
  CHECK(context == &scope_token);
  ++display_requests;
  requested_draws = draws;
  return AX_OK;
}
static const struct ax_display_api display_api = {sizeof(display_api), display_present};
static ax_status describe(void* context, struct ax_graphics_info* info) {
  CHECK(context == &scope_token && info->size == sizeof(*info));
  ++descriptions;
  *info = (struct ax_graphics_info){sizeof(*info),
                                    AX_GRAPHICS_VERSION,
                                    256,
                                    127,
                                    AX_GRAPHICS_FORMAT_GRAY8,
                                    AX_GRAPHICS_MAPPING_STOCK_332,
                                    7,
                                    3,
                                    {3, 3, 2}};
  if (invalid_service == 4)
    info->precision_bits[2] = 3;
  return AX_OK;
}
static ax_status submit(void* context, const struct ax_graphics_blit* request) {
  CHECK(context == &scope_token && request->size == sizeof(*request) && !request->flags);
  CHECK(request->image.width == 64 && request->image.height == 16 && request->image.stride == 64 &&
        request->image.bytes == 1024 && request->image.format == AX_GRAPHICS_GRAY8 &&
        request->source.x == 0 && request->source.y == 0 && request->source.width == 64 &&
        request->source.height == 16 && request->destination_x == 96 &&
        request->destination_y == 62);
  for (unsigned i = 0; i < 1024; ++i)
    CHECK(request->image.pixels[i] == (ax_u8)(i * 37u + 19u));
  ++submissions;
  return submission_error && submissions == submission_error ? AX_E_IO : AX_OK;
}
static struct ax_graphics_api graphics = {sizeof(graphics), AX_GRAPHICS_VERSION, describe, submit};
static ax_status font_info(void* context, ax_u32 font, struct ax_text_font_info* output) {
  CHECK(context == &scope_token && font == AX_TEXT_FONT_SMALL && output->size == sizeof(*output));
  *output = (struct ax_text_font_info){sizeof(*output), font, 12, 9};
  return AX_OK;
}
static ax_status text_measure(void* context, const char* value, ax_u32 bytes,
                              const struct ax_text_style* style, ax_u32 width,
                              struct ax_text_metrics* output) {
  CHECK(context == &scope_token && bytes <= AX_TEXT_MAX_BYTES && value);
  CHECK(style->size == sizeof(*style) && style->font == AX_TEXT_FONT_SMALL && width);
  *output = (struct ax_text_metrics){.size = sizeof(*output),
                                     .scalar_count = bytes,
                                     .fit_scalars = bytes,
                                     .draw_advance = bytes * 6u,
                                     .advance = bytes * 6u};
  return AX_OK;
}
static ax_status text_draw(void* context, const char* value, ax_u32 bytes,
                           const struct ax_text_style* style, const struct ax_text_rect* rectangle,
                           struct ax_text_metrics* output) {
  CHECK(rectangle->size == sizeof(*rectangle) && rectangle->x >= 0 && rectangle->y >= 0 &&
        rectangle->x + rectangle->width <= 256 && rectangle->y + rectangle->height <= 127);
  if (!style->flags) {
    CHECK(rectangle->x == 96 && rectangle->y == 62 && rectangle->height == 16 &&
          rectangle->width == 160 && bytes == 8 && !memcmp(value, "ASPEX 31", bytes));
    ++text_draws;
  } else
    CHECK(style->flags == AX_TEXT_ELLIPSIS);
  ++draws;
  return text_measure(context, value, bytes, style, rectangle->width, output);
}
static struct ax_text_service text_api = {.size =
                                              offsetof(struct ax_text_service, current_language),
                                          .version = AX_TEXT_VERSION,
                                          .font_info = font_info,
                                          .measure = text_measure,
                                          .draw = text_draw};
static struct ax_system_information_api information_api = {.size =
                                                               AX_SYSTEM_INFORMATION_STORAGE_BYTES,
                                                           .status = fat_status,
                                                           .original_space = original_status};
#ifdef AX_SERVICE_HARDWARE
static unsigned hardware_invalid, hardware_calls;
static ax_status hardware_read(void* context, struct ax_hardware_snapshot* output) {
  CHECK(context == &scope_token && output->size == sizeof(*output));
  ++hardware_calls;
  *output = (struct ax_hardware_snapshot){.size = sizeof(*output),
                                          .version = AX_HARDWARE_VERSION,
                                          .valid = AX_HW_VALID_CPU | AX_HW_VALID_MICROSECONDS |
                                                   AX_HW_VALID_RTC_SECONDS,
                                          .cpu_hz = 24000000,
                                          .microseconds_hz = 1000000,
                                          .rtc_seconds = 13};
  if (hardware_invalid == 12)
    output->version = 0;
  return hardware_invalid == 13 ? AX_E_IO : AX_OK;
}
static ax_status hardware_time(void* context, ax_u32* output) {
  CHECK(context == &scope_token);
  if (enforce_ui && !(hardware_time_calls & 1u)) {
    CHECK(draws > last_wait_draws);
    CHECK(!expect_display || (display_requests && requested_draws == draws));
  }
  ++hardware_time_calls;
  if (hardware_time_calls == hardware_time_failure)
    return AX_E_UNAVAILABLE;
  *output = hardware_time_calls == 1 ? 0xffffffe0u : 0x30u;
  return AX_OK;
}
static struct ax_hardware_api hardware_api = {sizeof(hardware_api), AX_HARDWARE_VERSION,
                                              hardware_read, hardware_time};
#endif
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* result) {
  CHECK(context == &scope_token && version == 1 && result->size == sizeof(*result));
  ++queries;
#ifdef AX_SERVICE_HARDWARE
  if (id == AX_SERVICE_HARDWARE) {
    if (hardware_invalid == 14)
      return AX_E_UNAVAILABLE;
    *result = (struct ax_service){
        sizeof(*result), id,     version, AX_SERVICE_UI_THREAD, sizeof(hardware_api),
        &hardware_api,   context};
    if (hardware_invalid == 1)
      --result->size;
    if (hardware_invalid == 2)
      result->id = AX_SERVICE_TEXT;
    if (hardware_invalid == 3)
      result->version = 2;
    if (hardware_invalid == 4)
      result->context = NULL;
    if (hardware_invalid == 5)
      result->table = NULL;
    if (hardware_invalid == 6)
      --result->table_bytes;
    if (hardware_invalid == 7)
      result->flags = 0;
    if (hardware_invalid == 8)
      result->flags |= 0x80000000u;
    hardware_api.size = hardware_invalid == 9 ? sizeof(hardware_api) - 1 : sizeof(hardware_api);
    hardware_api.version = hardware_invalid == 10 ? 0 : AX_HARDWARE_VERSION;
    hardware_api.snapshot = hardware_invalid == 11 ? NULL : hardware_read;
    hardware_api.microseconds = hardware_invalid == 15 ? NULL : hardware_time;
    return AX_OK;
  }
#endif
  if (id == AX_SERVICE_DISPLAY) {
    if (display_unavailable)
      return AX_E_UNAVAILABLE;
    *result = (struct ax_service){
        sizeof(*result),     id,           version, AX_SERVICE_UI_THREAD | AX_SERVICE_EXPERIMENTAL,
        sizeof(display_api), &display_api, context};
    return AX_OK;
  }
  if (id == AX_SERVICE_SYSTEM_INFORMATION) {
    if (information_unavailable)
      return AX_E_UNAVAILABLE;
    *result = (struct ax_service){sizeof(*result),
                                  id,
                                  version,
                                  AX_SERVICE_UI_THREAD,
                                  AX_SYSTEM_INFORMATION_STORAGE_BYTES,
                                  &information_api,
                                  context};
    if (information_invalid == 1)
      --result->table_bytes;
    if (information_invalid == 2)
      result->flags |= 0x80000000u;
    if (information_invalid == 3)
      result->version = 2;
    if (information_invalid == 4)
      result->context = NULL;
    if (information_invalid == 5)
      result->table = NULL;
    if (information_invalid == 6)
      result->size = 0;
    if (information_invalid == 7)
      result->id = AX_SERVICE_TEXT;
    return AX_OK;
  }
  if (id == AX_SERVICE_TEXT) {
    if (!text_enabled)
      return AX_E_UNAVAILABLE;
    *result = (struct ax_service){sizeof(*result),
                                  id,
                                  version,
                                  AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD,
                                  offsetof(struct ax_text_service, current_language),
                                  &text_api,
                                  context};
    return AX_OK;
  }
  CHECK(id == AX_SERVICE_GRAPHICS);
  *result = (struct ax_service){
      sizeof(*result),  id,        version, AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD,
      sizeof(graphics), &graphics, context};
  if (invalid_service == 1)
    result->table_bytes = 0;
  if (invalid_service == 2)
    result->flags = 0;
  if (invalid_service == 3)
    result->version = 2;
  return AX_OK;
}
#endif

int main(void) {
  struct ax_storage_api storage = {
      .size = sizeof(storage), .status = fat_status, .original_space = original_status};
  struct ax_api api = {.magic = AX_API_MAGIC,
                       .major = 1,
                       .minor = 7,
                       .size = sizeof(api),
                       .firmware_revision = 19148,
                       .capabilities = 7970 | AX_CAP_STORAGE_MANAGEMENT,
                       .time_now = clock_now,
                       .key_wait = wait_key,
                       .pixel = pixel,
                       .line = line,
                       .redraw = present,
                       .context = &scope_token,
                       .mem_alloc = allocate,
                       .mem_free = release,
                       .managed_surface = surface,
                       .managed_redraw = redraw,
                       .storage = &storage};
  char number[21];
  diag_decimal(number, UINT64_MAX);
  CHECK(!strcmp(number, "18446744073709551615"));
  diag_decimal(number, (uint64_t)UINT32_MAX * 512u);
  CHECK(!strcmp(number, "2199023255040"));
  diag_decimal(number, 0);
  CHECK(!strcmp(number, "0"));
  struct diag_ui ui;
  CHECK(!diag_open(&ui, NULL));
  api.size = 20;
  CHECK(!diag_open(&ui, &api));
  api.size = sizeof(api);
  CHECK(diag_open(&ui, &api));
  CHECK(api.minor == 7);
  struct diag_system info;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_OK && info.original_status == AX_OK);
  CHECK(info.fat.sectors == 65536 && info.original.free_bytes == 64000000);
  fat_value.free_sectors = AX_STORAGE_UNKNOWN_FREE;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_OK && info.fat.free_sectors == AX_STORAGE_UNKNOWN_FREE);
  fat_value.free_sectors = 65537;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_E_RANGE);
  fat_value.free_sectors = 32768;
  original_value.allocation_unit = 0;
  diag_collect(&api, &info);
  CHECK(info.original_status == AX_E_RANGE);
  original_value.allocation_unit = 4096;
  fat_error = original_error = AX_E_IO;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_E_IO && info.original_status == AX_E_IO);
  fat_error = original_error = AX_OK;
  storage.size = offsetof(struct ax_storage_api, original_space);
  unsigned before = original_calls;
  diag_collect(&api, &info);
  CHECK(info.original_status == AX_E_UNAVAILABLE && original_calls == before);
  storage.size = sizeof(storage);
  api.capabilities &= ~AX_CAP_STORAGE_MANAGEMENT;
  before = fat_calls;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_E_UNAVAILABLE && fat_calls == before);
  api.capabilities |= AX_CAP_STORAGE_MANAGEMENT;
  struct diag_measurement result;
  const unsigned completed[] = {16384, 4096, 524288, 256, 8192};
  for (unsigned work = 0; work < DIAG_BATCH; ++work) {
    reset_run();
    diag_measure(&ui, (enum diag_work)work, &result);
    CHECK(result.status == AX_OK && result.timed && result.delta == 32 && times == 2);
    CHECK(result.completed == completed[work]);
    CHECK(!outstanding && allocations == frees && largest <= 1024);
  }
  reset_run();
  cancel_after = 3;
  diag_measure(&ui, DIAG_INTEGER, &result);
  CHECK(result.status == AX_E_CANCELLED && result.completed == 768 && result.delta == 32);
  reset_run();
  fail_allocate = 7;
  diag_measure(&ui, DIAG_ALLOCATE, &result);
  CHECK(result.status == AX_E_RESOURCE && result.completed == 6 && !outstanding && frees == 6);
  reset_run();
  fail_free = 7;
  diag_measure(&ui, DIAG_ALLOCATE, &result);
  CHECK(result.status == AX_E_IO && result.completed == 6 && outstanding);
  outstanding = 0; /* Invocation scope reclaims a failed-free resource. */
  reset_run();
  diag_measure(&ui, DIAG_BATCH, &result);
  CHECK(result.status == AX_E_UNAVAILABLE && !result.timed && !times);
#ifdef AX_API_V1_8_BYTES
  api.minor = 8;
  api.capabilities |= AX_CAP_SYSTEM_SERVICES;
  api.query_service = query;
  /* Actual AXF shape: no privileged storage management table or capability. */
  api.storage = NULL;
  api.capabilities &= ~AX_CAP_STORAGE_MANAGEMENT;
  before = fat_calls;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_OK && info.original_status == AX_OK && fat_calls == before + 1);
#ifdef AX_SERVICE_HARDWARE
  CHECK(info.hardware_status == AX_OK && info.hardware.cpu_hz == 24000000);
  CHECK(info.hardware.valid ==
        (AX_HW_VALID_CPU | AX_HW_VALID_MICROSECONDS | AX_HW_VALID_RTC_SECONDS));
  for (hardware_invalid = 1; hardware_invalid <= 15; ++hardware_invalid) {
    struct ax_hardware_snapshot output = {.size = sizeof(output), .chip_id = 0xABCDEF01};
    struct ax_hardware_snapshot unchanged = output;
    unsigned calls = hardware_calls;
    ax_status status = aspex_hardware_snapshot(&api, &output);
    CHECK(status == (hardware_invalid == 13   ? AX_E_IO
                     : hardware_invalid == 14 ? AX_E_UNAVAILABLE
                                              : AX_E_ABI));
    CHECK(!memcmp(&output, &unchanged, sizeof(output)));
    CHECK(hardware_calls == calls + (hardware_invalid == 12 || hardware_invalid == 13));
  }
  hardware_invalid = 0;
  diag_collect(&api, &info);
  CHECK(info.hardware_status == AX_OK && info.hardware.cpu_hz == 24000000);
  reset_run();
  diag_measure(&ui, DIAG_INTEGER, &result);
  CHECK(result.status == AX_OK && result.completed == 16384 && result.timed &&
        result.timer_hz == 1000000 && result.started == 0xffffffe0u && result.ended == 0x30u &&
        result.delta == 80 && hardware_time_calls == 2 && !times);
  reset_run();
  cancel_after = 3;
  diag_measure(&ui, DIAG_INTEGER, &result);
  CHECK(result.status == AX_E_CANCELLED && result.completed == 768 && result.timed &&
        result.timer_hz == 1000000 && result.delta == 80 && hardware_time_calls == 2 && !times);
  reset_run();
  hardware_time_failure = 1;
  diag_measure(&ui, DIAG_INTEGER, &result);
  CHECK(result.status == AX_OK && result.completed == 16384 && result.timed && !result.timer_hz &&
        result.delta == 32 && hardware_time_calls == 1 && times == 2);
  reset_run();
  hardware_time_failure = 2;
  diag_measure(&ui, DIAG_INTEGER, &result);
  CHECK(result.status == AX_OK && result.completed == 16384 && !result.timed &&
        result.timer_hz == 1000000 && !result.ended && !result.delta && hardware_time_calls == 2 &&
        !times);
  for (hardware_invalid = 1; hardware_invalid <= 15; ++hardware_invalid) {
    if (hardware_invalid == 12 || hardware_invalid == 13)
      continue; /* A failed full snapshot does not invalidate the independent fast timer. */
    reset_run();
    diag_measure(&ui, DIAG_INTEGER, &result);
    CHECK(result.status == AX_OK && result.completed == 16384 && result.timed && !result.timer_hz &&
          result.delta == 32 && !hardware_time_calls && times == 2);
  }
  hardware_invalid = 0;
#endif
  for (information_invalid = 1; information_invalid <= 7; ++information_invalid) {
    before = fat_calls;
    diag_collect(&api, &info);
    CHECK(info.fat_status == AX_E_ABI && info.original_status == AX_E_ABI && fat_calls == before);
  }
  information_invalid = 0;
  information_api.size = offsetof(struct ax_system_information_api, original_space);
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_E_ABI);
  information_api.size = AX_SYSTEM_INFORMATION_STORAGE_BYTES;
  information_api.status = NULL;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_E_ABI);
  information_api.status = fat_status;
  information_unavailable = 1;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_E_UNAVAILABLE && info.original_status == AX_E_UNAVAILABLE);
  information_unavailable = 0;
  api.size = AX_API_V1_8_BYTES - 4;
  before = queries;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_E_UNAVAILABLE && queries == before);
  api.size = sizeof(api);
  api.minor = 7;
  before = queries;
  diag_collect(&api, &info);
  CHECK(info.fat_status == AX_E_UNAVAILABLE && queries == before);
  api.minor = 8;
  before = display_requests;
  CHECK(diag_present(&ui) == AX_OK && display_requests == before + 1);
  display_unavailable = 1;
  CHECK(diag_present(&ui) == AX_E_UNAVAILABLE && display_requests == before + 1);
  display_unavailable = 0;
  text_enabled = 1;
  reset_run();
  diag_measure(&ui, DIAG_OPTIONAL_TEXT, &result);
  CHECK(result.status == AX_OK && result.completed == 256 && text_draws == 32);
  text_api.size = offsetof(struct ax_text_service, draw);
  reset_run();
  diag_measure(&ui, DIAG_OPTIONAL_TEXT, &result);
  CHECK(result.status == AX_E_ABI && !result.timed);
  text_api.size = offsetof(struct ax_text_service, current_language);

  for (invalid_service = 1; invalid_service <= 4; ++invalid_service) {
    reset_run();
    diag_measure(&ui, DIAG_BATCH, &result);
    CHECK(result.status != AX_OK && !result.timed && !submissions);
  }
  invalid_service = 0;
  reset_run();
  diag_measure(&ui, DIAG_BATCH, &result);
  CHECK(result.status == AX_OK && result.completed == 8192 && submissions == 8);
  reset_run();
  submission_error = 2;
  submissions = 0;
  diag_measure(&ui, DIAG_BATCH, &result);
  CHECK(result.status == AX_E_IO && result.completed == 1024 && submissions == 2);
  submission_error = 0;
#endif
  reset_run();
  diag_measure(&ui, DIAG_TEXT, &result);
  CHECK(result.status == AX_OK && result.completed == 256);
  reset_run();
  enforce_ui = 1;
#ifdef AX_API_V1_8_BYTES
  expect_display = 1;
#endif
  const ax_u32 info_keys[] = {AX_KEY_F1, AX_KEY_F2,   AX_KEY_F1,    AX_KEY_F1,
                              AX_KEY_F1, AX_KEY_LEFT, AX_KEY_RIGHT, AX_KEY_F6};
  keys = info_keys;
  key_count = sizeof(info_keys) / sizeof(info_keys[0]);
  before = redraws;

  CHECK(diag_system_main(&api) == 0 && redraws == before + 1 && key_index == key_count);
  CHECK(restorations == 0);
  reset_run();
  const ax_u32 benchmark_keys[] = {AX_KEY_F3, AX_KEY_F1, AX_KEY_F3, AX_KEY_F6};
  keys = benchmark_keys;
  key_count = sizeof(benchmark_keys) / sizeof(benchmark_keys[0]);
  cancel_after = 2;
  before = redraws;

  CHECK(diag_benchmark_main(&api) == 0 && redraws == before + 1 && key_index == key_count);
  CHECK(restorations == 0);
  CHECK(draws > 10000 && !outstanding);
  printf("{\"status\":\"passed\",\"checks\":%u,\"draw_calls\":%u,\"service_headers\":%u}\n", checks,
         draws,
#ifdef AX_API_V1_8_BYTES
         18u
#else
         17u
#endif
  );
  return 0;
}
