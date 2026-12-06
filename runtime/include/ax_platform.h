#ifndef ASPEX_NATIVE_PLATFORM_H
#define ASPEX_NATIVE_PLATFORM_H
#include "ax_loader.h"
/* Load one ordinary FAT AXF. The returned image is owned by the caller and
 * released with axl_unload(&ax_stock_io,...). No application code runs here. */
int32_t ax_platform_load(void*, const char*, const struct ax_api*, struct axl_image*);
#endif
