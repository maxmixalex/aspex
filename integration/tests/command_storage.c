/* Host fault injection at the normal command boundary. The stock storage
 * helper itself and actual NAND durability are verified separately. */
#include "internal.h"
#include "stock_storage.h"
#include "stock_value.h"
#include "ax_catalog_runtime.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

static struct
{
    uint32_t operation, argument, committed;
    int32_t control_status, projection_status, barrier_status;
    struct axl_receipt *receipt;
    char order[16];
} state;
static ax_u32 result_number;
static void event(char value)
{
    size_t length = strlen(state.order);
    assert(length + 1 < sizeof(state.order));
    state.order[length] = value;
}
static ax_status negotiate(ax_u32 major, ax_u32 minor, ax_u32 revision, ax_u32 caps)
{
    assert(major == AX_ABI_MAJOR && minor == AX_ABI_MINOR && revision == AX_REV19148 && !caps);
    return AX_OK;
}
static ax_status read_u31(const ax_value *value, ax_u32 *out)
{
    *out = *(const ax_u32 *)value;
    return AX_OK;
}
const struct ax_api ax_services = {.negotiate = negotiate, .read_u31 = read_u31};
const struct axl_io ax_stock_io = {0};
ax_value *ax_stock_result_u32(ax_u32 value)
{
    result_number = value;
    return (ax_value *)&result_number;
}
int32_t axl_control(const struct axl_io *io, const struct ax_api *api, uint32_t op, uint32_t arg,
                    struct axl_receipt *receipt)
{
    assert(io == &ax_stock_io && api == &ax_services);
    assert(op == state.operation && arg == state.argument);
    event('c');
    *receipt = (struct axl_receipt){.app_id = 5,
                                    .version = 65537,
                                    .committed = state.committed,
                                    .status = state.control_status};
    state.receipt = receipt;
    return state.control_status;
}
int32_t ax_catalog_sync_one(const struct axl_io *io, const struct ax_api *api, uint32_t id)
{
    assert(io == &ax_stock_io && api == &ax_services && id == 5 && state.receipt->committed);
    event('t');
    return state.projection_status;
}
int32_t ax_catalog_sync(const struct axl_io *io, const struct ax_api *api)
{
    assert(io == &ax_stock_io && api == &ax_services && state.receipt->committed);
    event('s');
    return 0;
}
int32_t ax_stock_storage_sync(void)
{
    assert(state.receipt->committed == state.committed && state.committed);
    event('b');
    return state.barrier_status;
}

/* No application, upload or GUI operation is part of this command fixture. */
void ax_services_begin(struct ax_service_scope *scope, ax_u32 id, struct ax_api *api)
{
    (void)scope;
    (void)id;
    (void)api;
    abort();
}
ax_status ax_services_end(struct ax_service_scope *scope)
{
    (void)scope;
    abort();
}
int32_t axl_run(const struct axl_io *io, const struct ax_api *api, uint32_t id,
                const struct ax_call *call, struct ax_result *result, struct axl_trace *trace)
{
    (void)io;
    (void)api;
    (void)id;
    (void)call;
    (void)result;
    (void)trace;
    abort();
}
ax_i32 ax_stock_hex(const ax_value *value, ax_u8 *out, ax_u32 capacity)
{
    (void)value;
    (void)out;
    (void)capacity;
    abort();
}
int32_t axl_put(const struct axl_io *io, uint32_t offset, uint32_t value)
{
    (void)io;
    (void)offset;
    (void)value;
    abort();
}
int32_t axl_put_bytes(const struct axl_io *io, uint32_t offset, const void *data, uint32_t bytes)
{
    (void)io;
    (void)offset;
    (void)data;
    (void)bytes;
    abort();
}
static void *dispatch(uint32_t operation, uint32_t argument)
{
    state.operation = operation;
    state.argument = argument;
    void *arguments[] = {&operation, &argument};
    return aspex_dispatch(2, arguments, 2);
}
int main(void)
{
    const uint32_t operations[] = {AXL_SEAL, AXL_REMOVE, AXL_DISABLE, AXL_ENABLE};
    for (unsigned i = 0; i < sizeof(operations) / sizeof(operations[0]); ++i)
    {
        memset(&state, 0, sizeof(state));
        state.committed = 1;
        assert(dispatch(operations[i], 5) == &result_number && result_number == 5);
        assert(!strcmp(state.order, "ctsb"));
    }
    memset(&state, 0, sizeof(state));
    assert(dispatch(AXL_INSPECT, 5) == &result_number && result_number == 65537);
    assert(!strcmp(state.order, "c"));

    memset(&state, 0, sizeof(state));
    state.control_status = AXL_E_CRC;
    assert(dispatch(AXL_SEAL, 0) == (void *)0x3E0134);
    assert(!strcmp(state.order, "c"));

    memset(&state, 0, sizeof(state));
    state.committed = 1;
    state.barrier_status = -777;
    assert(dispatch(AXL_SEAL, 0) == (void *)0x3E0134);
    assert(!strcmp(state.order, "ctsb"));

    memset(&state, 0, sizeof(state));
    state.committed = 1;
    state.projection_status = AX_CATALOG_IO;
    assert(dispatch(AXL_DISABLE, 5) == (void *)0x3E0134);
    assert(!strcmp(state.order, "ctb"));

    memset(&state, 0, sizeof(state));
    state.committed = 1;
    state.control_status = AXL_E_IO;
    assert(dispatch(AXL_REMOVE, 5) == (void *)0x3E0134);
    assert(!strcmp(state.order, "ctsb"));
    return 0;
}
