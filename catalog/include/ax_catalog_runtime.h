#ifndef ASPEX_RUNTIME_CATALOG_H
#define ASPEX_RUNTIME_CATALOG_H
#include "ax_catalog.h"
#include "ax_loader.h"
#include "stock_services.h"
/* Call after a committed package-management mutation, including a logical
 * REMOVE commit whose best-effort physical bank erasure reports I/O error.
 * The AXF journal is authoritative; original App objects are its projection. */
int32_t ax_catalog_sync(const struct axl_io*, const struct ax_api*);
/* Reconcile the committed target before scanning unrelated packages. */
int32_t ax_catalog_sync_one(const struct axl_io*, const struct ax_api*, uint32_t app_id);
/* Call before the GUI application and after invocation-scope cleanup. The
 * normal OS view switch owns and disposes the Catalog/Home view widgets. */
void ax_catalog_return_home(void);
/* Bind the selected App, not the first row with its package ID. */
ax_status ax_catalog_select_workspace(struct ax_stock_app*, struct ax_service_scope*,
                                      struct ax_api*);
#endif
