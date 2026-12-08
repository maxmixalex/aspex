#include "home_input.h"

static int32_t target(uint32_t units, struct ax_boot_home_target* output) {
  int32_t status = ax_boot_home_inspect(output);
  if (status)
    return status;
  /* Original insertion reallocates even at equality. Keep that branch
   * unreachable; a default 32-unit buffer safely holds at most 30 units. */
  return output->capacity > units + 1u ? AX_OK : AX_E_NO_SPACE;
}
int32_t ax_boot_home_capture(void* context, const char* text) {
  struct ax_boot_home_state* state = context;
  if (!state)
    return AX_E_ARGUMENT;
  /* A previous app may have failed cleanup and returned to the Shell. Only
   * the enclosing final READY authorizes a commit; each new capture replaces
   * that abandoned request, including clearing it on validation failure. */
  state->units = 0;
  if (!text)
    return AX_E_ARGUMENT;
  uint32_t units = 0;
  while (text[units]) {
    if (units == AX_HOME_INPUT_MAX)
      return AX_E_RANGE;
    if ((unsigned char)text[units] < 32u || (unsigned char)text[units] > 126u)
      return AX_E_ARGUMENT;
    ++units;
  }
  if (!units)
    return AX_E_ARGUMENT;
  /* Stock prefixes standalone operators with Ans. A handoff must preserve
   * the exact text, so refuse these special native keystroke tokens. */
  if ((units == 1 &&
       (text[0] == '+' || text[0] == '-' || text[0] == '*' || text[0] == '/' || text[0] == '^')) ||
      (units == 2 && text[0] == '^' && text[1] == '2'))
    return AX_E_TYPE;
  struct ax_boot_home_target destination;
  int32_t status = target(units, &destination);
  if (status)
    return status;
  for (uint32_t i = 0; i <= units; ++i)
    state->text[i] = (unsigned char)text[i];
  state->units = units;
  return AX_OK;
}
int32_t ax_boot_home_finish(struct ax_boot_home_state* state, uintptr_t result) {
  uint32_t units = state->units;
  state->units = 0; /* Never retain a pending action across a rejected exit. */
  if (result != AX_BOOT_HOME_INPUT_READY)
    return (int32_t)result;
  if (!units || units > AX_HOME_INPUT_MAX || state->text[units])
    return AX_E_ARGUMENT;
  struct ax_boot_home_target destination;
  int32_t status = target(units, &destination);
  return status ? status : ax_boot_home_insert(destination.widget, state->text);
}
