#ifndef ASPEX_STOCK_PROFILE_H
#define ASPEX_STOCK_PROFILE_H

/* Every native build selects one exact original firmware ABI. An omitted
 * revision retains the established Rev19148 build; unknown revisions and
 * unimplemented Rev17818 roles never inherit another firmware's addresses. */
#ifndef ASPEX_STOCK_REVISION
#define ASPEX_STOCK_REVISION 19148
#endif

#if (defined(ASPEX_STOCK_FINALIZER_MODEL) || defined(ASPEX_STOCK_MODEL_NATIVE)) &&                 \
    ASPEX_STOCK_REVISION != 17818
#error "Model-only native admission is only defined for Rev17818"
#endif

#if defined(ASPEX_STOCK_TREE_TRIAL) &&                                                             \
    (ASPEX_STOCK_REVISION != 17818 || ASPEX_STOCK_TREE_TRIAL != 1 ||                               \
     !defined(ASPEX_STOCK_READONLY_MODEL) || !defined(ASPEX_STOCK_CHAIN_TRIAL) ||                  \
     !defined(ASPEX_STOCK_BOOT_QUIET) || !defined(ASPEX_STOCK_WORKER_CONTINUITY) ||                \
     !defined(ASPEX_STOCK_PRODUCER_FENCE) || !defined(ASPEX_STOCK_POWER_LIVE))
#error "Directory observations require the complete Rev17818 read-only model scope"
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
