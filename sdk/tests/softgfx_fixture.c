/* SPDX-License-Identifier: MIT. ARM contract glue; no Runtime or hardware API. */
#include <stdarg.h>
#include <stdint.h>
#include "ax_softgfx.h"

_Static_assert(sizeof(struct axg_image) == 24, "Existing ARM image layout");
_Static_assert(sizeof(struct axg_rect) == 16, "Existing ARM rectangle layout");
_Static_assert(sizeof(struct axg_blend) == 8, "Existing ARM blend layout");
_Static_assert(sizeof(struct axg_mask) == 12, "Additive ARM mask layout");

volatile uint32_t axg_contract_result[5];
int printf(const char* format, ...) {
  (void)format;
  va_list arguments;
  va_start(arguments, format);
  axg_contract_result[0] = 0x41584750u;
  axg_contract_result[1] = va_arg(arguments, unsigned);
  axg_contract_result[2] = va_arg(arguments, unsigned);
  axg_contract_result[3] = 17408;
  axg_contract_result[4] = va_arg(arguments, unsigned);
  va_end(arguments);
  return 0;
}
void __assert_func(const char* file, int line, const char* function, const char* expression) {
  (void)file;
  (void)function;
  (void)expression;
  axg_contract_result[0] = (uint32_t)line;
  for (;;) {
  }
}
