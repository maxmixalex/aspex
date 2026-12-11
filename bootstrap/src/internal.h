#ifndef ASPEX_BOOT_INTERNAL_H
#define ASPEX_BOOT_INTERNAL_H
#include "aspex_boot.h"
#include "aspex.h"
struct ax_boot_descriptor {
  const uint16_t* name;
  void* (*invoke)(const struct ax_boot_descriptor*, void**, uint32_t);
  uint32_t alternate, arity, context, evaluate, symbolic, token, syntax;
};
struct ax_boot_gateway {
  struct ax_boot_descriptor descriptor;
  uint32_t kind;
};
_Static_assert(sizeof(struct ax_boot_descriptor) == 36, "stock descriptor");
extern void* aspex_command_entry(const struct ax_boot_descriptor*, void**, uint32_t);
extern const struct ax_boot_descriptor* original_identifier_prologue(const uint8_t*);
extern const struct ax_boot_descriptor* original_rebind_prologue(const uint16_t*);
int32_t ax_boot_read_u31(const void*, uint32_t*);
int32_t ax_boot_manage(uint32_t, uint32_t, const ax_value*, uint32_t*);
/* Read-only: 1 means a newer immutable Runtime than the usable selected bank. */
int32_t ax_boot_bundled_update(uint32_t*, uint32_t*);
uintptr_t ax_boot_dispatch(const struct ax_boot_request*);
int32_t ax_boot_dispatch_maintenance(const struct ax_boot_cold_context*, int32_t*);
struct ax_boot_startup_frame {
  uint32_t stack, saved_r4;
  void* manager;
  void* queue;
  int (*handler)(void*);
  uint32_t reason;
};
uintptr_t ax_boot_startup_prepare(const struct ax_boot_startup_frame*);
uint32_t ax_boot_startup_enter(uint32_t, uint32_t);
uintptr_t ax_boot_call(uintptr_t, const struct ax_boot_api*, const struct ax_boot_request*);
#endif
