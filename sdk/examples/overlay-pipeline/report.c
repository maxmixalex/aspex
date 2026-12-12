/* SPDX-License-Identifier: MIT. Format caller-owned results after analysis retires. */
#include "phase.h"
static char digits[12];
static void line(char* output, const char* label, ax_i32 value) {
  while (*label)
    *output++ = *label++;
  ax_u32 magnitude = (ax_u32)value, used = 0;
  if (value < 0) {
    *output++ = '-';
    magnitude = 0u - magnitude;
  }
  do {
    digits[used++] = (char)('0' + magnitude % 10u);
    magnitude /= 10u;
  } while (magnitude);
  while (used)
    *output++ = digits[--used];
  *output = 0;
}
ax_status ax_runtime_dispatch(const struct ax_api* api, ax_i32 file, struct phase_data* data) {
  (void)api;
  (void)file;
  if (!data || data->size != sizeof(*data) || data->abi != PIPELINE_ABI || !data->values ||
      data->values > 65535u || data->minimum > data->maximum)
    return AX_E_ARGUMENT;
  line(data->lines[0], "Count: ", (ax_i32)data->values);
  line(data->lines[1], "Minimum: ", data->minimum);
  line(data->lines[2], "Maximum: ", data->maximum);
  line(data->lines[3], "Sum: ", data->total);
  return AX_OK;
}
