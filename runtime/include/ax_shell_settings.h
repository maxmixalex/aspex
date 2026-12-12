#ifndef ASPEX_SHELL_SETTINGS_H
#define ASPEX_SHELL_SETTINGS_H
#include "aspex.h"

#define AX_SHELL_SETTINGS_BYTES 32u
#define AX_SHELL_LANGUAGE_AUTO 0u
#define AX_SHELL_LANGUAGE_ENGLISH 1u
#define AX_SHELL_LANGUAGE_CHINESE 2u
#define AX_SHELL_STATUS_REMAINING 0u
#define AX_SHELL_STATUS_PERCENT 1u
#define AX_SHELL_STATUS_AVAILABLE_TOTAL 2u
#define AX_SHELL_STATUS_DUAL_BARS 3u
#define AX_SHELL_STATUS_HIDDEN 4u
#define AX_SHELL_STATUS_BATTERY 5u
#define AX_SHELL_STATUS_CPU 6u
#define AX_SHELL_STATUS_CLOCK 7u
#define AX_SHELL_STATUS_MAX AX_SHELL_STATUS_CLOCK
#define AX_SHELL_SETTINGS_NO_SLOT 2u

struct ax_shell_preferences {
  ax_u32 language, status, sort;
};
struct ax_shell_settings {
  struct ax_shell_preferences values;
  ax_u32 generation, active_slot, valid_slots;
  ax_status blocked;
};

/* Portable 32-byte little-endian version-1 record. Unknown versions return
 * AX_E_ABI; malformed/truncated/checksum-invalid records return AX_E_TYPE.
 * Output arguments are unchanged on failure. All extents are caller-owned;
 * record output must not overlap input preferences. */
void ax_shell_settings_defaults(struct ax_shell_settings*);
ax_status ax_shell_settings_encode(const struct ax_shell_preferences*, ax_u32 generation,
                                   ax_u8 out[AX_SHELL_SETTINGS_BYTES]);
ax_status ax_shell_settings_decode(const ax_u8*, ax_u32 bytes, struct ax_shell_preferences*,
                                   ax_u32* generation);
/* Read-only load of /System/Settings/shell.a and shell.b. No automatic writes.
 * Newest valid record wins by modulo-2^32 serial ordering. Equal-generation
 * disagreement or exactly half-range difference is ambiguous and blocks save.
 * Unknown versions and uncertain I/O also block overwrite. Missing both slots
 * is a normal first use. A corrupt slot can fall back to the other valid slot. */
ax_status ax_shell_settings_load(const struct ax_api*, struct ax_shell_settings*);
/* Explicit save writes the inactive slot, closes it, reads it back and checks
 * the exact record. State changes only on success. Failure retains the former
 * valid slot; every opened handle closes. Readback does not prove power-loss
 * durability beyond the existing filesystem close/sync contract. */
ax_status ax_shell_settings_save(const struct ax_api*, struct ax_shell_settings*,
                                 const struct ax_shell_preferences*);
#endif
