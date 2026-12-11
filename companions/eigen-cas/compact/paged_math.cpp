/* SPDX-License-Identifier: GPL-2.0-or-later
 * Only a numeric working matrix is paged. Atom pointers, bindings and GC
 * roots retain the upstream representation and never point into a cache. */
#include "defs.h"
#include "paged_math.h"
#include "aspex_paged.h"
#include "aspex_services.h"
#include "aspex_system_information_service.h"
#include "aspex_transient_service.h"

/* Explicit comparison builds use the same source and math order. A policy is
 * frozen into build.json and compiler arguments, never selected by user data.
 * 0: adaptive production; 1: optimized pager; 2: original scalar I/O sequence. */
#ifndef CAS_MATRIX_POLICY
#define CAS_MATRIX_POLICY 0
#endif
#if CAS_MATRIX_POLICY < 0 || CAS_MATRIX_POLICY > 2
#error Invalid matrix policy
#endif

#if defined(__clang__)
/* The pinned port-generated stop() always longjmps to the evaluator boundary. */
__attribute__((analyzer_noreturn)) void stop(char*);
#endif

static const struct ax_api* current;
static const struct ax_transient_api* temporary;
static struct axp_store* store;
static double* ram;
static double* pivot_row;
static ax_u32 row_bytes;
static ax_u32 allocation_bytes;
static struct cas_paged_report report;

