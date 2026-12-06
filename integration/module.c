#include "internal.h"
#include "stock_storage.h"
#include "aspex_boot.h"
#include "ax_catalog_runtime.h"

struct gui_id {
  struct gui_id* next;
  uint32_t id;
};
struct gui_ids {
  struct gui_id *head, *tail;
};
static int32_t collect_gui_package(void* context, const struct axl_catalog_entry* entry) {
  struct gui_ids* ids = context;
  if (entry->metadata.h.entry_kind != AXL_ENTRY_GUI)
    return AXL_OK;
  struct gui_id* node = ax_stock_io.allocate(ax_stock_io.user, sizeof(*node));
  if (!node)
    return AXL_E_RESOURCE;
  node->id = entry->record.app_id;
  node->next = 0;
  if (ids->tail)
    ids->tail->next = node;
  else
    ids->head = node;
  ids->tail = node;
  return AXL_OK;
}
static int32_t remove_gui_package(uint32_t id) {
  struct axl_receipt receipt;
  int32_t status = axl_control(&ax_stock_io, &ax_services, AXL_REMOVE, id, &receipt);
  if (receipt.committed) {
    /* Bulk removal is a sequence of ordinary package transactions. Keep
     * each committed row consistent even if a later package is damaged
     * or a bank cleanup fails and the overall operation must stop. */
    struct ax_catalog_result result;
    int32_t catalog_status = ax_catalog_remove(id, &result);
    if (!status && catalog_status)
      status = AXL_E_IO;
    int32_t sync_status = ax_stock_storage_sync();
    if (!status && sync_status)
      status = AXL_E_IO;
  }
  return status;
}

/* The module is zero-linked, copied to an original-OS heap allocation and
 * relocated for every synchronous call. No pointer may escape this entry. */
