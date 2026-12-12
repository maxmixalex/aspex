#ifndef ASPEX_INTEGRATION_INTERNAL_H
#define ASPEX_INTEGRATION_INTERNAL_H
#include "aspex.h"
#include "ax_loader.h"
#include "stock_services.h"
#include "stock_memory.h"
extern const struct axl_io ax_stock_io;
struct ax_boot_api;
struct ax_boot_request;
uintptr_t ax_runtime_session(const struct ax_boot_api*, const struct ax_boot_request*);
void ax_runtime_dispose_object(void*);
void* aspex_dispatch(ax_u32 kind, void** argv, ax_u32 count, int32_t (*runtime_seal)(uint32_t*));
void* aspex_finish(ax_i32 status, const struct ax_result* result);
#endif
