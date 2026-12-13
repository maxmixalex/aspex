#ifndef AX_NEWLIB_THREADS_INTERNAL_H
#define AX_NEWLIB_THREADS_INTERNAL_H
#include "aspex.h"
#include <stddef.h>
ax_status ax_c_profile_begin(const struct ax_api*);
int ax_c_profile_foreground(void);
void* ax_c_profile_allocate(int*, ax_u32);
void* ax_c_profile_resize(int*, void*, ax_u32);
void ax_c_profile_release(void*);
/* Returns BUSY/error without releasing any remaining arena/context owner. */
ax_status ax_c_profile_retire(void);
ax_status ax_c_profile_end(void);
int ax_c_profile_job_exit(int);
void ax_c_profile_assert(const char*) __attribute__((noreturn));
#endif
