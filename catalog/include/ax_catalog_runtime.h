#ifndef ASPEX_RUNTIME_CATALOG_H
#define ASPEX_RUNTIME_CATALOG_H
#include "ax_catalog.h"
#include "ax_loader.h"
#include "stock_services.h"
/* Adapter status values overlap loader ABI errors. Normalize at each Runtime
 * boundary so a Catalog disk failure cannot be reported as incompatible ABI. */
static inline int32_t ax_catalog_loader_status(int32_t status) {
  switch (status) {
  case AX_CATALOG_OK:
    return AXL_OK;
  case AX_CATALOG_ARGUMENT:
    return AXL_E_ARGUMENT;
  case AX_CATALOG_MEMORY:
    return AXL_E_RESOURCE;
  case AX_CATALOG_IO:
    return AXL_E_IO;
  case AX_CATALOG_CONFLICT:
    return AXL_E_CONFLICT;
  case AX_CATALOG_NOT_FOUND:
    return AXL_E_NOTFOUND;
  default:
    return AXL_E_STATE;
  }
}
/* Call after a committed package-management mutation, including a logical
 * REMOVE commit whose best-effort physical bank erasure reports I/O error.
 * The AXF journal is authoritative; original App objects are its projection. */
int32_t ax_catalog_sync(const struct axl_io*, const struct ax_api*);
/* Reconcile the committed target before scanning unrelated packages. */
int32_t ax_catalog_sync_one(const struct axl_io*, const struct ax_api*, uint32_t app_id);
/* Validate and install an incoming original-App distribution before START.
 * The existing AXF banks/journal remain the sole executable authority. */
int32_t ax_catalog_prepare_launch(const struct axl_io*, const struct ax_api*, struct ax_stock_app*);
/* Validate an incoming typed .hpapp body. With no existing object, validation
 * has no persistent effects and the original receiver registers the App.
 * For the same package ID, commit code and retain the receiver's workspace,
 * Note, Program, numeric settings and name. Zero is success; errors are AXL
 * statuses. The borrowed typed body may be unaligned and is never modified. */
int32_t ax_catalog_receive_distribution(const struct axl_io*, const struct ax_api*,
                                        struct ax_stock_app*, const void*, uint32_t);
/* Import a typed .hpapp from exchange storage. A new name retains its initial
 * workspace and settings with a generated metadata Note until first START;
 * a same-ID name updates shared code without replacing local user content. */
int32_t ax_catalog_import_typed(const struct axl_io*, const struct ax_api*, const uint16_t*,
                                const void*, uint32_t);
/* Views borrow slices from the caller's complete .hpapp or .axapp buffer.
 * Inspection validates the complete embedded AXF, without persistent writes.
 * A typed .hpapp has wire=0 and an empty name; its filename supplies the name. */
struct ax_catalog_distribution_view {
  struct axl_header header;
  uint16_t name[32];
  uint32_t wire;
  const uint8_t* typed;
  uint32_t typed_bytes;
  const uint8_t* package;
  uint32_t package_bytes;
  const char* display_name;
  uint32_t display_name_bytes;
  struct ax_catalog_parts parts;
};
int32_t ax_catalog_inspect_distribution(const struct axl_io*, const struct ax_api*, const void*,
                                        uint32_t, struct ax_catalog_distribution_view*);
int32_t ax_catalog_import_message(const struct axl_io*, const struct ax_api*, const void*,
                                  uint32_t);
/* Explicit Files installation owns *container through io. Its original source
 * file must remain available for retry. New names are registered with a
 * verified, synced pending original file; existing workspaces stay unchanged
 * until commit. Release the container before real SEAL; *container is zero if
 * freed, including later errors. typed_name names a bare typed .hpapp only. */
int32_t ax_catalog_install_distribution(const struct axl_io*, const struct ax_api*, void**,
                                        uint32_t, const uint16_t*);
/* Return one complete original F7 message in stock-owned heap. The permanent
 * caller sends synchronously and releases it after the Runtime has unloaded. */
int32_t ax_catalog_export_message(const struct axl_io*, const struct ax_api*, struct ax_stock_app*,
                                  void**, uint32_t*);
/* Call before the GUI application and after invocation-scope cleanup. The
 * normal OS view switch owns and disposes the Catalog/Home view widgets. */
void ax_catalog_return_home(void);
/* Bind the selected App, not the first row with its package ID. */
ax_status ax_catalog_select_workspace(struct ax_stock_app*, struct ax_service_scope*,
                                      struct ax_api*);
#endif
