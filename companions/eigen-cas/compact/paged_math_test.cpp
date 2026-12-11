/* SPDX-License-Identifier: GPL-2.0-or-later
 * Host sanitizer fixture for the real generated engine and SDK pager.
 * This models API ownership and file faults, not the original allocator. */
#include "phase.h"
#include "paged_math.h"
#include "eigen_cas.h"
#include "eigensym_api.h"
#include "aspex_system_information_service.h"
#include "aspex_transient_service.h"
extern "C" {
#include "runtime.h"
}
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>

extern "C" int32_t cas_engine_entry(const struct ax_api*, const struct cas_host*,
                                    struct cas_evaluation*);
static const char* fault;
static unsigned after, allocations, releases, opens, closes, seeks, reads, writes, io_calls;
static unsigned file_owned, stream_live, position, length, enabled, runtime_active;
static unsigned polls;
static bool callbacks_forbidden;
static void* memory;
static unsigned char contents[16384];
static bool failing(const char* operation, unsigned count) {
  return !strcmp(fault, operation) && count == after;
}
static void* allocate(void*, ax_u32 bytes) {
  assert(!callbacks_forbidden);
  assert(!memory);
  /* Provider mode 2 refuses only the first full-matrix request; mode 3
   * additionally refuses the row-cache request, exercising both fallbacks. */
  unsigned call = allocations++;
  if ((enabled >= 2 && call < enabled - 1) || !strcmp(fault, "allocate"))
    return NULL;
  memory = std::malloc(bytes);
  return memory;
}
static ax_status release(void*, void* pointer) {
  assert(!callbacks_forbidden);
  assert(pointer == memory && memory);
  unsigned call = releases++;
  if (failing("release", call) || !strcmp(fault, "release-always"))
    return AX_E_RESOURCE;
  std::free(memory);
  memory = NULL;
  return AX_OK;
}
static ax_i32 open_file(void*) {
  assert(!callbacks_forbidden);
  assert(!file_owned);
  if (failing("open", opens++))
    return AX_E_IO;
  file_owned = stream_live = 1;
  position = length = 0;
  memset(contents, 0xcc, sizeof(contents));
  return 17;
}
static ax_status close_file(void*, ax_i32 token) {
  assert(!callbacks_forbidden);
  assert(token == 17 && file_owned);
  stream_live = 0;
  if (failing("close", closes++) || !strcmp(fault, "close-always"))
    return AX_E_IO;
  file_owned = 0;
  return AX_OK;
}
static ax_i32 seek_file(void*, ax_i32 token, ax_i32 offset, ax_u32 origin) {
  assert(!callbacks_forbidden);
  assert(token == 17 && file_owned && stream_live && origin == AX_SEEK_SET && offset >= 0);
  if (failing("seek", seeks++))
    return AX_E_IO;
  assert(static_cast<unsigned>(offset) <= sizeof(contents));
  position = static_cast<unsigned>(offset);
  return offset;
}
static ax_i32 read_file(void*, ax_i32 token, void* output, ax_u32 bytes) {
  assert(!callbacks_forbidden);
  assert(token == 17 && file_owned && stream_live && position <= length);
  ++io_calls;
  if (failing("read", reads++))
    return AX_E_IO;
  if (bytes > 71)
    bytes = 71; /* Short reads and writes must still transfer complete pages. */
  if (bytes > length - position)
    bytes = length - position;
  memcpy(output, contents + position, bytes);
  position += bytes;
  return static_cast<ax_i32>(bytes);
}
static ax_i32 write_file(void*, ax_i32 token, const void* input, ax_u32 bytes) {
  assert(!callbacks_forbidden);
  assert(token == 17 && file_owned && stream_live);
  ++io_calls;
  if (failing("write", writes++))
    return AX_E_IO;
  if (bytes > 71)
    bytes = 71;
  assert(bytes <= sizeof(contents) - position);
  memcpy(contents + position, input, bytes);
  position += bytes;
  if (position > length)
    length = position;
  return static_cast<ax_i32>(bytes);
}
static ax_status storage_status(void*, struct ax_storage_status* output) {
  assert(!callbacks_forbidden);
  *output = {};
  output->free_sectors = !strcmp(fault, "space") ? 1 : 65536;
  if (!strcmp(fault, "unknown-space"))
    output->free_sectors = AX_STORAGE_UNKNOWN_FREE;
  output->host_owned = !strcmp(fault, "host-owned");
  output->dirty = !strcmp(fault, "dirty");
  return AX_OK;
}
static const struct ax_transient_api transient = {sizeof(transient), open_file};
static struct ax_system_information_api information;
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* result) {
  assert(!callbacks_forbidden);
  if (!enabled || !strcmp(fault, "no-service"))
    return AX_E_UNAVAILABLE;
  assert(version == 1);
  *result = {};
  result->size = sizeof(*result);
  result->id = id;
  result->version = 1;
  result->context = context;
  if (id == AX_SERVICE_TRANSIENT_FILES) {
    result->table = &transient;
    result->table_bytes = sizeof(transient);
  } else {
    assert(id == AX_SERVICE_SYSTEM_INFORMATION);
    result->table = &information;
    result->table_bytes = sizeof(information);
  }
  return AX_OK;
}
static ax_u32 key_wait(ax_u32 timeout) {
  assert(!callbacks_forbidden);
  assert(!timeout);
  ++polls;
  if (!strcmp(fault, "cancel-poll") && polls > after)
    return AX_KEY_ON_C;
  if (!strcmp(fault, "cancel-ram") && memory && !file_owned && polls > after)
    return AX_KEY_ON_C;
  return !strcmp(fault, "cancel") && io_calls > after ? AX_KEY_ON_C : AX_KEY_NONE;
}
extern "C" void cas_set_host(const struct cas_host*) {
  assert(!callbacks_forbidden);
}
extern "C" void __real_eigen_set_interrupt(eigen_interrupt, void*);
extern "C" void __wrap_eigen_set_interrupt(eigen_interrupt callback, void* context) {
  static bool injected;
  __real_eigen_set_interrupt(callback, context);
  const char* failure = std::getenv("ASPEX_TEST_FAIL_AFTER");
  if (callback && failure && !injected) {
    injected = true;
    eigen_fail_after(std::strtoul(failure, NULL, 10));
  }
}
static int terminal_cancel(void*) {
  return 1;
}
extern "C" int __real_eigen_finish_answer(int, char*, size_t);
extern "C" int __wrap_eigen_finish_answer(int approximate, char* output, size_t capacity) {
  const char* fault = std::getenv("ASPEX_TEST_TERMINAL_FAULT");
  if (fault && !strcmp(fault, "oom"))
    eigen_fail_after(0);
  if (fault && !strcmp(fault, "cancel"))
    __real_eigen_set_interrupt(terminal_cancel, NULL);
  int status = __real_eigen_finish_answer(approximate, output, capacity);
  const char* expected = std::getenv("ASPEX_TEST_TERMINAL_STATUS");
  if (expected)
    assert(status == std::atoi(expected));
  return status;
}
int eigen_read_rule(unsigned index, char* output, unsigned capacity) {
  /* Only the complete product contract opts into the exact generated rules.
   * Determinant tests still reject any unexpected integration-engine call. */
  const char* path = std::getenv("ASPEX_TEST_RULES");
  assert(path);
  if (index == ~0u) {
    assert(!output && !capacity); /* End the bounded rules capability lease. */
    return 0;
  }
  assert(output && capacity);
  FILE* file = std::fopen(path, "rb");
  assert(file);
  unsigned rule = 0, used = 0;
  int value;
  while ((value = std::fgetc(file)) != EOF) {
    if (rule == index) {
      if (used == capacity) {
        assert(!std::fclose(file));
        return -1;
      }
      output[used++] = static_cast<char>(value);
      if (!value) {
        assert(!std::fclose(file));
        return 1;
      }
    } else if (!value)
      ++rule;
  }
  assert(!std::ferror(file) && !std::fclose(file));
  return 0;
}
extern "C" int cas_runtime_begin_engine(const struct ax_api* api) {
  /* This host backend uses libc allocations for Eigen, so it has no private
   * arenas or scheduler lease. runtime_test.c covers the production arena
   * allocator and its bounded pressure retry; this fixture covers engine and
   * pager ownership with its separate injected provider. */
  assert(api && api->mem_alloc == allocate && api->mem_free == release &&
         api->query_service == query);
  assert(!runtime_active);
  runtime_active = 1;
  return AX_OK;
}
extern "C" unsigned cas_runtime_end(void) {
  assert(runtime_active);
  runtime_active = 0;
  return 0; /* Eigen uses host malloc; the pager's separate Core owner is above. */
}
static int32_t math_unused(void*, uint32_t, double, double, double*) {
  assert(0);
  return AX_E_UNAVAILABLE;
}
static int32_t rules_unused(void*, uint32_t, char*, uint32_t) {
  assert(0);
  return AX_E_UNAVAILABLE;
}
static int32_t eigensym_unused(void*, struct cas_eigensym_request*) {
  assert(0); /* Host mathematical backend is linked directly by the fixture. */
  return AX_E_UNAVAILABLE;
}
static int32_t nroots_unused(void*, struct cas_nroots_request*) {
  assert(0); /* Host numerical leaf is linked directly by the fixture. */
  return AX_E_UNAVAILABLE;
}
int main(int argc, char** argv) {
  assert(argc == 5);
  fault = argv[1];
  after = static_cast<unsigned>(std::strtoul(argv[2], NULL, 10));
  enabled = static_cast<unsigned>(std::strtoul(argv[3], NULL, 10));
  const char* expression = argv[4];
  struct ax_api api = {};
  api.magic = AX_API_MAGIC;
  api.major = 1;
  api.minor = 8;
  api.size = sizeof(api);
  api.context = &api;
  api.capabilities = AX_CAP_SYSTEM_SERVICES | AX_CAP_MEMORY | AX_CAP_FILE_SEEK;
  if (!enabled)
    api.capabilities &= ~AX_CAP_MEMORY;
  api.mem_alloc = allocate;
  api.mem_free = release;
  api.file_read = read_file;
  api.file_write = write_file;
  api.file_seek = seek_file;
  api.file_close = close_file;
  api.query_service = query;
  api.key_wait = key_wait;
  information.size = sizeof(information);
  information.status = storage_status;
  struct cas_host host = {CAS_PHASE_VERSION, sizeof(host),    NULL,         math_unused,
                          rules_unused,      eigensym_unused, nroots_unused};
  char expression_buffer[CAS_EXPRESSION_BYTES] = {};
  struct cas_view view = {};
  view.expression = expression_buffer;
  view.expression_capacity = CAS_EXPRESSION_BYTES;
  view.magic = CAS_PHASE_MAGIC;
  view.version = CAS_PHASE_VERSION;
  view.bytes = sizeof(view);
  assert(strlen(expression) < CAS_EXPRESSION_BYTES);
  memcpy(view.expression, expression, strlen(expression) + 1);
  char session[CAS_SESSION_BYTES] = "a=7\n";
  const char* supplied_session = std::getenv("ASPEX_TEST_SESSION");
  if (supplied_session) {
    assert(strlen(supplied_session) < sizeof(session));
    strcpy(session, supplied_session);
  }
  const char* supplied_mode = std::getenv("ASPEX_TEST_MODE");
  view.evaluation_mode = supplied_mode ? std::strtoul(supplied_mode, NULL, 10) : CAS_EVAL_EXACT;
  const char* supplied_answer = std::getenv("ASPEX_TEST_ANSWER");
  if (supplied_answer) {
    assert(strlen(supplied_answer) < sizeof(view.answer));
    strcpy(view.answer, supplied_answer);
  }
  view.answer_is_ans = view.result_valid = 1;
  char previous_session[CAS_SESSION_BYTES];
  strcpy(previous_session, session);
  const char* supplied_heap = std::getenv("ASPEX_TEST_HEAP");
  size_t heap_budget = supplied_heap ? std::strtoul(supplied_heap, NULL, 10) : 512u * 1024u;
  const char* supplied_work = std::getenv("ASPEX_TEST_WORK");
  uint32_t work_budget =
      supplied_work ? static_cast<uint32_t>(std::strtoul(supplied_work, NULL, 10)) : 1000000u;
  struct cas_evaluation evaluation = {CAS_PHASE_VERSION,
                                      sizeof(evaluation),
                                      &view,
                                      session,
                                      sizeof(session),
                                      heap_budget,
                                      work_budget,
                                      0,
                                      0,
                                      0,
                                      0,
                                      0,
                                      NULL,
                                      0,
                                      NULL,
                                      0};
  const bool compact_session = std::getenv("ASPEX_TEST_COMPACT_SESSION") != NULL;
  if (compact_session) {
    view.expression_capacity = static_cast<uint32_t>(strlen(view.expression) + 1u);
    evaluation.session_capacity = static_cast<uint32_t>(strlen(session) + 1u);
  }
  int result = cas_engine_entry(&api, &host, &evaluation);
  if (evaluation.session_replacement) {
    assert(compact_session && evaluation.status == EIGEN_OK && !strcmp(session, previous_session) &&
           evaluation.session_replacement == memory &&
           evaluation.session_replacement_bytes == strlen(evaluation.session_replacement) + 1u &&
           evaluation.session_replacement_bytes <= sizeof(session));
    memcpy(session, evaluation.session_replacement, evaluation.session_replacement_bytes);
    assert(release(NULL, evaluation.session_replacement) == AX_OK);
    evaluation.session_replacement = NULL;
    evaluation.session_replacement_bytes = 0;
    evaluation.session_capacity = sizeof(session);
  } else if (compact_session && evaluation.status != EIGEN_OK) {
    assert(!strcmp(session, previous_session));
  }
  struct cas_paged_report stats = *cas_paged_statistics();
  assert(!runtime_active);
  if (evaluation.status == EIGEN_OK)
    assert(!strcmp(view.message, "OK") ||
           (view.evaluation_mode == CAS_EVAL_APPROXIMATE && !view.answer_approximate &&
            !strcmp(view.message, "Decimal unavailable; exact shown")));
  const char* expected_offset = std::getenv("ASPEX_TEST_ERROR_OFFSET");
  if (expected_offset)
    assert(view.error_offset == std::strtoul(expected_offset, NULL, 10));
  if (view.evaluation_mode >= CAS_DISPLAY_EXACT) {
    assert(!strcmp(session, previous_session));
    if (evaluation.status == EIGEN_OK)
      assert(view.answer_approximate == (view.evaluation_mode & 1u));
    else if (supplied_answer)
      assert(!strcmp(view.answer, supplied_answer));
  }
  if (stats.retained) {
    assert(result == AX_E_RESOURCE && memory && evaluation.live_bytes == stats.ram_bytes);
    /* Deliberately violate the supervisor's terminal policy while the old
     * image is still present. Neither the old nor a different API may be used,
     * and the existing view, session, quota and cleanup owner must survive. */
    struct ax_api other_api = api;
    other_api.context = &other_api;
    unsigned char view_before[sizeof(view)], request_before[sizeof(evaluation)];
    char session_before[sizeof(session)];
    memcpy(view_before, &view, sizeof(view));
    memcpy(request_before, &evaluation, sizeof(evaluation));
    memcpy(session_before, session, sizeof(session));
    struct eigen_stats eigen_before = eigen_statistics();
    callbacks_forbidden = true;
    assert(cas_paged_begin(&other_api) == AX_E_RESOURCE);
    assert(cas_engine_entry(&other_api, &host, &evaluation) == AX_E_RESOURCE);
    callbacks_forbidden = false;
    struct eigen_stats eigen_after = eigen_statistics();
    assert(!runtime_active && !memcmp(view_before, &view, sizeof(view)) &&
           !memcmp(request_before, &evaluation, sizeof(evaluation)) &&
           !memcmp(session_before, session, sizeof(session)) &&
           !memcmp(&eigen_before, &eigen_after, sizeof(eigen_before)) &&
           !memcmp(&stats, cas_paged_statistics(), sizeof(stats)));
    /* Only the independent scope owner may now retire this file/allocation.
     * The supervisor contract separately proves no UI reentry or second
     * engine invocation follows AX_E_RESOURCE in the actual application. */
    stream_live = file_owned = 0;
    std::free(memory);
    memory = NULL;
  } else {
    assert(result == AX_OK && !memory && !file_owned && !stream_live && !evaluation.live_bytes);
  }
  if (evaluation.status != EIGEN_OK)
    assert(!strcmp(session, previous_session));
  char committed_session[CAS_SESSION_BYTES];
  strcpy(committed_session, session);
  char answer[CAS_ANSWER_BYTES];
  memcpy(answer, view.answer, strlen(view.answer) + 1);
  int saved_status = evaluation.status;
  unsigned saved_peak = evaluation.peak_bytes;
  unsigned saved_reads = reads, saved_writes = writes, saved_seeks = seeks, saved_io = io_calls;
  if (evaluation.status != EIGEN_OK && !stats.retained) {
    fault = "none";
    view.evaluation_mode = CAS_EVAL_EXACT;
    strcpy(view.expression, "2+2");
    view.expression_capacity = CAS_EXPRESSION_BYTES;
    evaluation.session_capacity = sizeof(session);
    assert(cas_engine_entry(&api, &host, &evaluation) == AX_OK && evaluation.status == EIGEN_OK &&
           !strcmp(view.answer, "4\n") && !memory && !file_owned && !evaluation.live_bytes);
  }
  /* The runner receives JSON via independently escaped strings, not printf
   * interpolation of an expression or error message. */
  std::printf("%d %d %u %u %u %u %u %u %u %u %u %u %u %u %u %u\n", result, saved_status, saved_peak,
              stats.matrices, stats.logical_bytes, stats.ram_bytes, stats.page_reads,
              stats.page_writes, stats.cleanup_failures, stats.retained, saved_reads, saved_writes,
              saved_seeks, saved_io, stats.ram_matrices, stats.row_cached_matrices);
  std::fputs(answer, stdout);
  std::putchar('\036');
  std::fputs(committed_session, stdout);
  return 0;
}
