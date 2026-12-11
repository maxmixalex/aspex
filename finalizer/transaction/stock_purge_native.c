#include "stock_purge_native.h"

int32_t ax_sp_unlink(const uint16_t* exact_name) {
  return ((int32_t (*)(const uint16_t*))0x3b0829u)(exact_name);
}
