#ifndef ASPEX_TRANSFER_SERVICES_H
#define ASPEX_TRANSFER_SERVICES_H

#include "aspex.h"

ax_status ax_storage_status(void*, struct ax_storage_status*);
ax_status ax_storage_create(void*, ax_u32 sectors);
ax_status ax_storage_transfer(void*);
struct ax_storage_presenter;
ax_status ax_storage_session(void*, ax_u32 sectors, const struct ax_storage_presenter*);
ax_status ax_storage_resize(void*, ax_u32);
ax_status ax_storage_original_space(void*, struct ax_storage_space*);

#endif
