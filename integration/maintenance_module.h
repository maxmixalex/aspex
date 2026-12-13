#ifndef ASPEX_PRIVATE_MAINTENANCE_MODULE_H
#define ASPEX_PRIVATE_MAINTENANCE_MODULE_H
#include "ax_diagnostic.h"
#include "ax_exchange.h"
#include "ax_sha256.h"
#include "ax_storage_view.h"
#include "stock_services.h"

#define AX_MAINTENANCE_MODULE_ABI 1u
/* Immutable private imports. Core retains every service/volume owner and the
 * original ARM memory adapters. This is neither a public linker nor a new
 * filesystem owner. Only the enclosing Core invocation may bind this table. */
struct ax_maintenance_host {
  ax_u32 size, abi;
  const struct ax_api* services;
  struct ax_service_scope* (*scope)(void*);
  ax_status (*volume)(struct ax_service_scope*, struct ax_exchange**);
  ax_status (*status)(struct ax_exchange*, struct ax_exchange_status*);
  ax_status (*prepare)(struct ax_exchange*);
  ax_status (*creation_check)(struct ax_service_scope*);
  ax_status (*stock_open)(ax_u32, struct ax_exchange**);
  ax_status (*stock_close)(struct ax_exchange*);
  ax_status (*identity)(struct ax_exchange*, struct ax_exchange_stock_identity*);
  ax_status (*sync)(struct ax_exchange*);
  void* (*surface)(void*);
  ax_status (*redraw)(void*);
  void* (*allocate)(void*, ax_u32);
  ax_status (*release)(void*, void*);
  void* (*stock_allocate)(ax_u32);
  void (*stock_release)(void*);
  ax_status (*open)(struct ax_exchange*, const char*, ax_u32, struct ax_exchange_file**);
  ax_status (*read)(struct ax_exchange_file*, void*, ax_u32, ax_u32*);
  ax_status (*write)(struct ax_exchange_file*, const void*, ax_u32, ax_u32*);
  ax_status (*size_of)(struct ax_exchange_file*, ax_u32*);
  ax_status (*close)(struct ax_exchange_file*);
  ax_status (*stat)(struct ax_exchange*, const char*, struct ax_exchange_info*);
  ax_status (*mkdir)(struct ax_exchange*, const char*);
  ax_status (*rename)(struct ax_exchange*, const char*, const char*);
  ax_status (*host_begin)(struct ax_exchange*);
  ax_status (*host_read)(struct ax_exchange*, ax_u32, void*, ax_u32);
  ax_status (*host_write)(struct ax_exchange*, ax_u32, const void*, ax_u32);
  ax_status (*host_eject)(struct ax_exchange*);
  ax_status (*host_end)(struct ax_exchange*);
  void (*sha_begin)(struct ax_sha256*);
  void (*sha_update)(struct ax_sha256*, const void*, uint32_t);
  void (*sha_end)(struct ax_sha256*, uint8_t[32]);
};
struct ax_maintenance_exports {
  ax_u32 size, abi;
  ax_status (*create)(void*, ax_u32);
  ax_status (*transfer)(void*);
  ax_status (*session)(void*, ax_u32, const struct ax_storage_presenter*);
  ax_status (*archive_context)(struct ax_service_scope*, const struct ax_boot_cold_context*,
                               struct ax_diagnostic_context*);
  ax_status (*archive_end)(struct ax_diagnostic_context*);
  /* BUSY retains all imports, callbacks and image owners. A successful retire
   * clears imports only after archive and original USB/quiet owners are gone. */
  ax_status (*retire)(void);
};
extern const struct ax_maintenance_host ax_core_maintenance_host;
extern const struct ax_maintenance_host* ax_maintenance_imports;

struct ax_boot_api;
ax_status ax_maintenance_source_bind(const struct ax_boot_api*);
ax_status ax_maintenance_source_end(void);
ax_status ax_maintenance_scope_end(struct ax_service_scope*);
#endif
