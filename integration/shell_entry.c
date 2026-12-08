#include "ax_shell.h"
#include <stdint.h>

/* The private module keeps an ARM entry and has no imported symbol table.
 * All resident dependencies are borrowed API/ops tables for this call only. */
uintptr_t ax_runtime_dispatch(const struct ax_api* api, const struct ax_shell_ops* operations) {
  return (uintptr_t)ax_shell_run(api, operations);
}
