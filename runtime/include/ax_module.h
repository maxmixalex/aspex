#ifndef ASPEX_PRIVATE_MODULE_H
#define ASPEX_PRIVATE_MODULE_H
#include "aspex_boot.h"
#include "ax_loader.h"

/* Private, synchronous Shell module. It borrows the resident Runtime stack;
 * no application stack, public dynamic-link namespace or callback registry. */
struct ax_module_image {
  void* allocation;
  uint8_t* base;
  uintptr_t entry;
  uint32_t bytes;
  /* Validated, published AXRT image; excludes BSS and allocation alignment. */
  uint32_t image_bytes;
};
int32_t ax_module_load(const struct axl_io*, const struct ax_boot_module_source*,
                       struct ax_module_image*);
void ax_module_unload(const struct axl_io*, struct ax_module_image*);
#endif
