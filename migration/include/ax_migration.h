#ifndef ASPEX_MIGRATION_H
#define ASPEX_MIGRATION_H

#include <stdint.h>

/* Internal recovery format operations. The caller owns both the source and
 * result. Allocation failure leaves the original untouched. */
struct ax_migration_memory {
  void* context;
  void* (*allocate)(void*, uint32_t);
  void (*release)(void*, void*);
};
struct ax_migration_result {
  uint8_t* data;
  uint32_t bytes;
  uint32_t bindings;
};

/* 0 success, -1 invalid input, -2 allocation failure. This changes persistent
 * descriptor calls into unresolved identifier calls; it does not implement
 * the removed native functions or fabricate a replacement result. */
int ax_migration_value(const struct ax_migration_memory*, const uint8_t*, uint32_t,
                       struct ax_migration_result*);

enum ax_migration_file_kind {
  AX_MIGRATION_VALUE = 1,
  AX_MIGRATION_PROGRAM = 2,
  AX_MIGRATION_SETTINGS = 3,
  AX_MIGRATION_APP = 4
};
/* The caller first classifies the complete inventory. Function defaults are
 * borrowed from the verified original firmware, not shipped in this library. */
int ax_migration_file(const struct ax_migration_memory*, enum ax_migration_file_kind,
                      const uint8_t*, uint32_t, const uint8_t* function_template,
                      struct ax_migration_result*);

#endif
