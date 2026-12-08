#ifndef ASPEX_STANDARD_C_SDK_H
#define ASPEX_STANDARD_C_SDK_H
#include "aspex.h"
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
/* The API is borrowed for this invocation; never retain it across invocations.
 * The C library and this facade belong to the foreground. Optional computation
 * tasks have a separate restricted contract in aspex_threads.h. No recursive
 * application run is provided. */
const struct ax_api* aspex_api(void);
/* Optional stdout/stderr sink; return bytes accepted, or a negative error.
 * With no sink, standard streams report ENOSYS instead of pretending to print. */
typedef int (*aspex_output)(int stream, const void* data, size_t bytes);
void aspex_set_output(aspex_output);
/* Relative leaves use /Data/<application-id>/ and survive AXF moves/renames.
 * "ASPEX:/path", "aspex:/path" and "/path" select the shared FAT volume.
 * Legacy "exchange:/path" remains an alias; "workspace:name" aliases private
 * application data. Directory iteration uses caller-owned output storage. */
struct aspex_directory;
struct aspex_directory* aspex_opendir(const char* path);
/* One entry: 1; end: 0; error: -1 with errno. */
int aspex_readdir(struct aspex_directory*, struct ax_directory_entry*);
int aspex_closedir(struct aspex_directory*);
#ifdef __cplusplus
}
#endif
#endif
