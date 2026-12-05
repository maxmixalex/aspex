#ifndef ASPEX_STANDARD_C_SDK_H
#define ASPEX_STANDARD_C_SDK_H
#include "aspex.h"
#include <stddef.h>
#ifdef __cplusplus
extern "C"
{
#endif
    /* The API is borrowed until main/exit returns. The application must not keep
     * it across invocations. This SDK has no threads or recursive application run. */
    const struct ax_api *aspex_api(void);
    /* Optional stdout/stderr sink; return bytes accepted, or a negative error.
     * With no sink, standard streams report ENOSYS instead of pretending to print. */
    typedef int (*aspex_output)(int stream, const void *data, size_t bytes);
    void aspex_set_output(aspex_output);
#ifdef __cplusplus
}
#endif
#endif
