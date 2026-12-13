#ifndef ASPEX_FINALIZER_ADMISSION_H
#define ASPEX_FINALIZER_ADMISSION_H
#include "ax_removal_protocol.h"
#include <stddef.h>

/* The first entry is deliberately restricted to an independently copied model
 * NAND. Its immutable loader supplies an AXFADM01 package made only after the
 * host has reopened and verified the actual durable external backup and the
 * explicit transaction authorization. A hash is not evidence of physical host
 * durability or user consent. No device/USB admission is implemented here.
 *
 * FINALIZER_IMAGE identifies the complete separate AXRT executable artifact,
 * not the enclosing SB. The latter, original SB, installed extent and copied
 * NAND are independently bound by the host deployment receipt. BSS is excluded
 * from executable identity; every loaded image byte, including relocations,
 * is inverse-relocated into the original AXRT SHA/CRC stream on every check.
 * The fixed loader still embeds that complete artifact. Resident evidence
 * omits only its immutable image payload; initialized mutable data is forbidden
 * by the independently checked component builder.
 */
#define AX_FINALIZER_ADMISSION_HEADER 1024u
#define AX_FINALIZER_ADMISSION_SEGMENTS 9u
#define AX_FINALIZER_ADMISSION_MAX_PACKAGE 196608u
#define AX_FINALIZER_ADMISSION_MAX_RESIDENT (75u * 4096u)
#define AX_FINALIZER_ADMISSION_MODE_OFFSET 96u
#define AX_FINALIZER_ADMISSION_CAPTURE_MODE 0u
#define AX_FINALIZER_ADMISSION_CONTINUE_MODE 1u
#define AX_FINALIZER_CONTROL_PROOF_BYTES 1024u
struct ax_finalizer_admission {
  const uint8_t* package;
  uint32_t package_bytes; /* canonical AXFADM01 wire extent, including the code payload */
  const uint8_t* live_image;
  uint32_t live_bytes;           /* complete image plus BSS; both remain resident */
  uint32_t image_bytes;          /* immutable loaded prefix; excludes mutable BSS */
  uint32_t stored_package_bytes; /* physical package extent: package_bytes - image_bytes */
};
/* No grant is cached. Both calls rehash the actual independent evidence and
 * compare the actual relocated executable. READY is the immutable template;
 * terminal also checks the completed, status-zero, typed-zero sealed record.
 * Callers must separately prove the actual native inventory and durable pair.
 */
int32_t ax_finalizer_admission_check(const struct ax_finalizer_admission*);
int32_t ax_finalizer_admission_terminal(const struct ax_finalizer_admission*,
                                        const uint8_t sealed_record[512]);
/* Conservative on malformed/overflowed ranges. Includes this object, complete
 * stored package, and immutable relocated executable prefix. Mutable resident BSS
 * (including callers and their stack) is intentionally not evidence. */
int ax_finalizer_admission_overlap(const struct ax_finalizer_admission*, const void*, size_t);
/* Hash the complete canonical package after full admission validation. On any
 * error, output is unchanged. The output may not overlap immutable evidence.
 */
int32_t ax_finalizer_admission_digest(const struct ax_finalizer_admission*, uint8_t digest[32]);
/* Returns an immutable contiguous package segment by v2 binding index after
 * validation. FINALIZER_IMAGE is deliberately rejected: its payload is only
 * available as an inverse-relocated stream, never a fabricated contiguous span.
 * ORIGINAL_IMAGE and TERMINAL_INVENTORY are typed digests, not byte segments.
 * Errors leave both outputs unchanged.
 */
int32_t ax_finalizer_admission_segment(const struct ax_finalizer_admission*, uint32_t binding,
                                       const uint8_t** data, uint32_t* bytes);
/* Cold model continuation only. Exact 1024-byte AXFCTL01 proof was passively
 * exported, fsynced and independently reopened before this second immutable
 * image was assembled. Its sealed record binds the unchanged original READY
 * transaction; fresh native presence/all-FREE proofs remain mandatory. */
int32_t ax_finalizer_admission_control_proof(const struct ax_finalizer_admission*,
                                             const uint8_t** proof);
#endif
