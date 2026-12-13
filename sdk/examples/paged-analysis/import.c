/* SPDX-License-Identifier: MIT. Stream CSV to little-endian paged records. */
#include "phase.h"
/* Match the cancellation quantum while amortizing filesystem calls. */
static unsigned char input[1024], records[512];
static ax_u32 count, pending, magnitude;
static unsigned digits, negative, sign_seen;
static ax_status flush(const struct analysis_calls* calls) {
  if (!pending)
    return AX_OK;
  ax_status status = calls->write(calls->context, count * 2u - pending, records, pending);
  if (!status)
    pending = 0;
  return status;
}
static ax_status commit_value(const struct analysis_calls* calls) {
  if (!digits)
    return sign_seen ? AX_E_TYPE : AX_OK;
  if (count == ANALYSIS_MAX_VALUES)
    return AX_E_RANGE;
  ax_i32 value = negative ? -(ax_i32)magnitude : (ax_i32)magnitude;
  records[pending++] = (unsigned char)((ax_u32)value & 255u);
  records[pending++] = (unsigned char)(((ax_u32)value >> 8) & 255u);
  ++count;
  magnitude = digits = negative = sign_seen = 0;
  return pending == sizeof(records) ? flush(calls) : AX_OK;
}
ax_status ax_runtime_dispatch(const struct analysis_calls* calls, const struct ax_api* api,
                              ax_i32 file, struct analysis_data* data) {
  if (!calls || calls->size != sizeof(*calls) || calls->abi != ANALYSIS_ABI || !calls->write ||
      !calls->poll || !api || !api->file_read || file < 0 || !data || data->size != sizeof(*data) ||
      data->abi != ANALYSIS_ABI)
    return AX_E_ARGUMENT;
  count = pending = magnitude = digits = negative = sign_seen = 0;
  for (;;) {
    ax_status status = calls->poll(calls->context);
    if (status)
      return status;
    ax_i32 read = api->file_read(api->context, file, input, sizeof(input));
    if (read < 0)
      return read;
    if (read > (ax_i32)sizeof(input))
      return AX_E_IO;
    if (!read)
      break;
    for (ax_i32 i = 0; i < read; ++i) {
      unsigned char byte = input[i];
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
        status = commit_value(calls);
        if (status)
          return status;
      } else
        return AX_E_TYPE;
    }
  }
  ax_status status = commit_value(calls);
  if (!status)
    status = flush(calls);
  if (status || !count)
    return status ? status : AX_E_TYPE;
  data->values = count;
  return AX_OK;
}
