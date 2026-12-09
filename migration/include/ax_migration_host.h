#ifndef ASPEX_PRIVATE_MIGRATION_HOST_H
#define ASPEX_PRIVATE_MIGRATION_HOST_H
#include "ax_native_migration.h"
#include "ax_exchange.h"
#include "stock_services.h"

#define AX_MIGRATION_HOST_ABI 1u
/* Private immutable Core call table. No dynamic names, public application
 * imports, retained callbacks, filesystem owners or allocator replacement.
 * The complete table and every borrowed scope outlive this synchronous Shell
 * call. All original-OS functions stay behind the resident ARM adapters. */
struct ax_migration_host {
  ax_u32 size, abi;
  const struct ax_api* services;
  const struct ax_storage_api* storage;
  struct ax_service_scope* (*scope)(void*);
  ax_status (*volume)(struct ax_service_scope*, struct ax_exchange**);
  ax_status (*status)(struct ax_exchange*, struct ax_exchange_status*);
  ax_status (*prepare)(struct ax_exchange*);
  ax_status (*creation_check)(struct ax_service_scope*);
  ax_status (*open)(struct ax_exchange*, const char*, ax_u32, struct ax_exchange_file**);
  ax_status (*read)(struct ax_exchange_file*, void*, ax_u32, ax_u32*);
  ax_status (*write)(struct ax_exchange_file*, const void*, ax_u32, ax_u32*);
  ax_status (*size_of)(struct ax_exchange_file*, ax_u32*);
  ax_status (*close)(struct ax_exchange_file*);
  ax_status (*stat)(struct ax_exchange*, const char*, struct ax_exchange_info*);
  ax_status (*mkdir)(struct ax_exchange*, const char*);
  ax_status (*rename)(struct ax_exchange*, const char*, const char*);
  ax_status (*unlink)(struct ax_exchange*, const char*);
  ax_i32 (*find_first)(struct ax_stock_directory_entry*, const char*);
  ax_i32 (*find_next)(ax_i32, struct ax_stock_directory_entry*);
  ax_i32 (*long_name)(ax_i32, ax_i32, ax_u16*);
  int32_t (*enumerate)(const struct axl_io*, const struct ax_api*, axl_catalog_visitor, void*);
  uint32_t (*upper)(uint32_t); /* Shared FatFs Unicode path comparison. */
};
extern const struct ax_migration_host ax_core_migration_host;
/* Owned solely by the synchronous Shell image, zero outside its call. */
extern const struct ax_migration_host* ax_migration_imports;
ax_status ax_migration_bind(const struct ax_migration_host*);
void ax_migration_unbind(void);
#endif
