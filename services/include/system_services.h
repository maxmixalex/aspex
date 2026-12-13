#ifndef ASPEX_INTERNAL_SYSTEM_SERVICES_H
#define ASPEX_INTERNAL_SYSTEM_SERVICES_H
#include "stock_services.h"
#include "aspex_text_service.h"
#include "aspex_graphics_service.h"
#include "aspex_transient_service.h"
#include "aspex_system_information_service.h"
#include "aspex_display.h"
#include "aspex_executable_memory_service.h"

ax_status ax_system_query(void*, ax_u32, ax_u32, struct ax_service*);
/* Cold archive helpers borrow only scoped text, display and language reads.
 * This is not the ordinary application service catalogue. */
ax_status ax_system_query_maintenance(void*, ax_u32, ax_u32, struct ax_service*);
extern const struct ax_text_service ax_scoped_text;
extern const struct ax_graphics_api ax_scoped_graphics;
/* Trusted original foreground G0, fixed backing only. No arbitrary pointer
 * readability claim; the original constructor and invocation supply lifetime. */
void* ax_services_graphics_surface(void*);
ax_status ax_services_stock_language(void*, ax_u32*);
ax_status ax_services_display_present(void*);
#endif
