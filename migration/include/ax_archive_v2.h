#ifndef ASPEX_ARCHIVE_V2_H
#define ASPEX_ARCHIVE_V2_H
#include <stdint.h>

/* Pure bounded wire codecs. No original-OS calls, storage writes, authority to
 * convert/delete, or proof of handle-to-slot identity is provided here.
 * Integers on the wire are little-endian; these C structs are NOT wire layouts.
 * Successful decoders own all returned bytes. Input buffers may then be reused.
 * Decoder outputs are unchanged on failure. Buffers/objects must not overlap.
 */
#define AX_ARCHIVE_V2_MAX_FILES 65536u
#define AX_ARCHIVE_V2_MAX_SLOT 0x03fffffeu
#define AX_ARCHIVE_V2_MAX_FILE_BYTES 0x7fffffffu
#define AX_ARCHIVE_V2_MAX_LFN_SLOTS 20u
#define AX_ARCHIVE_V2_MAX_SLOTS 22u
#define AX_ARCHIVE_V2_MAX_IDENTITY 1152u
#define AX_ARCHIVE_V2_MAX_OPEN 1130u
#define AX_ARCHIVE_V2_SCOPE_BYTES 67u
#define AX_ARCHIVE_V2_END_BYTES 80u
#define AX_ARCHIVE_V2_SEAL_BYTES 64u
#define AX_ARCHIVE_V2_NOT_FOUND 0xf030500cu
#define AX_ARCHIVE_V2_DIRECTORY_END 0xf030501fu

enum ax_archive_v2_status {
  AX_ARCHIVE_V2_OK = 0,
  AX_ARCHIVE_V2_E_ARGUMENT = -1,
  AX_ARCHIVE_V2_E_FORMAT = -2,
  AX_ARCHIVE_V2_E_RANGE = -3,
  AX_ARCHIVE_V2_E_BINDING = -4
};
enum ax_archive_v2_chain {
  AX_ARCHIVE_V2_SFN_ONLY = 1,
  AX_ARCHIVE_V2_VALID_LFN = 2,
  AX_ARCHIVE_V2_UNRESOLVED_LFN = 3
};
enum ax_archive_v2_reason {
  AX_ARCHIVE_V2_NAME_SFN = 0,
  AX_ARCHIVE_V2_NAME_VALID = 1,
  AX_ARCHIVE_V2_NAME_HEADER = 2,
  AX_ARCHIVE_V2_NAME_PADDING = 3,
  AX_ARCHIVE_V2_NAME_LENGTH = 4,
  AX_ARCHIVE_V2_NAME_REDUNDANT = 5,
  AX_ARCHIVE_V2_NAME_COMPONENT = 6
};
enum ax_archive_v2_role { AX_ARCHIVE_V2_SFN = 1, AX_ARCHIVE_V2_LFN = 2, AX_ARCHIVE_V2_OUTER = 3 };
enum ax_archive_v2_boundary { AX_ARCHIVE_V2_DIRECTORY_START = 1, AX_ARCHIVE_V2_OUTER_BOUNDARY = 2 };
struct ax_archive_v2_names {
  uint32_t chain_status, reason, long_bytes, alias_bytes;
  uint8_t long_name[510], alias_name[30]; /* UTF16LE, no terminator */
};
struct ax_archive_v2_identity {
  uint32_t ordinal, size, attributes, sfn_slot, slot_count, boundary_kind;
  uint32_t chain_status, token_low, token_high, long_bytes, alias_bytes, lfn_reason;
  uint8_t sha256[32], long_name[510], alias_name[30];
};
struct ax_archive_v2_open {
  uint32_t long_attempted;
  int32_t long_result;
  uint32_t alias_attempted;
  int32_t alias_result;
  uint32_t selected_kind; /* 1 = long_name; 2 = alias_name in owned identity */
};
struct ax_archive_v2_scope {
  int32_t descriptor;
  uint8_t sha256[32];
};
struct ax_archive_v2_slot {
  uint32_t index, role, token_low, token_high;
  uint8_t raw[32];
};

