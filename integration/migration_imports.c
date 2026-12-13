#include "ax_migration_host.h"
#include <stddef.h>

const struct ax_migration_host* ax_migration_imports;
ax_status ax_migration_bind(const struct ax_migration_host* host) {
  if (ax_migration_imports)
    return AX_E_BUSY;
  if (!host || host->size != sizeof(*host) || host->abi != AX_MIGRATION_HOST_ABI ||
      !host->services || !host->storage || host->services->size < AX_API_V1_3_BYTES ||
      host->services->magic != AX_API_MAGIC || host->services->major != 1 ||
      host->storage->size <
          offsetof(struct ax_storage_api, status) + sizeof(host->storage->status) ||
      !host->storage->status || !host->scope || !host->volume || !host->status || !host->prepare ||
      !host->creation_check || !host->open || !host->read || !host->write || !host->size_of ||
      !host->close || !host->stat || !host->mkdir || !host->rename || !host->unlink ||
      !host->find_first || !host->find_next || !host->long_name || !host->enumerate || !host->upper)
    return AX_E_ABI;
  ax_migration_imports = host;
  return AX_OK;
}
void ax_migration_unbind(void) {
  ax_migration_imports = 0;
}
