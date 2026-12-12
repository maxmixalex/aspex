#ifndef ASPEX_THREADS_SERVICE_H
#define ASPEX_THREADS_SERVICE_H
#include "aspex_services.h"

#define AX_THREADS_VERSION 1u
#define AX_THREADS_CONTEXT_VERSION 2u
#define AX_THREAD_MIN_STACK 4096u
/* Experimental original-OS tasks for computation on caller-owned buffers.
 * Obtain the service on the foreground invocation. Create/join and mutex
 * create/destroy are foreground operations. Workers may use this table's
 * sleep, stop_requested and mutex lock/unlock only. No worker malloc/new,
 * stdio, files, UI, legacy context-free services or newlib global state:
 * this version does not provide a thread-local C library _reent.
 *
 * Create inherits foreground priority and uses the requested independent
 * stack. A returned handle remains live until join succeeds. join(wait_ticks=0)
 * polls; a finite wait returns BUSY without consuming the handle. No force
 * termination is offered. Application return requests cooperative stop and
 * retains the whole AXF until every original task has left its return wrapper.
 *
 * Create all mutexes before creating workers; destroy them after joining all
 * workers. Locks are recursive original mutexes with priority inheritance.
 * A worker's remaining recursion levels are released when its callback returns.
 * wait_ticks=0 is nonblocking; all waits are finite original OS ticks.
 * No handle, callback, argument or table survives this invocation. */
typedef ax_i32 (*ax_thread_entry)(void* argument);
struct ax_threads_api {
  ax_u32 size;
  ax_status (*create)(void*, ax_thread_entry, void*, ax_u32 stack_bytes, ax_i32* handle);
  ax_status (*join)(void*, ax_i32 handle, ax_u32 wait_ticks, ax_i32* result);
  ax_status (*sleep)(void*, ax_u32 ticks);
  ax_status (*stop_requested)(void*, ax_u32* requested);
  ax_status (*mutex_create)(void*, ax_i32* handle);
  ax_status (*mutex_destroy)(void*, ax_i32 handle);
  ax_status (*mutex_lock)(void*, ax_i32 handle, ax_u32 wait_ticks);
  ax_status (*mutex_unlock)(void*, ax_i32 handle);
};
/* Version 2 is a separately queried table. Version 1 and its size stay fixed.
 * current_argument returns NULL for the foreground; a worker receives its
 * borrowed create argument only if its entry equals expected_entry. Failure
 * leaves the output untouched. This is explicit task context, not C/C++ TLS.
 *
 * retire_workers is foreground-only. It permanently closes task creation,
 * requests cooperative stop, releases foreground-owned mutex recursion and
 * waits for actual original-task retirement. The finite tick budget is shared
 * across all workers. BUSY retains unfinished task owners; application code,
 * callback arguments and library contexts must remain alive. Success retains
 * mutexes so a C library can finish cleanup before destroying them. */
struct ax_threads_context_api {
  struct ax_threads_api tasks;
  ax_status (*current_argument)(void*, ax_thread_entry expected_entry, void** argument);
  ax_status (*retire_workers)(void*, ax_u32 wait_ticks);
};
#ifdef __arm__
#if defined(__cplusplus)
static_assert(sizeof(struct ax_threads_api) == 36, "threads service v1");
static_assert(sizeof(struct ax_threads_context_api) == 44, "threads service v2");
#else
_Static_assert(sizeof(struct ax_threads_api) == 36, "threads service v1");
_Static_assert(sizeof(struct ax_threads_context_api) == 44, "threads service v2");
#endif
#endif
#endif
