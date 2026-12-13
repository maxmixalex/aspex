#ifndef ASPEX_INTERNAL_THREADS_H
#define ASPEX_INTERNAL_THREADS_H
#include "stock_services.h"
#include "aspex_threads.h"

/* All native object bytes belong to the scope allocation. The constructor
 * starts suspended, and delete consumes only a retired original task. */
struct ax_thread_backend {
  ax_u32 control_bytes, mutex_bytes;
  void* (*current)(void);
  ax_status (*priority)(void*, ax_u32*);
  ax_status (*create)(void*, void (*)(void*), void*, void*, ax_u32, ax_u32);
  ax_status (*resume)(void*);
  ax_status (*abort_unstarted)(void*);
  int (*retired)(void*);
  ax_status (*destroy)(void*);
  ax_status (*sleep)(ax_u32);
  ax_u32 (*enter)(void);
  void (*leave)(ax_u32);
  ax_status (*mutex_create)(void*);
  ax_status (*mutex_destroy)(void*);
  ax_status (*mutex_lock)(void*, ax_u32);
  ax_status (*mutex_unlock)(void*);
  void* (*mutex_owner)(void*);
  int (*mutex_idle)(void*);
};
ax_status ax_threads_enable(struct ax_service_scope*, const struct ax_thread_backend*);
ax_status ax_threads_end(struct ax_service_scope*);
ax_status ax_threads_query(void*, struct ax_service*);
ax_status ax_threads_context_query(void*, struct ax_service*);
extern const struct ax_threads_api ax_thread_services;
extern const struct ax_threads_context_api ax_thread_context_services;
extern const struct ax_thread_backend ax_stock_threads;
#endif
