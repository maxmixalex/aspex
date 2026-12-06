#ifndef ASPEX_ORIGINAL_UNINSTALL_H
#define ASPEX_ORIGINAL_UNINSTALL_H
#include <stdint.h>
#define AX_UNINSTALL_INPUT_LIMIT 12288u
#define AX_UNINSTALL_POOL_BYTES 8192u
#define AX_UNINSTALL_APPROVAL_XOR 0x4158554eu
#define AX_UNINSTALL_MAX_PURGE 64u
/* Read-only observer protocol. No host memory/register writes are required.
 * 1 file chunk, 2 directory end, 3 flush result, 4 observed short alias,
 * 6 original Function template (attributes 0 uninstall, 1 legacy, 2 archive),
 * 7 borrowed startup diagnostic copied as the 96-byte ax_boot_cold_context.
 * Frames 1/4 feed the CRC approval challenge. Type7 never authorizes mutation. */
struct ax_uninstall_chunk {
  uint32_t magic, type, index, size, offset, bytes, attributes, name_bytes;
  int32_t status;
  uint32_t sequence;
  uint16_t name[260];
  uint8_t data[4096];
};
#endif
