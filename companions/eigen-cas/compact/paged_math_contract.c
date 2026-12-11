/* SPDX-License-Identifier: GPL-2.0-or-later
 * Actual ARM engine/loader with synthetic API owners, not original-OS evidence. */
#include "phase_contract.c"
#include "aspex_system_information_service.h"
#include "aspex_transient_service.h"
enum {
  PG_NONE,
  PG_WRITE,
  PG_READ,
  PG_CLOSE_ONCE,
  PG_CLOSE_ALWAYS,
  PG_FREE_ALWAYS,
  PG_CANCEL,
  PG_ALLOCATE,
  PG_RAM_CANCEL
};
static unsigned pg_enabled, pg_fault, pg_owned, pg_stream, pg_position, pg_length;
static unsigned pg_matrix_bytes;
static void *pg_memory, *last_allocation;
static unsigned pg_reads, pg_writes, pg_closes, pg_frees;
static unsigned char pg_file[8192];
static struct ax_api pg_api;
struct paged_record {
  ax_i32 entry_result, status;
  ax_u32 budget, engine_peak, api_peak, reads, writes, closes, frees, retained_ram, retained_file;
};
struct paged_record paged_records[32];
char paged_answers[32][64];
ax_u32 paged_cases;
ax_u32 paged_allocation_refusals;
__attribute__((noinline)) void paged_checkpoint(void) {
  __asm__ volatile("nop");
}
static void* pg_allocate(void* context, ax_u32 bytes) {
  /* Refuse the exact numeric matrix request only. Ordinary engine/arena
   * allocations still use the real fixture allocator and loader unchanged. */
  if (bytes == pg_matrix_bytes && pg_enabled != 1)
    return NULL;
  if (pg_fault == PG_ALLOCATE &&
      (bytes == (pg_matrix_bytes == 4608 ? 1256u : 1232u) ||
       bytes == (pg_matrix_bytes == 4608 ? 1448u : 1328u))) {
    ++paged_allocation_refusals;
    return NULL;
  }
  if (pg_enabled == 3 && bytes == (pg_matrix_bytes == 4608 ? 1448u : 1328u))
    return NULL;
  last_allocation = allocate(context, bytes);
  if (bytes == pg_matrix_bytes)
    pg_memory = last_allocation;
  return last_allocation;
}
static ax_status pg_release(void* context, void* pointer) {
  if (pointer == pg_memory) {
    ++pg_frees;
    if (pg_fault == PG_FREE_ALWAYS)
      return AX_E_RESOURCE;
    ax_status status = release(context, pointer);
    if (!status)
      pg_memory = NULL;
    return status;
  }
  return release(context, pointer);
}
static ax_i32 pg_open(void* context) {
  (void)context;
  if (pg_owned || !last_allocation)
    return AX_E_RESOURCE;
  pg_memory = last_allocation;
  pg_owned = pg_stream = 1;
  pg_position = pg_length = 0;
  ++fixture_file_open;
  return 1001;
}
static ax_i32 pg_read(void* context, ax_i32 token, void* output, ax_u32 bytes) {
  if (token != 1001)
    return read_file(context, token, output, bytes);
  if (!pg_stream || !pg_owned || pg_position > pg_length)
    return AX_E_HANDLE;
  ++pg_reads;
  if (pg_fault == PG_READ)
    return AX_E_IO;
  if (bytes > 71)
    bytes = 71;
  if (bytes > pg_length - pg_position)
    bytes = pg_length - pg_position;
  memcpy(output, pg_file + pg_position, bytes);
  pg_position += bytes;
  return bytes;
}
static ax_i32 pg_write(void* context, ax_i32 token, const void* input, ax_u32 bytes) {
  (void)context;
  if (token != 1001 || !pg_stream || !pg_owned)
    return AX_E_HANDLE;
  ++pg_writes;
  if (pg_fault == PG_WRITE)
    return AX_E_IO;
  if (bytes > 71)
    bytes = 71;
  if (pg_position > sizeof(pg_file) || bytes > sizeof(pg_file) - pg_position)
    return AX_E_RANGE;
  memcpy(pg_file + pg_position, input, bytes);
  pg_position += bytes;
  if (pg_position > pg_length)
    pg_length = pg_position;
  return bytes;
}
static ax_i32 pg_seek(void* context, ax_i32 token, ax_i32 offset, ax_u32 origin) {
  if (token != 1001)
    return seek_file(context, token, offset, origin);
  if (!pg_stream || !pg_owned || origin != AX_SEEK_SET || offset < 0 ||
      (ax_u32)offset > sizeof(pg_file))
    return AX_E_RANGE;
  pg_position = offset;
  return offset;
}
static ax_status pg_close(void* context, ax_i32 token) {
  if (token != 1001)
    return close_file(context, token);
  if (!pg_owned)
    return AX_E_HANDLE;
  ++pg_closes;
  pg_stream = 0; /* Consume stream, preserve cleanup-only token on failure. */
  if (pg_fault == PG_CLOSE_ALWAYS || (pg_fault == PG_CLOSE_ONCE && pg_closes == 1))
    return AX_E_IO;
  pg_owned = 0;
  --fixture_file_open;
  return AX_OK;
}
static ax_status pg_storage(void* context, struct ax_storage_status* result) {
  (void)context;
  *result = (struct ax_storage_status){.free_sectors = 65536};
  return AX_OK;
}
static const struct ax_transient_api pg_temporary = {sizeof(pg_temporary), pg_open};
static const struct ax_system_information_api pg_information = {.size = sizeof(pg_information),
                                                                .status = pg_storage};
