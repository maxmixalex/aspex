/* SPDX-License-Identifier: MIT. Revisit paged records after the importer retires. */
#include "phase.h"
static unsigned char records[512];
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
ax_status ax_runtime_dispatch(const struct analysis_calls* calls, const struct ax_api* api,
                              ax_i32 file, struct analysis_data* data) {
  (void)api;
  (void)file;
  if (!calls || calls->size != sizeof(*calls) || calls->abi != ANALYSIS_ABI || !calls->read ||
      !calls->poll || !data || data->size != sizeof(*data) || data->abi != ANALYSIS_ABI ||
      !data->values || data->values > ANALYSIS_MAX_VALUES)
    return AX_E_ARGUMENT;
  data->minimum = data->maximum = data->total = 0;
  data->above_mean = 0;
  for (unsigned pass = 0; pass < 2; ++pass)
    for (ax_u32 first = 0; first < data->values;) {
      ax_status status = calls->poll(calls->context);
      if (status)
        return status;
      ax_u32 values = data->values - first;
      if (values > sizeof(records) / 2u)
        values = sizeof(records) / 2u;
      status = calls->read(calls->context, first * 2u, records, values * 2u);
      if (status)
        return status;
      for (ax_u32 i = 0; i < values; ++i) {
        ax_i32 value = records[i * 2u] | ((ax_u32)records[i * 2u + 1u] << 8);
        if (value >= 32768)
          value -= 65536;
        if (!pass) {
          if ((!first && !i) || value < data->minimum)
            data->minimum = value;
          if ((!first && !i) || value > data->maximum)
            data->maximum = value;
          /* 65,535 signed 16-bit inputs and value*count fit signed 32-bit. */
          data->total += value;
        } else if (value * (ax_i32)data->values > data->total)
          ++data->above_mean;
      }
      first += values;
    }
  line(data->lines[0], "Count: ", (ax_i32)data->values);
  line(data->lines[1], "Minimum: ", data->minimum);
  line(data->lines[2], "Maximum: ", data->maximum);
  line(data->lines[3], "Sum: ", data->total);
  line(data->lines[4], "Above mean: ", (ax_i32)data->above_mean);
  return AX_OK;
}
