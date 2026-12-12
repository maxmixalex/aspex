#ifndef ASPEX_PRIVATE_MODULE_RESOURCE_H
#define ASPEX_PRIVATE_MODULE_RESOURCE_H
#include "ax_module.h"

/* An ARM branch followed by this fixed, private directory starts the Shell
 * image. The package stays an ordinary AXRT v1 child of an AXRT v2 bank. The
 * offset is its canonical, unrelocated prefix length, not a runtime pointer.
 * The whole Shell CRC covers this directory and the opaque AXRT resource. */
#define AX_MODULE_RESOURCE_MAGIC 0x31524d41u /* AMR1 */
#define AX_MODULE_RESOURCE_ABI 2u
#define AX_MODULE_RESOURCE_BYTES 32u
struct ax_module_resource {
  const struct ax_boot_module_source* parent;
  uint32_t offset;
  struct ax_boot_module_source source;
};

/* Borrows the protected bank source, never a loaded Shell allocation. The
 * caller retains both source objects until its loaded child has retired. */
int32_t ax_module_resource_open(const struct ax_boot_module_source*, struct ax_module_resource*);
/* Load only the verified executable/data prefix. All omitted bytes are one
 * complete tail resource plus at most seven alignment zeros. Original BSS
 * occupies [header.image_bytes, header.image_bytes + header.bss_bytes); its
 * references move down by header.image_bytes - prefix_bytes. No code/data
 * relocation may address the resource. The public AXRT file stays unchanged. */
int32_t ax_module_load_prefix(const struct axl_io*, const struct ax_boot_module_source*,
                              struct ax_module_image*);
#endif
