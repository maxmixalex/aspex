#include "internal.h"
#include "stock_storage.h"
#include "stock_value.h"
#ifdef ASPEX_CATALOG
#include "ax_catalog_runtime.h"
#endif
enum
{
    GATE_RUN = 1,
    GATE_CONTROL = 2,
    GATE_PUT = 3
};
/* A normal compiled return boundary, also suitable for read-only observation.
 * The host never supplies a computed result or changes the guest PC. */
__attribute__((noinline)) void *aspex_finish(ax_i32 status, const struct ax_result *result)
{
    if (status != AXL_OK)
        return (void *)0x3E0134;
    if (result->kind == AX_RESULT_OBJECT)
        return result->value.object;
    if (result->kind != AX_RESULT_U32)
        return (void *)0x3E0134;
    return ax_stock_result_u32(result->value.number);
}
void *aspex_dispatch(ax_u32 kind, void **argv, ax_u32 n)
{
    struct ax_result result = {AX_RESULT_U32, {.number = 0}};
    ax_u32 first, second;
    ax_i32 status = AXL_E_ARGUMENT;
    if (n != (kind == GATE_RUN ? 3u : 2u) ||
        ax_services.negotiate(AX_ABI_MAJOR, AX_ABI_MINOR, AX_REV19148, 0) != AX_OK ||
        ax_services.read_u31(argv[0], &first) != AX_OK)
        return aspex_finish(status, &result);
    if (kind == GATE_RUN)
    {
        const struct ax_call call = {2, (const ax_value *const *)(argv + 1), argv[n]};
        struct axl_trace trace;
        struct ax_service_scope scope;
        struct ax_api api;
        ax_services_begin(&scope, first, &api);
        status = axl_run(&ax_stock_io, &api, first, &call, &result, &trace);
        ax_status cleanup = ax_services_end(&scope);
        /* A new stock OBJECT must reach its dispatcher even if a final file
         * close reports an error. Native apps finish resources before making
         * an OBJECT; dropping that unrooted result here would lose ownership. */
        if (status == AXL_OK && cleanup != AX_OK && result.kind != AX_RESULT_OBJECT)
            status = AXL_E_IO;
    }
    else if (kind == GATE_PUT && ax_services.type(argv[1]) == AX_VALUE_STRING)
    {
        ax_u8 block[256];
        ax_i32 bytes = ax_stock_hex(argv[1], block, sizeof(block));
        if (bytes >= 0)
        {
            status = axl_put_bytes(&ax_stock_io, first, block, (ax_u32)bytes);
            result.value.number = first + (ax_u32)bytes;
        }
    }
    else if (ax_services.read_u31(argv[1], &second) == AX_OK)
    {
        if (kind == GATE_PUT)
        {
            status = axl_put(&ax_stock_io, first, second);
            result.value.number = first + 2u;
        }
        else if (kind == GATE_CONTROL)
        {
            struct axl_receipt receipt;
            status = axl_control(&ax_stock_io, &ax_services, first, second, &receipt);
            /* A committed removal can report later bank-cleanup I/O failure.
             * Reconcile and persist that commit even when a later step fails.
             * A barrier failure reports I/O; it does not undo the receipt. */
            if (receipt.committed)
            {
#ifdef ASPEX_CATALOG
                int32_t catalog_status =
                    ax_catalog_sync_one(&ax_stock_io, &ax_services, receipt.app_id);
                if (!catalog_status)
                    catalog_status = ax_catalog_sync(&ax_stock_io, &ax_services);
                if (catalog_status && status == AXL_OK)
                    status = AXL_E_IO;
#endif
                int32_t sync_status = ax_stock_storage_sync();
                if (sync_status && status == AXL_OK)
                    status = AXL_E_IO;
            }
            if (status == AXL_OK)
                result.value.number = first == AXL_INSPECT      ? receipt.version
                                      : first == AXL_STAGE_SIZE ? receipt.staged_bytes
                                                                : receipt.app_id;
        }
    }
    return aspex_finish(status, &result);
}
