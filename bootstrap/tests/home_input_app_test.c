#include "aspex.h"
#include "aspex_display.h"
#include <assert.h>
#include <string.h>

ax_status axf_app_entry(const struct ax_api*, const struct ax_call*, struct ax_result*);
static unsigned pixels, lines, presents, key_index;
static ax_u32 keys[3];
static int token;
static void* surface(void* context) {
  assert(context == &token);
  return &token;
}
static void pixel(void* target, ax_i32 x, ax_i32 y, ax_u32 shade) {
  assert(target == &token && x >= 0 && x < 256 && y >= 0 && y < 127 && shade <= 7 && !presents);
  ++pixels;
}
static void line(void* target, ax_i32 x, ax_i32 y, ax_i32 right, ax_i32 bottom, ax_u32 shade) {
  assert(target == &token && x >= 0 && right < 256 && y >= 0 && bottom < 127 && shade <= 7 &&
         !presents);
  ++lines;
}
static ax_status present(void* context) {
  assert(context == &token && pixels && lines && !presents);
  ++presents;
  return AX_OK;
}
static const struct ax_display_api display = {sizeof(display), present};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* output) {
  assert(context == &token && version == 1 && output->size == sizeof(*output));
  if (id == AX_SERVICE_TEXT)
    return AX_E_UNAVAILABLE;
  assert(id == AX_SERVICE_DISPLAY);
  *output = (struct ax_service){sizeof(*output), id,       version, AX_SERVICE_UI_THREAD,
                                sizeof(display), &display, context};
  return AX_OK;
}
static ax_u32 key_wait(ax_u32 ticks) {
  assert(ticks == 100 && presents == 1 && key_index < 3);
  return keys[key_index++];
}
int main(void) {
  struct ax_api api = {.magic = AX_API_MAGIC,
                       .major = AX_ABI_MAJOR,
                       .minor = AX_ABI_MINOR,
                       .size = sizeof(api),
                       .context = &token,
                       .managed_surface = surface,
                       .pixel = pixel,
                       .line = line,
                       .key_wait = key_wait,
                       .query_service = query};
  const struct ax_call call = {0};
  struct ax_result output = {0};
  for (unsigned scenario = 0; scenario < 3; ++scenario) {
    api.capabilities = AX_CAP_SYSTEM_SERVICES | (scenario == 0 ? 0 : AX_CAP_HOME_INPUT);
    pixels = lines = presents = key_index = 0;
    keys[0] = scenario == 2 ? AX_KEY_F6 : AX_KEY_F1;
    keys[1] = AX_KEY_F6;
    assert(axf_app_entry(&api, &call, &output) == AX_OK);
    if (scenario == 1)
      assert(output.kind == AX_RESULT_HOME_INPUT && !strcmp(output.value.input, "1/2") &&
             key_index == 1);
    else
      assert(output.kind == AX_RESULT_U32 && output.value.number == 0 &&
             key_index == (scenario ? 1u : 2u));
  }
  return 0;
}
