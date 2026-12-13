/* SPDX-License-Identifier: MIT. Stream signed 16-bit CSV values in bounded RAM. */
#include "phase.h"
static unsigned char block[128];
static ax_u32 count, magnitude;
static ax_i32 minimum, maximum, total;
static unsigned digits, negative, sign_seen;
static ax_status commit_value(void) {
  if (!digits)
    return sign_seen ? AX_E_TYPE : AX_OK;
  if (count == 65535u)
    return AX_E_RANGE;
  ax_i32 value = negative ? -(ax_i32)magnitude : (ax_i32)magnitude;
  if (!count || value < minimum)
    minimum = value;
  if (!count || value > maximum)
    maximum = value;
  ++count;
  /* 65,535 signed 16-bit inputs fit this signed 32-bit sum. */
  total += value;
  magnitude = digits = negative = sign_seen = 0;
  return AX_OK;
}
ax_status ax_runtime_dispatch(const struct ax_api* api, ax_i32 file, struct phase_data* data) {
  if (!api || !api->file_read || file < 0 || !data || data->size != sizeof(*data) ||
      data->abi != PIPELINE_ABI)
    return AX_E_ARGUMENT;
  count = magnitude = digits = negative = sign_seen = 0;
  minimum = maximum = total = 0;
  for (;;) {
    ax_i32 read = api->file_read(api->context, file, block, sizeof(block));
    if (read < 0 || read > (ax_i32)sizeof(block))
      return AX_E_IO;
    if (!read)
      break;
    for (ax_i32 i = 0; i < read; ++i) {
      unsigned char byte = block[i];
      if (byte >= '0' && byte <= '9') {
        ax_u32 digit = byte - '0', limit = negative ? 32768u : 32767u;
        if (magnitude > (limit - digit) / 10u)
          return AX_E_RANGE;
        magnitude = magnitude * 10u + digit;
        digits = 1;
      } else if ((byte == '-' || byte == '+') && !digits && !sign_seen) {
        negative = byte == '-';
        sign_seen = 1;
      } else if (byte == ',' || byte == ' ' || byte == '\n' || byte == '\r' || byte == '\t') {
        ax_status status = commit_value();
        if (status)
          return status;
      } else
        return AX_E_TYPE;
    }
  }
  ax_status status = commit_value();
  if (status || !count)
    return status ? status : AX_E_TYPE;
  data->values = count;
  data->minimum = minimum;
  data->maximum = maximum;
  data->total = total;
  return AX_OK;
}
