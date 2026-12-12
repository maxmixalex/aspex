#include "aspex_c_workers.h"
#if !defined(ASPEX_C_FOREGROUND_BYTES) || !defined(ASPEX_C_WORKER_BYTES) ||                        \
    !defined(ASPEX_C_WORKERS)
#error The worker profile requires explicit foreground and per-worker memory budgets
#endif
const struct aspex_c_worker_config aspex_c_worker_config = {sizeof(struct aspex_c_worker_config),
                                                            ASPEX_C_FOREGROUND_BYTES,
                                                            ASPEX_C_WORKER_BYTES, ASPEX_C_WORKERS};
