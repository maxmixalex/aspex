#ifndef ASPEX_PRIVATE_MODULE_H
#define ASPEX_PRIVATE_MODULE_H
#include "aspex_boot.h"
#include "ax_loader.h"

/* Private, synchronous Shell module. It borrows the resident Runtime stack;
 * no application stack, public dynamic-link namespace or callback registry. */
#define AX_MODULE_READ_BYTES 2048u
/* One bounded foreground-stack buffer is reused for CRC and relocation reads.
 * Parent-resource validation returns before the image loader allocates its
 * own buffer; these two buffers are never live together. This is not the SDK
 * overlay loader, which retains its separate application-stack budget. */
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
