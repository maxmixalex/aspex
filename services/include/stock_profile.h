#ifndef ASPEX_STOCK_PROFILE_H
#define ASPEX_STOCK_PROFILE_H

/* Every native build selects one exact original firmware ABI. An omitted
 * revision retains the established Rev19148 build; unknown revisions and
 * unimplemented Rev17818 roles never inherit another firmware's addresses. */
#ifndef ASPEX_STOCK_REVISION
#define ASPEX_STOCK_REVISION 19148
#endif

#if ASPEX_STOCK_REVISION == 19148
#include "stock19148_profile.h"
#define AX_STOCK(role) AX19148_##role
#elif ASPEX_STOCK_REVISION == 17818
#include "stock17818_profile.h"
#define AX_STOCK(role) AX17818_##role
#else
#error "Unsupported original firmware revision"
#endif

#endif
