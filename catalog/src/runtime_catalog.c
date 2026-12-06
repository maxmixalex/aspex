#include "ax_catalog_runtime.h"

static int32_t sync_entry(void* unused, const struct axl_catalog_entry* entry) {
  (void)unused;
  const struct axl_metadata* m = &entry->metadata;
  struct ax_catalog_result result;
  /* A legacy two-argument native function has no zero-argument START
   * contract. Remove any row created by an older Runtime while retaining
   * its AXF journal, code banks and app data. */
  if (m->h.entry_kind != AXL_ENTRY_GUI)
    return ax_catalog_remove(entry->record.app_id, &result);
  const struct ax_catalog_info info = {entry->record.app_id,
                                       entry->record.version,
                                       entry->record.state == AXL_RECORD_ACTIVE ? AX_CATALOG_ENABLED
                                                                                : 0,
                                       m->h.entry_kind,
                                       m->display_name,
                                       m->display_name_bytes,
                                       m->encoded,
                                       m->encoded_bytes};
  return ax_catalog_upsert(&info, &result);
}
int32_t ax_catalog_sync_one(const struct axl_io* io, const struct ax_api* api, uint32_t id) {
  if (!io || !api || !id)
    return AX_CATALOG_ARGUMENT;
  struct axl_catalog_entry entry = {0};
  uint32_t file;
  int32_t status = axl_find(io, id, &entry.record, &file);
  if (status == AXL_E_NOTFOUND) {
    struct ax_catalog_result result;
    return ax_catalog_remove(id, &result);
  }
  if (status)
    return status;
  status = axl_metadata_read(io, api, id, &entry.metadata);
  if (status)
    return status;
  status = sync_entry(0, &entry);
  axl_metadata_free(io, &entry.metadata);
  return status;
}
int32_t ax_catalog_sync(const struct axl_io* io, const struct ax_api* api) {
  if (!io || !api)
    return AX_CATALOG_ARGUMENT;
  int32_t status = axl_enumerate(io, api, sync_entry, 0);
  if (status)
    return status;
  /* Descending indexes remain valid when original deletion compacts the
   * App array. Only confirmed absence is removal; errors preserve objects. */
  uint32_t n = ax_catalog_stock_count();
  while (n) {
    struct ax_stock_app* app = ax_catalog_stock_at(--n);
    uint32_t id = ax_catalog_stock_id(app);
    if (!id)
      continue;
    struct axl_record record;
    uint32_t file;
    status = axl_find(io, id, &record, &file);
    if (status == AXL_E_NOTFOUND) {
      struct ax_catalog_result result;
      status = ax_catalog_remove(id, &result);
      if (status)
        return status;
      if (n > ax_catalog_stock_count())
        n = ax_catalog_stock_count();
    } else if (status && status != AXL_E_DISABLED)
      return status;
  }
  return AX_CATALOG_OK;
}
void ax_catalog_return_home(void) {
  void* m = *(void* volatile*)0x91A4u;
  if (m)
    ((int (*)(void*, const void*))0x10B5AFu)(m, 0);
  void* surface = *(void* volatile*)0x91A8u;
  if (surface)
    ((void (*)(void*, uint32_t))0x1A7163u)(surface, 0);
}
