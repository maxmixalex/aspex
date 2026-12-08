/* SPDX-License-Identifier: MIT */
#include "aspex_hardware_service.h"
#include "aspex_services.h"

struct probe_record {
  ax_u32 magic, version, bytes, begin_us, end_us, elapsed_us, checksum, reserved;
  struct ax_hardware_snapshot before, after;
};
static const char receipt_name[] = "hardware-v1.bin";

ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* output) {
  if (!call || !output)
    return AX_E_ARGUMENT;
  struct ax_service service;
  service.size = sizeof(service);
  ax_status status = aspex_query_service(api, AX_SERVICE_HARDWARE, AX_HARDWARE_VERSION, &service);
  if (status)
    return status;
  if (service.id != AX_SERVICE_HARDWARE || service.version != AX_HARDWARE_VERSION ||
      !service.table || service.table_bytes < sizeof(struct ax_hardware_api) ||
      !api->file_open_named || !api->file_write || !api->file_close)
    return AX_E_ABI;
  const struct ax_hardware_api* hardware = service.table;
  if (hardware->size < sizeof(*hardware) || hardware->version != AX_HARDWARE_VERSION ||
      !hardware->snapshot || !hardware->microseconds)
    return AX_E_ABI;
  struct probe_record record;
  record.magic = 0x31574841u; /* AHW1, little endian */
  record.version = 1u;
  record.bytes = sizeof(record);
  record.reserved = 0;
  record.before.size = sizeof(record.before);
  status = hardware->snapshot(service.context, &record.before);
  if (!status)
    status = hardware->microseconds(service.context, &record.begin_us);
  if (status)
    return status;
  volatile ax_u32 checksum = 0x31415926u;
  for (ax_u32 i = 0; i < 32768u; ++i)
    checksum = (checksum << 1) ^ (i * 2654435761u);
  record.checksum = checksum;
  status = hardware->microseconds(service.context, &record.end_us);
  record.after.size = sizeof(record.after);
  if (!status)
    status = hardware->snapshot(service.context, &record.after);
  if (status)
    return status;
  record.elapsed_us = record.end_us - record.begin_us;
  if (!record.elapsed_us)
    return AX_E_IO;
  ax_i32 handle = api->file_open_named(api->context, receipt_name, AX_FILE_WRITE);
  if (handle < 0)
    return handle;
  ax_u32 written = 0;
  while (written < sizeof(record)) {
    ax_u32 remaining = sizeof(record) - written;
    ax_i32 count =
        api->file_write(api->context, handle, (const ax_u8*)&record + written, remaining);
    if (count <= 0 || (ax_u32)count > remaining) {
      status = count < 0 ? count : AX_E_IO;
      break;
    }
    written += (ax_u32)count;
  }
  ax_status closed = api->file_close(api->context, handle);
  if (status || closed)
    return status ? status : closed;
  output->kind = AX_RESULT_U32;
  output->value.number = record.elapsed_us;
  return AX_OK;
}
