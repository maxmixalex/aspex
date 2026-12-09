#ifndef ASPEX_OBJECT_READER_H
#define ASPEX_OBJECT_READER_H
#include "aspex_objects.h"

#define AX_OBJECT_READER_CACHE_BYTES 512u
#define AX_OBJECT_READER_MAX_DEPTH 16u
#define AX_OBJECT_READER_STRING_UNITS 64u

/* Application-owned, optional SDK decoder for service ID9 version2. The
 * reader never allocates. Zero-initialize it and keep it in its creating
 * foreground scope until close; do not copy it or share it with a worker.
 * The three nonzero limits are chosen by the application. max_depth is at
 * most16 (root depth0), and max_bytes must fit a signed file offset.
 *
 * open validates the complete structural stream, bounded by all three limits.
 * It supports real, integer, complex, string, matrix and nested list records;
 * other original types are rejected. Saved pointer words are skipped, never
 * followed. Opening a current live nonlazy root is not a disk fallback.
 *
 * Every operation checks the provider's identity/length before publishing
 * copied output, including a cache hit. I/O, structural and identity failures latch
 * until close. Range/type errors on a valid selection do not invalidate the
 * reader. Outputs remain unchanged on failure. string copies at most64 UTF-16
 * units per call, without a terminator. Close consumes the token even on I/O
 * failure; abandoning it still leaves cleanup with its Runtime scope.
 */
struct ax_object_reader_limits {
  ax_u32 max_bytes, max_nodes, max_depth;
};
struct ax_object_reader {
  const struct ax_api* api;
  struct ax_object_backing backing;
  struct ax_object_reader_limits limits;
  ax_u32 cache_offset, cache_bytes;
  ax_status error;
  ax_u8 cache[AX_OBJECT_READER_CACHE_BYTES];
};
ax_status ax_object_reader_open(struct ax_object_reader*, const struct ax_api*, ax_u32 root,
                                const struct ax_object_reader_limits*);
ax_status ax_object_reader_close(struct ax_object_reader*);
ax_status ax_object_reader_inspect(struct ax_object_reader*, const struct ax_object_path*,
                                   struct ax_object_info*);
ax_status ax_object_reader_number(struct ax_object_reader*, const struct ax_object_path*,
                                  struct ax_object_number*);
ax_status ax_object_reader_matrix_number(struct ax_object_reader*, const struct ax_object_path*,
                                         ax_u32 row, ax_u32 column, struct ax_object_number*);
ax_status ax_object_reader_string(struct ax_object_reader*, const struct ax_object_path*,
                                  ax_u32 first, ax_u16*, ax_u32 capacity, ax_u32* copied);
#ifdef __arm__
#if defined(__cplusplus)
static_assert(sizeof(struct ax_object_reader) == 560, "bounded object reader");
#else
_Static_assert(sizeof(struct ax_object_reader) == 560, "bounded object reader");
#endif
#endif
#endif
