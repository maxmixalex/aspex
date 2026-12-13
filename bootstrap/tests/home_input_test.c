#include "home_input.h"
#include <assert.h>
#include <string.h>

static int inspect_status, insert_status;
static uint32_t capacity = 32, inspections, insertions;
static uintptr_t expected_widget = 0x1000;
static uint16_t inserted[AX_HOME_INPUT_MAX + 1];
int32_t ax_boot_home_inspect(struct ax_boot_home_target* output) {
  ++inspections;
  if (inspect_status)
    return inspect_status;
  *output = (struct ax_boot_home_target){expected_widget, capacity};
  return AX_OK;
}
int32_t ax_boot_home_insert(uintptr_t widget, const uint16_t* text) {
  assert(widget == expected_widget);
  ++insertions;
  for (unsigned i = 0; i <= AX_HOME_INPUT_MAX; ++i) {
    inserted[i] = text[i];
    if (!text[i])
      break;
  }
  return insert_status;
}
int main(void) {
  /* ASan sees the actual short objects, not a full object with a short size. */
  struct {
    uint32_t magic, abi, bytes;
  } prefix = {AX_BOOT_MAGIC, AX_BOOT_HOME_INPUT_ABI, 12};
  assert(!ax_boot_home_provider((const void*)&prefix));
  uint32_t short_descriptor = sizeof(short_descriptor);
  struct ax_boot_api boot = {.abi_version = AX_BOOT_HOME_INPUT_ABI,
                             .bytes = sizeof(boot),
                             .capabilities = AX_BOOT_CAP_HOME_INPUT,
                             .home_input = (const void*)&short_descriptor};
  assert(!ax_boot_home_provider(&boot));
  struct ax_boot_home_state state = {0};
  char text[] = "1/2";
  assert(ax_boot_home_capture(NULL, text) == AX_E_ARGUMENT);
  assert(ax_boot_home_capture(&state, NULL) == AX_E_ARGUMENT);
  assert(ax_boot_home_capture(&state, text) == AX_OK);
  text[0] = '9'; /* The application's storage can be gone before completion. */
  assert(state.units == 3 && !insertions);
  assert(ax_boot_home_finish(&state, AX_BOOT_HOME_INPUT_READY) == AX_OK);
  assert(!state.units && insertions == 1 && inserted[0] == '1' && inserted[3] == 0);
  assert(ax_boot_home_finish(&state, AX_BOOT_HOME_INPUT_READY) == AX_E_ARGUMENT);
  assert(insertions == 1);
  static const char* const invalid[] = {
      "", "+", "-", "*", "/", "^", "^2", "a\n", "\x80", "1234567890123456789012345678901"};
  for (unsigned i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
    unsigned before = inspections;
    assert(ax_boot_home_capture(&state, invalid[i]) < 0);
    assert(!state.units && inspections == before);
  }
  assert(ax_boot_home_capture(&state, "123456789012345678901234567890") == AX_OK);
  assert(state.units == 30);
  capacity = 31; /* Original equality branch reallocates: refuse it. */
  assert(ax_boot_home_finish(&state, AX_BOOT_HOME_INPUT_READY) == AX_E_NO_SPACE);
  assert(!state.units && insertions == 1);
  assert(ax_boot_home_capture(&state, "123456789012345678901234567890") == AX_E_NO_SPACE);
  capacity = 32;
  for (int status = AX_E_ARGUMENT; status >= AX_E_NO_SPACE; --status) {
    assert(ax_boot_home_capture(&state, "2^2") == AX_OK);
    inspect_status = status; /* Home, focus, input or firmware changed at exit. */
    assert(ax_boot_home_finish(&state, AX_BOOT_HOME_INPUT_READY) == status);
    assert(!state.units && insertions == 1);
    assert(ax_boot_home_capture(&state, "2^2") == status);
    assert(!state.units);
    inspect_status = 0;
    assert(ax_boot_home_capture(&state, "2^2") == AX_OK);
    unsigned before = inspections;
    assert(ax_boot_home_finish(&state, (uintptr_t)status) == status);
    assert(!state.units && insertions == 1 && inspections == before);
  }
  assert(ax_boot_home_capture(&state, "1/2") == AX_OK);
  assert(ax_boot_home_capture(&state, "3/4") ==
         AX_OK); /* A subsequent app replaces a cancelled exit. */
  assert(ax_boot_home_finish(&state, AX_BOOT_HOME_INPUT_READY) == AX_OK);
  assert(insertions == 2 && inserted[0] == '3');
  assert(ax_boot_home_capture(&state, "1/2") == AX_OK);
  assert(ax_boot_home_capture(&state, "\n") == AX_E_ARGUMENT);
  assert(ax_boot_home_finish(&state, AX_BOOT_HOME_INPUT_READY) == AX_E_ARGUMENT);
  assert(insertions == 2);
  assert(ax_boot_home_capture(&state, "-42") == AX_OK);
  insert_status = AX_E_IO;
  assert(ax_boot_home_finish(&state, AX_BOOT_HOME_INPUT_READY) == AX_E_IO);
  assert(!state.units && insertions == 3);
  return 0;
}
