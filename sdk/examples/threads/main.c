#include "aspex_threads.h"

struct computation {
  const struct ax_threads_api* threads;
  void* context;
  ax_i32 mutex;
  ax_u32 counter;
};
static ax_i32 compute(void* argument) {
  struct computation* work = argument;
  for (ax_u32 i = 0; i < 64; ++i) {
    ax_u32 stop = 0;
    ax_status status = work->threads->stop_requested(work->context, &stop);
    if (status || stop)
      return status ? status : AX_E_CANCELLED;
    do {
      status = work->threads->mutex_lock(work->context, work->mutex, 1);
    } while (status == AX_E_BUSY);
    if (status)
      return status;
    ++work->counter;
    status = work->threads->mutex_unlock(work->context, work->mutex);
    if (status)
      return status;
    if (!(i & 7u)) {
      status = work->threads->sleep(work->context, 1);
      if (status)
        return status;
    }
  }
  return 64;
}
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* out) {
  if (!call || !out)
    return AX_E_ARGUMENT;
  struct ax_service service;
  service.size = sizeof(service);
  ax_status status = aspex_query_service(api, AX_SERVICE_THREADS, AX_THREADS_VERSION, &service);
  if (status)
    return status;
  if (service.table_bytes < sizeof(struct ax_threads_api) || !api->mem_alloc)
    return AX_E_ABI;
  const struct ax_threads_api* threads = service.table;
  struct computation* work = api->mem_alloc(api->context, sizeof(*work));
  if (!work)
    return AX_E_RESOURCE;
  *work = (struct computation){threads, service.context, 0, 0};
  status = threads->mutex_create(service.context, &work->mutex);
  ax_i32 first = 0, second = 0;
  if (!status)
    status = threads->create(service.context, compute, work, 4096, &first);
  if (!status)
    status = threads->create(service.context, compute, work, 4096, &second);
  if (status)
    return status; /* Scope retains the argument until any created worker exits. */
  ax_i32 main_result = compute(work), first_result = 0, second_result = 0;
  if (main_result != 64)
    return main_result;
  status = threads->join(service.context, first, 1024, &first_result);
  if (!status)
    status = threads->join(service.context, second, 1024, &second_result);
  if (status)
    return status;
  if (first_result != 64 || second_result != 64 || work->counter != 192)
    return AX_E_IO;
  status = threads->mutex_destroy(service.context, work->mutex);
  if (status)
    return status;
  out->kind = AX_RESULT_U32;
  out->value.number = work->counter;
  return AX_OK;
}
