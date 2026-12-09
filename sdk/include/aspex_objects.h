#ifndef ASPEX_ORIGINAL_OBJECTS_SERVICE_H
#define ASPEX_ORIGINAL_OBJECTS_SERVICE_H
#include "aspex_services.h"

#define AX_OBJECTS_VERSION 1u
#define AX_OBJECTS_BACKING_VERSION 2u
#define AX_OBJECT_BACKING_REV19148 1u
#define AX_OBJECT_ROOT_GLOBAL 0u
#define AX_OBJECT_ROOT_COMPLEX 27u
#define AX_OBJECT_ROOT_MATRIX 37u
#define AX_OBJECT_ROOT_LIST 47u
#define AX_OBJECT_ROOT_ANS 57u
#define AX_OBJECT_ROOT_COUNT 58u
#define AX_OBJECT_COMPLEX 3u
#define AX_OBJECT_MATRIX 4u
#define AX_OBJECT_LIST 6u
#define AX_OBJECT_READY 0u
#define AX_OBJECT_LAZY 1u
#define AX_OBJECT_MISSING 2u
/* Original fixed roots are A..Z/theta, Z0..Z9, M0..M9, L0..L9 and Ans.
 * Indices and matrix coordinates are zero-based. A path follows list children.
 * The provider borrows original memory only inside each synchronous call; it
 * never returns an original pointer, allocates an original object, retains one,
 * starts lazy loading, writes a variable or evaluates an expression. Calls are
 * foreground-only. All outputs and path indices belong to the caller.
 *
 * This interface reads the current live root, not a saved file. Root identities
 * are stable; values may change between invocations. A lazy list is reported
 * by inspect as AX_E_UNAVAILABLE with state AX_OBJECT_LAZY. Other read methods
 * return AX_E_UNAVAILABLE without changing their outputs. It is never silently
 * substituted by an empty list or an older persisted copy.
 */
struct ax_object_path {
  ax_u32 root, depth;
  const ax_u32* indices;
};
struct ax_object_root {
  ax_u32 size, id;
  ax_u16 name[4];
};
struct ax_object_info {
  ax_u32 size, kind, state, count, rows, columns;
};
/* Exact finite decimal: sign * (digits[0] + digits[1]/10 + ...)
 * * 10^exponent. Fifteen decimal digits preserve extended original values;
 * compact matrix numbers contain twelve significant digits followed by zeros.
 * sign is -1 or 1, or zero for zero. There are no original header/owner bytes.
 * Nonfinite or unrecognized original numeric forms return AX_E_TYPE. */
struct ax_decimal {
  ax_i32 sign, exponent;
  ax_u8 digits[15], reserved;
};
struct ax_object_number {
  ax_u32 size, kind;
  struct ax_decimal real, imaginary;
};
struct ax_objects_api {
  ax_u32 size;
  ax_status (*root)(void*, ax_u32 ordinal, struct ax_object_root*);
  ax_status (*inspect)(void*, const struct ax_object_path*, struct ax_object_info*);
  ax_status (*number)(void*, const struct ax_object_path*, struct ax_object_number*);
  ax_status (*matrix_number)(void*, const struct ax_object_path*, ax_u32 row, ax_u32 column,
                             struct ax_object_number*);
  /* Copy up to capacity UTF-16 units, without adding a terminator. */
  ax_status (*string)(void*, const struct ax_object_path*, ax_u32 first, ax_u16*, ax_u32 capacity,
                      ax_u32* copied);
};
/* Optional v2 tail. Querying version 1 still returns the exact v1 table.
 * A backing stream is available only for a current lazy fixed L0..L9 root.
 * Opening it never invokes the original getter, changes a root, or starts
 * original deserialization. The token belongs to this foreground scope and
 * uses ordinary file_read/file_seek/file_size/file_close. It is read-only;
 * close consumes it even when reporting I/O failure. Scope exit closes it.
 *
 * Reads, seeks and size queries check the original root identity/header and
 * saved length before and after I/O. A change invalidates this token until
 * close. Cached readers must call file_size before committing a cached value.
 * A live nonlazy object never falls back to an older saved file. Serialized
 * pointer words are stale file data, never addresses an application may use.
 */
struct ax_object_backing {
  ax_u32 size, format, root, bytes;
  ax_i32 file;
};
struct ax_objects_api_v2 {
  struct ax_objects_api copy;
  ax_status (*open_backing)(void*, ax_u32 root, struct ax_object_backing*);
};
/* Checked exact integer conversion, useful to applications without libm.
 * Fractional values and overflow fail without changing the destination. */
static inline ax_status ax_decimal_i32(const struct ax_decimal* decimal, ax_i32* output) {
  if (!decimal || !output || decimal->reserved || decimal->sign < -1 || decimal->sign > 1)
    return AX_E_ARGUMENT;
  ax_u32 nonzero = 0;
  for (ax_u32 i = 0; i < 15; ++i) {
    if (decimal->digits[i] > 9)
      return AX_E_ARGUMENT;
    nonzero |= decimal->digits[i];
  }
  if (!nonzero) {
    *output = 0;
    return AX_OK;
  }
  if (!decimal->sign || decimal->exponent < 0 || decimal->exponent > 9)
    return AX_E_RANGE;
  ax_u32 magnitude = 0, last = (ax_u32)decimal->exponent;
  ax_u32 limit = decimal->sign < 0 ? 0x80000000u : 0x7fffffffu;
  for (ax_u32 i = 0; i <= last; ++i) {
    if (magnitude > (limit - decimal->digits[i]) / 10u)
      return AX_E_RANGE;
    magnitude = magnitude * 10u + decimal->digits[i];
  }
  for (ax_u32 i = last + 1; i < 15; ++i)
    if (decimal->digits[i])
      return AX_E_RANGE;
  *output = decimal->sign < 0 ? -(ax_i32)(magnitude - 1u) - 1 : (ax_i32)magnitude;
  return AX_OK;
}
#ifdef __arm__
#if defined(__cplusplus)
static_assert(sizeof(struct ax_objects_api) == 24, "objects service v1");
static_assert(sizeof(struct ax_objects_api_v2) == 28, "objects service v2");
static_assert(sizeof(struct ax_object_backing) == 20, "owned object backing");
static_assert(sizeof(struct ax_object_number) == 56, "copied original number");
#else
_Static_assert(sizeof(struct ax_objects_api) == 24, "objects service v1");
_Static_assert(sizeof(struct ax_objects_api_v2) == 28, "objects service v2");
_Static_assert(sizeof(struct ax_object_backing) == 20, "owned object backing");
_Static_assert(sizeof(struct ax_object_number) == 56, "copied original number");
#endif
#endif
#endif
