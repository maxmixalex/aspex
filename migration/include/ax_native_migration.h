#ifndef ASPEX_NATIVE_MIGRATION_H
#define ASPEX_NATIVE_MIGRATION_H
#include "ax_environment.h"
#include "ax_loader.h"
#include "ax_catalog.h"
#include "ax_migration_status.h"

/* Original-OS bindings stay in the identity-checked integration adapter.
 * The migration engine never starts an application or rewrites a source. */
struct ax_native_legacy_backend {
  void* context;
  ax_u32 (*count)(void*);
  struct ax_stock_app* (*at)(void*, ax_u32);
  ax_status (*typed_open)(void*, ax_u32, const ax_u16*, ax_i32*);
  ax_status (*program_source)(void*, struct ax_stock_app*, const void**, ax_u32*);
  ax_status (*select_platform)(void*);
  void (*remove)(void*, struct ax_stock_app*);
  ax_status (*typed_remove)(void*, ax_u32, const ax_u16*);
};
ax_status ax_native_environment_prepare(struct ax_service_scope*, const struct axl_io*,
                                        const struct ax_native_legacy_backend*);
ax_status ax_stock_environment_prepare(struct ax_service_scope*);
typedef ax_status (*ax_native_prepare)(struct ax_service_scope*, const struct axl_io*,
                                       const struct ax_native_legacy_backend*);
ax_status ax_stock_environment_prepare_with(struct ax_service_scope*, ax_native_prepare);
#endif