static ax_status pg_query(void* context, ax_u32 id, ax_u32 version, struct ax_service* result) {
  if (!pg_enabled || version != 1 ||
      (id != AX_SERVICE_TRANSIENT_FILES && id != AX_SERVICE_SYSTEM_INFORMATION))
    return query(context, id, version, result);
  *result =
      (struct ax_service){.size = sizeof(*result), .id = id, .version = 1, .context = context};
  if (id == AX_SERVICE_TRANSIENT_FILES) {
    result->table = &pg_temporary;
    result->table_bytes = sizeof(pg_temporary);
  } else {
    result->table = &pg_information;
    result->table_bytes = sizeof(pg_information);
  }
  return AX_OK;
}
static ax_u32 pg_key(ax_u32 wait) {
  if (pg_fault == PG_RAM_CANCEL && pg_memory && !pg_owned)
    return AX_KEY_ON_C;
  return pg_fault == PG_CANCEL && pg_writes ? AX_KEY_ON_C : key_wait(wait);
}
static int pg_case(const char* expression, ax_u32 budget, ax_i32 expected, const char* answer,
                   unsigned fault, unsigned enabled) {
  size_t bytes = strlen(expression);
  if (paged_cases >= 32 || bytes >= CAS_EXPRESSION_BYTES || fixture_live || fixture_file_open)
    return 1;
  memcpy(view.expression, expression, bytes + 1);
  strcpy(session, "a=7\n");
  pg_fault = fault;
  pg_enabled = enabled;
  pg_matrix_bytes = strstr(expression, "unit(24)") ? 4608 : 1152;
  pg_reads = pg_writes = pg_closes = pg_frees = 0;
  fixture_phase_peak = 0;
  struct cas_evaluation request = {CAS_PHASE_VERSION,
                                   sizeof(request),
                                   &view,
                                   session,
                                   sizeof(session),
                                   budget,
                                   1000000,
                                   0,
                                   0,
                                   0,
                                   0,
                                   0,
                                   NULL,
                                   0,
                                   NULL,
                                   0};
  ax_i32 result = cas_evaluate_phase(&pg_api, &request);
  unsigned terminal = fault == PG_CLOSE_ALWAYS || fault == PG_FREE_ALWAYS;
  paged_records[paged_cases] = (struct paged_record){
      result,    request.status, budget,   request.peak_bytes, fixture_phase_peak, pg_reads,
      pg_writes, pg_closes,      pg_frees, fixture_live,       fixture_file_open};
  if (strlen(view.answer) >= sizeof(paged_answers[0]))
    return 2;
  memcpy(paged_answers[paged_cases], view.answer, strlen(view.answer) + 1);
  if (request.status != expected || strcmp(view.answer, answer) || request.peak_bytes > budget)
    return 3;
  if (expected && strcmp(session, "a=7\n"))
    return 4;
  if (terminal) {
    if (result != AX_E_RESOURCE || !pg_memory || !request.live_bytes || !fixture_live ||
        (fault == PG_CLOSE_ALWAYS && (!pg_owned || pg_stream)))
      return 5;
    /* Simulate entire-app scope exit using its independent platform owners.
     * No unloaded engine callback is called. Actual Core's BUSY/close/delete
     * ownership has a separate SDK runtime gate; this is a synthetic provider. */
    pg_fault = PG_NONE;
    if (pg_owned && pg_close((void*)1, 1001))
      return 6;
    if (pg_release((void*)1, pg_memory))
      return 7;
  } else if (result || request.live_bytes || fixture_live || fixture_file_open || pg_memory)
    return 8;
  if (fixture_live || fixture_file_open || pg_owned || pg_memory)
    return 9;
  ++paged_cases;
  paged_checkpoint();
  return 0;
}
int cas_paged_entry(void) {
  first = (struct block*)arena.bytes;
  *first = (struct block){0, sizeof(arena.bytes) - sizeof(*first), 1, 0};
  current_key = AX_KEY_NONE;
  view.magic = CAS_PHASE_MAGIC;
  view.version = CAS_PHASE_VERSION;
  view.bytes = sizeof(view);
  pg_api = api;
  pg_api.capabilities |= AX_CAP_MEMORY | AX_CAP_FILE_SEEK;
  pg_api.mem_alloc = pg_allocate;
  pg_api.mem_free = pg_release;
  pg_api.query_service = pg_query;
  pg_api.file_read = pg_read;
  pg_api.file_write = pg_write;
  pg_api.file_seek = pg_seek;
  pg_api.file_close = pg_close;
  pg_api.key_wait = pg_key;
#define CASE(expression, budget, expected, answer, fault, enabled)                                 \
  do {                                                                                             \
    int failure = pg_case(expression, budget, expected, answer, fault, enabled);                   \
    if (failure)                                                                                   \
      return 100 + (int)paged_cases * 10 + failure;                                                \
  } while (0)
#ifdef CAS_MATRIX_COMPARISON
  CASE("det(float(2*unit(24)))", 32768, EIGEN_OK, "16777216\n", PG_NONE, 1);
  CASE("det(float(2*unit(24)))", 49152, EIGEN_OK, "16777216\n", PG_NONE, 1);
#else
  CASE("det(float(2*unit(12)))", 32768, EIGEN_OK, "4096\n", PG_NONE, 0);
  CASE("det(float(2*unit(12)))", 32768, EIGEN_OK, "4096\n", PG_NONE, 2);
  CASE("m=float(2*unit(12))\nm[1,1]=0.0\nm[1,2]=3.0\nm[2,1]=2.0\ndet(m)", 32768, EIGEN_OK,
       "-6144\n", PG_NONE, 2);
  CASE("det(2*unit(12))", 32768, EIGEN_OK, "4096\n", PG_NONE, 1);
  CASE("m=float(unit(12))\nm[1,1]=0.0\ndet(m)", 32768, EIGEN_OK, "0\n", PG_NONE, 2);
  CASE("det(float(2*unit(24)))", 32768, EIGEN_ERROR, "stack overflow", PG_NONE, 0);
  CASE("det(float(2*unit(24)))", 32768, EIGEN_OK, "16777216\n", PG_NONE, 2);
  CASE("det(float(2*unit(24)))", 49152, EIGEN_OK, "16777216\n", PG_NONE, 2);
  /* Refuse the optional row cache and mandatory store after a constructible
   * input. The real memory optimization now fits the former quota boundary. */
  CASE("a=99\ndet(float(2*unit(24)))", 21000, EIGEN_OOM, "paged matrix allocation failed",
       PG_ALLOCATE, 2);
  if (paged_allocation_refusals != 2)
    return 98;
  CASE("a+1", 32768, EIGEN_OK, "8\n", PG_NONE, 1);
  CASE("a=99\ndet(float(2*unit(12)))", 32768, EIGEN_ERROR, "paged matrix write failed", PG_WRITE,
       2);
  CASE("a+1", 32768, EIGEN_OK, "8\n", PG_NONE, 1);
  CASE("a=99\ndet(float(2*unit(12)))", 32768, EIGEN_ERROR, "paged matrix read failed", PG_READ, 2);
  CASE("a+1", 32768, EIGEN_OK, "8\n", PG_NONE, 1);
  CASE("a=99\ndet(float(2*unit(12)))", 32768, EIGEN_CANCELLED, "cancelled", PG_CANCEL, 2);
  CASE("a+1", 32768, EIGEN_OK, "8\n", PG_NONE, 1);
  CASE("det(float(2*unit(12)))", 32768, EIGEN_OK, "4096\n", PG_CLOSE_ONCE, 2);
  CASE("a=99\ndet(float(2*unit(12)))", 32768, EIGEN_ERROR, "paged matrix cleanup failed",
       PG_CLOSE_ALWAYS, 2);
  CASE("a=99\ndet(float(2*unit(12)))", 32768, EIGEN_ERROR, "paged matrix cleanup failed",
       PG_FREE_ALWAYS, 2);
  CASE("det(float(2*unit(24)))", 32768, EIGEN_OK, "16777216\n", PG_NONE, 1);
  CASE("det(float(2*unit(24)))", 49152, EIGEN_OK, "16777216\n", PG_NONE, 1);
  CASE("a=99\ndet(float(2*unit(12)))", 32768, EIGEN_CANCELLED, "cancelled", PG_RAM_CANCEL, 1);
  CASE("a+1", 32768, EIGEN_OK, "8\n", PG_NONE, 1);
  CASE("a=99\ndet(float(2*unit(12)))", 32768, EIGEN_ERROR, "paged matrix cleanup failed",
       PG_FREE_ALWAYS, 1);
  CASE("det(float(2*unit(24)))", 21500, EIGEN_OK, "16777216\n", PG_NONE, 1);
  CASE("det(float(2*unit(24)))", 32768, EIGEN_OK, "16777216\n", PG_NONE, 3);
#endif
#undef CASE
  return 0;
}