uintptr_t ax_runtime_dispatch(const struct ax_boot_api* boot,
                              const struct ax_boot_request* request) {
  if (!boot || !request || boot->magic != AX_BOOT_MAGIC || boot->abi_version != AX_BOOT_ABI ||
      boot->bytes < sizeof(*boot) || boot->firmware_revision != AX_REV19148 ||
      !(boot->capabilities & AX_BOOT_CAP_WORKSPACE) ||
      !(boot->capabilities & AX_BOOT_CAP_DISTRIBUTION) ||
      ax_services.negotiate(AX_ABI_MAJOR, AX_ABI_MINOR, AX_REV19148, 0) != AX_OK)
    return request && request->op == AX_BOOT_COMMAND ? 0x3E0134u : (uintptr_t)AX_E_ABI;
  if (request->op == AX_BOOT_COMMAND)
    return (uintptr_t)aspex_dispatch(request->kind, request->argv, request->argc,
                                     boot->runtime_seal);
  if (request->op == AX_BOOT_APP_RECEIVE) {
    if (request->argc != 1 || !request->argv || !*request->argv || !request->appid ||
        !request->kind)
      return (uintptr_t)AX_E_ARGUMENT;
    return (uintptr_t)ax_catalog_receive_distribution(&ax_stock_io, &ax_services, request->app,
                                                      *request->argv, request->kind);
  }
  if (request->op == AX_BOOT_APP_EXPORT) {
    if (request->argc != 1 || !request->argv || !request->app || !request->appid || request->kind)
      return (uintptr_t)AX_E_ARGUMENT;
    *request->argv = 0;
    uint32_t bytes = 0;
    ax_i32 status =
        ax_catalog_export_message(&ax_stock_io, &ax_services, request->app, request->argv, &bytes);
    return status ? (uintptr_t)status : bytes;
  }
  if (request->op == AX_BOOT_APP_MANAGE && !request->argc) {
    if (request->kind == AX_BOOT_REMOVE_ALL_GUI && !request->appid) {
      struct gui_ids ids = {0};
      /* Enumeration is read-only. Finish its complete metadata preflight
       * before any package mutation, and release its snapshot first. */
      int32_t status = axl_enumerate(&ax_stock_io, &ax_services, collect_gui_package, &ids);
      while (ids.head) {
        struct gui_id* node = ids.head;
        ids.head = node->next;
        if (!status)
          status = remove_gui_package(node->id);
        ax_stock_io.release(ax_stock_io.user, node);
      }
      if (!status) {
        int32_t catalog_status = ax_catalog_sync(&ax_stock_io, &ax_services);
        int32_t sync_status = ax_stock_storage_sync();
        if (catalog_status || sync_status)
          status = AXL_E_IO;
      }
      return (uintptr_t)status;
    }
    if (!request->appid)
      return (uintptr_t)AX_E_ARGUMENT;
    if (request->kind == AXL_REMOVE && request->app) {
      /* Original SAVE creates separate named App workspaces. Deleting
       * one Catalog row must preserve other copies and their notes.
       * Only the last row removes the underlying AXF package. */
      struct ax_catalog_result result;
      int32_t status = ax_catalog_remove_copy(request->app, request->appid, &result);
      if (status != AX_CATALOG_LAST_COPY) {
        /* A copy can already have been deleted before its verification
         * reports failure. Preserve that status and flush any change. */
        int32_t sync_status = ax_stock_storage_sync();
        if (!status && sync_status)
          status = AXL_E_IO;
        return (uintptr_t)status;
      }
      struct axl_record record;
      uint32_t file;
      status = axl_find(&ax_stock_io, request->appid, &record, &file);
      if (status == AXL_E_NOTFOUND) {
        /* An imported distribution may be deleted before its first START.
         * A confirmed absent package has no bank transaction to perform. */
        status = ax_catalog_remove(request->appid, &result);
        int32_t sync_status = ax_stock_storage_sync();
        if (!status && sync_status)
          status = AXL_E_IO;
        return (uintptr_t)status;
      }
      if (status)
        return (uintptr_t)status;
    }
    struct axl_receipt receipt;
    ax_i32 status =
        axl_control(&ax_stock_io, &ax_services, request->kind, request->appid, &receipt);
    if (receipt.committed) {
      int32_t catalog_status = ax_catalog_sync_one(&ax_stock_io, &ax_services, receipt.app_id);
      if (!catalog_status)
        catalog_status = ax_catalog_sync(&ax_stock_io, &ax_services);
      if (catalog_status && status == AXL_OK)
        status = AXL_E_IO;
      int32_t sync_status = ax_stock_storage_sync();
      if (sync_status && status == AXL_OK)
        status = AXL_E_IO;
    }
    return (uintptr_t)status;
  }
  if (request->op != AX_BOOT_APP_ACTIVATE || !request->appid || request->argc)
    return (uintptr_t)AX_E_ARGUMENT;
  /* The stable class callback has already selected the original Home
   * view before this independently loaded code borrows G0. */
  struct ax_service_scope scope;
  struct ax_api api;
  struct ax_result result = {AX_RESULT_U32, {.number = 0}};
  struct axl_trace trace;
  const struct ax_call call = {0, 0, 0};
  ax_services_begin(&scope, request->appid, &api);
  scope.runtime_seal = boot->runtime_seal;
  /* Installing the pending package does not execute it. Validate against the
   * available platform services before selecting its particular workspace;
   * the invocation-local API deliberately withholds workspace files until
   * that identity is bound below. */
  ax_i32 status = ax_catalog_prepare_launch(&ax_stock_io, &ax_services, request->app);
  if (!status)
    status = ax_catalog_select_workspace(request->app, &scope, &api);
  if (!status)
    status = axl_run(&ax_stock_io, &api, request->appid, &call, &result, &trace);
  if (result.kind == AX_RESULT_OBJECT) {
    /* A GUI invocation has no original expression dispatcher to accept
     * a fresh count-zero value. Stock dispose-unrooted ignores constants.
     * Ordinary ASPEX() calls retain their normal dispatcher handoff. */
    ((void (*)(void*))0x135DA5u)(result.value.object);
    status = AXL_E_RETURN;
  }
  ax_status cleanup = ax_services_end(&scope);
  ax_catalog_return_home();
  if (status == AXL_OK && cleanup != AX_OK)
    status = AXL_E_IO;
  return (uintptr_t)status;
}
