#include "stock_profile.h"
#include "stock_purge_native.h"

int32_t ax_sp_unlink(const uint16_t* exact_name) {
  return ((int32_t (*)(const uint16_t*))AX_STOCK(FILE_UNLINK))(exact_name);
}