ax_status cas_paged_begin(const struct ax_api* api) {
  /* Reentry after failed destruction is forbidden, including host fixtures. */
  if (store || ram)
    return AX_E_RESOURCE;
  current = api;
  temporary = NULL;
  allocation_bytes = 0;
  pivot_row = NULL;
  row_bytes = 0;
  report = {};
  return AX_OK;
}
const struct cas_paged_report* cas_paged_statistics(void) {
  return &report;
}
static void* try_allocate(const struct ax_api* api, ax_u32 bytes) {
  if (!eigen_external_try_acquire(bytes))
    return NULL;
  void* memory = api->mem_alloc(api->context, bytes);
  if (!memory) {
    eigen_external_release(bytes);
    return NULL;
  }
  allocation_bytes = bytes;
  if (bytes > report.ram_bytes)
    report.ram_bytes = bytes;
  return memory;
}
static void* allocate(void* context, ax_u32 bytes) {
  const struct ax_api* api = static_cast<const struct ax_api*>(context);
  /* The pivot row shares the pager's single independently owned block.
   * Refusing this optional cache still permits the original two-frame route. */
  void* memory = row_bytes ? try_allocate(api, bytes + row_bytes) : NULL;
  if (memory) {
    pivot_row = reinterpret_cast<double*>(static_cast<ax_u8*>(memory) + bytes);
    return memory;
  }
  if (!eigen_external_acquire(bytes))
    return NULL;
  memory = api->mem_alloc(api->context, bytes);
  if (!memory) {
    eigen_external_release(bytes);
    eigen_external_oom();
  } else {
    allocation_bytes = bytes;
    if (bytes > report.ram_bytes)
      report.ram_bytes = bytes;
  }
  return memory;
}
static ax_status release(void* context, void* memory) {
  const struct ax_api* api = static_cast<const struct ax_api*>(context);
  ax_u32 bytes = allocation_bytes;
  ax_status status = api->mem_free(api->context, memory);
  if (!status) {
    eigen_external_release(bytes);
    allocation_bytes = 0;
    pivot_row = NULL;
  }
  return status;
}
static ax_i32 open_file(void* context) {
  const struct ax_api* api = static_cast<const struct ax_api*>(context);
  return temporary->open(api->context);
}
static ax_status close_file(void* context, ax_i32 token) {
  const struct ax_api* api = static_cast<const struct ax_api*>(context);
  return api->file_close(api->context, token);
}
static ax_i32 read_at(void* context, ax_i32 token, ax_u32 offset, void* data, ax_u32 bytes) {
  const struct ax_api* api = static_cast<const struct ax_api*>(context);
  ax_i32 at = api->file_seek(api->context, token, static_cast<ax_i32>(offset), AX_SEEK_SET);
  if (at < 0)
    return at;
  return static_cast<ax_u32>(at) == offset ? api->file_read(api->context, token, data, bytes)
                                           : AX_E_IO;
}
static ax_i32 write_at(void* context, ax_i32 token, ax_u32 offset, const void* data, ax_u32 bytes) {
  const struct ax_api* api = static_cast<const struct ax_api*>(context);
  ax_i32 at = api->file_seek(api->context, token, static_cast<ax_i32>(offset), AX_SEEK_SET);
  if (at < 0)
    return at;
  return static_cast<ax_u32>(at) == offset ? api->file_write(api->context, token, data, bytes)
                                           : AX_E_IO;
}
ax_status cas_paged_cleanup(void) {
  if (!store && !ram)
    return AX_OK;
  if (report.retained)
    return AX_E_RESOURCE;
  struct axp_stats statistics = {};
  statistics.size = sizeof(statistics);
  if (store && axp_get_stats(store, &statistics) == AX_OK) {
    report.page_reads += statistics.page_reads;
    report.page_writes += statistics.page_writes;
    report.io_errors += statistics.io_errors;
  }
  /* No pin or I/O frame survives a math operation. A transient close may
   * consume the stream but keep a cleanup-only token; retry it once. */
  for (unsigned attempt = 0; attempt != 2; ++attempt) {
    ax_status status =
        store ? axp_destroy(&store) : release(const_cast<struct ax_api*>(current), ram);
    if (!status) {
      ram = NULL;
      return AX_OK;
    }
    ++report.cleanup_failures;
  }
  /* Do not erase this owner or free its cache through the Eigen allocator.
   * The API allocation and transient token belong independently to Core.
   * The engine now returns AX_E_RESOURCE and supervisor exits the whole app.
   * Core's finish_scope closes files and then releases its blocks without
   * calling any engine callback, even after this module has been unloaded. */
  report.retained = 1;
  return AX_E_RESOURCE;
}
static int available(ax_u32 bytes) {
  if (!current || !current->mem_alloc || !current->mem_free || !current->file_read ||
      !current->file_write || !current->file_seek || !current->file_close ||
      !(current->capabilities & AX_CAP_MEMORY) || !(current->capabilities & AX_CAP_FILE_SEEK))
    return 0;
  struct ax_service service = {};
  service.size = sizeof(service);
  ax_status status = aspex_query_service(current, AX_SERVICE_TRANSIENT_FILES, 1, &service);
  if (status == AX_E_UNAVAILABLE)
    return 0;
  if (status || service.id != AX_SERVICE_TRANSIENT_FILES || service.version != 1 ||
      service.table_bytes < sizeof(struct ax_transient_api) || !service.table ||
      service.context != current->context)
    stop((char*)"paged matrix service unavailable");
  temporary = static_cast<const struct ax_transient_api*>(service.table);
  if (temporary->size < sizeof(*temporary) || !temporary->open)
    stop((char*)"paged matrix service invalid");
  service = {};
  service.size = sizeof(service);
  status = aspex_query_service(current, AX_SERVICE_SYSTEM_INFORMATION, 1, &service);
  if (status == AX_E_UNAVAILABLE)
    return 0;
  if (status || service.id != AX_SERVICE_SYSTEM_INFORMATION || service.version != 1 ||
      service.table_bytes < AX_SYSTEM_INFORMATION_STORAGE_BYTES || !service.table ||
      service.context != current->context)
    stop((char*)"paged matrix storage unavailable");
  const struct ax_system_information_api* information =
      static_cast<const struct ax_system_information_api*>(service.table);
  if (information->size < AX_SYSTEM_INFORMATION_STORAGE_BYTES || !information->status)
    stop((char*)"paged matrix storage invalid");
  struct ax_storage_status space = {};
  status = information->status(service.context, &space);
  if (status || space.host_owned || space.dirty || space.free_sectors == AX_STORAGE_UNKNOWN_FREE ||
      space.free_sectors < (bytes + 511u) / 512u + 16u)
    stop((char*)"paged matrix storage not ready");
  return 1;
}
static double read_cell(ax_u32 index) {
  if (ram) {
    eigen_poll();
    return ram[index];
  }
  double value;
  ax_u32 completed = 0;
  ax_status status = axp_read(store, index * 8u, &value, sizeof(value), &completed);
  if (status || completed != sizeof(value))
    stop((char*)"paged matrix read failed");
  /* transfer() unpins before returning, including completed-prefix errors. */
  eigen_poll();
  return value;
}
static void write_cell(ax_u32 index, double value) {
  if (ram) {
    ram[index] = value;
    eigen_poll();
    return;
  }
  ax_u32 completed = 0;
  ax_status status = axp_write(store, index * 8u, &value, sizeof(value), &completed);
  if (status || completed != sizeof(value))
    stop((char*)"paged matrix write failed");
  eigen_poll();
}
static void read_pivot(ax_u32 index, ax_u32 count) {
  ax_u32 completed = 0;
  ax_status status = axp_read(store, index * 8u, pivot_row, count * 8u, &completed);
  if (status || completed != count * 8u)
    stop((char*)"paged matrix read failed");
  /* A whole row transfer has released all its page views before polling. */
  eigen_poll();
}
static bool different(double a, double b) {
  /* Equality would hide a change between positive and negative zero. */
  return memcmp(&a, &b, sizeof(a)) != 0;
}
int cas_paged_determinant(void) {
  ax_u32 n = static_cast<ax_u32>(p1->u.tensor->dim[0]);
  /* Small matrices keep the upstream path. All optional allocations are
   * charged while the ordinary input tensor is still a collector root. */
  if (n < 12 || n > 16383u)
    return 0;
  ax_u32 count = n * n;
  for (ax_u32 i = 0; i != count; ++i)
    if (!isdouble(p1->u.tensor->elem[i]) || !isfinite(p1->u.tensor->elem[i]->u.d))
      return 0;
  ax_u32 bytes = count * 8u;
  if (!current || !current->mem_alloc || !current->mem_free ||
      !(current->capabilities & AX_CAP_MEMORY))
    return 0;
  if (store || ram || report.retained)
    stop((char*)"paged matrix owner still active");
  /* p1 remains the input root, and n/count/bytes are scalars. Retire completed
   * expression temporaries before asking for the optional numeric workspace. */
  gc();
  if (CAS_MATRIX_POLICY == 0)
    ram = static_cast<double*>(try_allocate(current, bytes));
  if (ram) {
    ++report.ram_matrices;
  } else {
    if (!available(bytes))
      return 0;
    row_bytes = CAS_MATRIX_POLICY == 2 ? 0 : n * 8u;
    const struct axp_config config = {sizeof(config), bytes, 512, 2, 32768};
    const struct axp_backend backend = {const_cast<struct ax_api*>(current),
                                        allocate,
                                        release,
                                        open_file,
                                        close_file,
                                        read_at,
                                        write_at};
    ax_status status = axp_create_with_backend(&config, &backend, &store);
    if (status)
      stop((char*)"paged matrix allocation failed");
    if (pivot_row)
      ++report.row_cached_matrices;
  }
  ++report.matrices;
  if (bytes > report.logical_bytes)
    report.logical_bytes = bytes;
  for (ax_u32 i = 0; i != count; ++i)
    write_cell(i, p1->u.tensor->elem[i]->u.d);
  /* All values have been copied. Only ordinary bindings/saved evaluator
   * frames can still require the input tensor; collect unbound temporaries. */
  p1 = one;
  gc();
  double determinant = 1.0;
  for (ax_u32 d = 0; d + 1u < n; ++d) {
    double pivot = read_cell(d * n + d);
    if (pivot == 0.0) {
      ax_u32 row = d + 1u;
      for (; row != n; ++row)
        if (read_cell(row * n + d) != 0.0)
          break;
      if (row == n) {
        determinant = 0.0;
        break;
      }
      for (ax_u32 j = d; j != n; ++j) {
        double first = read_cell(d * n + j), second = read_cell(row * n + j);
        write_cell(d * n + j, second);
        write_cell(row * n + j, first);
      }
      determinant = -determinant;
      pivot = read_cell(d * n + d);
    }
    determinant *= pivot;
    if (pivot_row)
      read_pivot(d * n + d, n - d);
    for (ax_u32 row = d + 1u; row != n; ++row) {
      double leading = read_cell(row * n + d);
      double multiplier = -(leading / pivot);
      if (CAS_MATRIX_POLICY == 2 || ram || different(leading, 0.0))
        write_cell(row * n + d, 0.0);
      for (ax_u32 j = d + 1u; j != n; ++j) {
        /* Keep multiply then add separately rounded, as in lu_decomp(). */
        double factor = pivot_row ? pivot_row[j - d] : read_cell(d * n + j);
        volatile double product = factor * multiplier;
        double old = read_cell(row * n + j);
        double value = product + old;
        if (!isfinite(value))
          stop((char*)"numeric determinant overflow");
        /* Still evaluate every multiply/add. Identical binary64 output needs
         * no store and must not turn an unchanged backing page dirty. */
        if (CAS_MATRIX_POLICY == 2 || ram || different(old, value))
          write_cell(row * n + j, value);
      }
    }
  }
  determinant *= read_cell(count - 1u);
  if (!isfinite(determinant))
    stop((char*)"numeric determinant overflow");
  if (cas_paged_cleanup() != AX_OK)
    stop((char*)"paged matrix cleanup failed");
  push_double(determinant);
  return 1;
}
