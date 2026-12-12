#ifndef ASPEX_MSC_ARCHIVE_H
#define ASPEX_MSC_ARCHIVE_H
#include "aspex_boot.h"
#include <stddef.h>
#include <stdint.h>

/* Disk protocol v1, little-endian throughout. No field is an authentication
 * credential, proof of hardware reset, or permission to convert/delete data.
 * /System/Maintenance/<8hex-sequence>-<32hex-nonce>/native.axs contains this begin,
 * then existing ax_uninstall_chunk frames: exactly 560 header bytes followed
 * by frame.bytes (0..4096) data bytes, never the entire padded C structure.
 * Frame 6 is the 400-byte Function template, 7 the identical startup context,
 * 4 an observed short alias, 1 an ordinary file chunk, 2 successful scan end.
 * Frame 8 is the sole excluded active original container, still consuming its
 * original directory ordinal: name/size match begin exactly; bytes/offset/status
 * are zero. End frame.index counts all original files including this exclusion.
 * Any alias leaves original-name proof incomplete until separate raw LFN
 * evidence exists. It never permits conversion based on content matching. */
#define AX_MSC_ARCHIVE_FORMAT 1u
#define AX_MSC_ARCHIVE_BEGIN_BYTES 256u
#define AX_MSC_ARCHIVE_COMPLETE_BYTES 96u
#define AX_MSC_ARCHIVE_FRAME_BYTES 560u
#define AX_MSC_ARCHIVE_PAYLOAD_BYTES 4096u
#define AX_MSC_ARCHIVE_MAX_FILES 65536u
#define AX_MSC_ARCHIVE_ONLY 1u
#define AX_MSC_ARCHIVE_EXCLUDE_ACTIVE 1u
#define AX_MSC_ARCHIVE_EXCLUDED_FRAME 8u

struct ax_msc_archive_begin {
  uint8_t magic[8]; /* "AXMSCAP1" */
  uint32_t format, bytes, frame_header_bytes, max_payload, flags, revision;
  /* backing_bytes is the exact original file_size, including the 4096-byte
   * integrity area. sectors is the inner MSC capacity. Safe growth rollback
   * may leave a larger allocated tail: backing_bytes >= 4096 + sectors*512,
   * with sector alignment, and both arithmetic and signed I/O limits checked. */
  uint32_t backing_bytes, sectors, volume_generation, selector_generation;
  uint32_t backing_bank, exclude_reason, name_bytes, reserved0;
  struct ax_boot_cold_context context;
  uint16_t backing_name[32];   /* exact UTF16, no embedded NUL/FFFF; unused bytes zero */
  uint32_t reserved[7], crc32; /* IEEE CRC32 over preceding 252 bytes */
};

/* Publish complete.axc only after native.axs has been closed, synchronized,
 * reopened and fully SHA-256 checked. Then close/sync/reopen this record too.
 * No complete record may be published for partial data or a failed directory
 * scan. An interrupted export leaves its partial files and all originals.
 * stream_bytes includes begin and every frame. This SHA binds exclusions,
 * provenance and file bytes; it does not authenticate the calculator. */
struct ax_msc_archive_complete {
  uint8_t magic[8]; /* "AXMSEND1" */
  uint32_t format, bytes, stream_bytes, frame_count, original_file_count, flags;
  uint8_t stream_sha256[32];
  uint32_t sequence;
  uint8_t nonce[16];
  uint32_t reserved[2], crc32; /* IEEE CRC32 over preceding 92 bytes */
};

_Static_assert(sizeof(struct ax_msc_archive_begin) == AX_MSC_ARCHIVE_BEGIN_BYTES,
               "archive begin size");
_Static_assert(offsetof(struct ax_msc_archive_begin, context) == 64, "archive context offset");
_Static_assert(offsetof(struct ax_msc_archive_begin, backing_name) == 160, "archive name offset");
_Static_assert(offsetof(struct ax_msc_archive_begin, crc32) == 252, "archive begin CRC offset");
_Static_assert(sizeof(struct ax_msc_archive_complete) == AX_MSC_ARCHIVE_COMPLETE_BYTES,
               "archive completion size");
_Static_assert(offsetof(struct ax_msc_archive_complete, sequence) == 64, "archive sequence offset");
_Static_assert(offsetof(struct ax_msc_archive_complete, crc32) == 92,
               "archive completion CRC offset");
#endif
