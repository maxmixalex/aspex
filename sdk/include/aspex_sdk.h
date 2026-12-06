#ifndef ASPEX_STANDARD_C_SDK_H
#define ASPEX_STANDARD_C_SDK_H
#include "aspex.h"
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
/* The API is borrowed until main/exit returns. The application must not keep
 * it across invocations. This SDK has no threads or recursive application run. */
const struct ax_api* aspex_api(void);
/* Optional stdout/stderr sink; return bytes accepted, or a negative error.
 * With no sink, standard streams report ENOSYS instead of pretending to print. */
typedef int (*aspex_output)(int stream, const void* data, size_t bytes);
void aspex_set_output(aspex_output);
/* fopen/read/write/seek use app-private names by default. "workspace:name"
 * selects this saved App's data; "exchange:/path" selects the shared USB
 * exchange filesystem. Directory iteration uses caller-owned output storage. */
struct aspex_directory;
struct aspex_directory* aspex_opendir(const char* path);
/* One entry: 1; end: 0; error: -1 with errno. */
int aspex_readdir(struct aspex_directory*, struct ax_directory_entry*);
int aspex_closedir(struct aspex_directory*);
#ifdef __cplusplus
}
#endif
#endif
