#include "aspex_boot.h"

const struct ax_boot_home_input* ax_boot_home_provider(const struct ax_boot_api* boot) {
  if (boot->abi_version < AX_BOOT_HOME_INPUT_ABI || boot->bytes < sizeof(*boot) ||
      !(boot->capabilities & AX_BOOT_CAP_HOME_INPUT))
    return 0;
  const struct ax_boot_home_input* home = boot->home_input;
  return home && home->bytes >= sizeof(*home) && home->capture ? home : 0;
}
