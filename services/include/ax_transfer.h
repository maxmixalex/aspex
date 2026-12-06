#ifndef ASPEX_TRANSFER_SERVICES_H
#define ASPEX_TRANSFER_SERVICES_H

#include "aspex.h"

ax_status ax_storage_status(void*, struct ax_storage_status*);
ax_status ax_storage_create(void*, ax_u32 sectors);
ax_status ax_storage_transfer(void*);

#endif