/* Boolean component validator. UTF16 surrogate units remain opaque. */
int ax_archive_v2_component(const void*, uint32_t bytes);
uint8_t ax_archive_v2_lfn_checksum(const uint8_t raw_sfn[32]);
int32_t ax_archive_v2_alias(const uint8_t raw_sfn[32], uint8_t alias[30], uint32_t* bytes);
/* Each non-null LFN pointer addresses exactly 32 available bytes, nearest first.
 * Malformed bounded LFN observations succeed with UNRESOLVED and no long name.
 * Invalid SFN, missing buffers and over-cap chains fail the whole call. */
int32_t ax_archive_v2_classify(const uint8_t raw_sfn[32], const uint8_t* const* lfn, uint32_t count,
                               struct ax_archive_v2_names*);
int32_t ax_archive_v2_identity_decode(const void*, uint32_t, struct ax_archive_v2_identity*);
/* Explicit directory metadata only: size zero, a nonzero data cluster and
 * directory attribute are required. The regular-file decoders and OPEN/SEAL
 * still reject it. This does not prove a child handle, its parent, FAT chain,
 * enumeration completeness, or permission to remove a directory. */
int32_t ax_archive_directory_classify(const uint8_t[32], const uint8_t* const*, uint32_t,
                                      struct ax_archive_v2_names*);
int32_t ax_archive_directory_identity_decode(const void*, uint32_t, struct ax_archive_v2_identity*);
int32_t ax_archive_directory_identity_encode(uint32_t ordinal, const uint8_t entry[40],
                                             const struct ax_archive_v2_slot*, uint32_t slot_count,
                                             uint32_t boundary_kind, void*, uint32_t capacity,
                                             uint32_t* written);
int32_t ax_archive_v2_open_decode(const void*, uint32_t, const struct ax_archive_v2_identity*,
                                  struct ax_archive_v2_open*);
int32_t ax_archive_v2_scope_decode(const void*, uint32_t, struct ax_archive_v2_scope*);
int32_t ax_archive_v2_end_decode(const void*, uint32_t, const struct ax_archive_v2_scope*,
                                 uint32_t sealed_count, uint32_t last_sfn_slot);
/* CRC is finalized IEEE CRC32 of the DATA bytes (zero for an empty file).
 * The caller, not this record codec, enforces frame order and at least one DATA.
 */
int32_t ax_archive_v2_seal_decode(const void*, uint32_t, const struct ax_archive_v2_identity*,
                                  uint32_t content_bytes, uint32_t content_crc, uint32_t excluded);

/* Encoders use bounded scratch, validate the result, then copy. Output bytes
 * remain unchanged on failure; *written is set to zero before validation.
 * They encode observations only and never perform the represented operations.
 */
int32_t ax_archive_v2_identity_encode(uint32_t ordinal, const uint8_t entry[40],
                                      const struct ax_archive_v2_slot*, uint32_t slot_count,
                                      uint32_t boundary_kind, void*, uint32_t capacity,
                                      uint32_t* written);
int32_t ax_archive_v2_open_encode(const struct ax_archive_v2_identity*,
                                  const struct ax_archive_v2_open*, void*, uint32_t capacity,
                                  uint32_t* written);
int32_t ax_archive_v2_scope_encode(int32_t descriptor, void*, uint32_t capacity, uint32_t* written);
int32_t ax_archive_v2_end_encode(const struct ax_archive_v2_scope*, uint32_t sealed_count,
                                 uint32_t last_sfn_slot, void*, uint32_t capacity,
                                 uint32_t* written);
int32_t ax_archive_v2_seal_encode(const struct ax_archive_v2_identity*, uint32_t content_bytes,
                                  uint32_t content_crc, uint32_t excluded, void*, uint32_t capacity,
                                  uint32_t* written);
#endif
