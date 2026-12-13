#include "ax_shell_locale.h"

const char* ax_shell_string(ax_u32 language, enum ax_shell_string_id id) {
  if ((ax_u32)id >= AXS_COUNT)
    return "";
  const char* result =
      language == AX_SHELL_LANGUAGE_CHINESE ? ax_shell_strings_zh_cn[id] : ax_shell_strings_en[id];
  return result ? result : ax_shell_strings_en[id] ? ax_shell_strings_en[id] : "";
}
ax_u32 ax_shell_resolve_language(ax_u32 preference, ax_status stock_status, ax_u32 raw_id) {
  if (preference == AX_SHELL_LANGUAGE_ENGLISH || preference == AX_SHELL_LANGUAGE_CHINESE)
    return preference;
  return stock_status == AX_OK && raw_id == 2u ? AX_SHELL_LANGUAGE_CHINESE
                                               : AX_SHELL_LANGUAGE_ENGLISH;
}
