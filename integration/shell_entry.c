#include "ax_shell.h"
#include "ax_migration_host.h"
#include <stdint.h>

static const struct ax_shell_ops* active_operations;
static ax_status migrate(void* context) {
  if (!active_operations || context != active_operations->context)
    return AX_E_ARGUMENT;
  return active_operations->migrate_phase(context, ax_native_environment_prepare);
}

/* The private module keeps an ARM entry and has no imported symbol table.
 * All resident dependencies are borrowed API/ops tables for this call only. */
#if defined(ASPEX_SPLIT_MAINTENANCE)
uintptr_t ax_shell_dispatch(const struct ax_api* api, const struct ax_shell_ops* operations) {
#else
uintptr_t ax_runtime_dispatch(const struct ax_api* api, const struct ax_shell_ops* operations) {
#endif
  if (active_operations)
    return (uintptr_t)AX_E_BUSY;
  if (!operations || operations->size < sizeof(*operations) || !operations->migrate_phase)
    return (uintptr_t)AX_E_ABI;
  ax_status status = ax_migration_bind(operations->migration_host);
  if (status)
    return (uintptr_t)status;
  active_operations = operations;
  struct ax_shell_ops local = *operations;
  local.migrate = migrate;
  status = ax_shell_run(api, &local);
  active_operations = 0;
  ax_migration_unbind();
  return (uintptr_t)status;
}
