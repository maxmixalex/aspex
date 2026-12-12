/* SPDX-License-Identifier: GPL-2.0-or-later
 * Real matched ARM engine/loader; the allocator and files are synthetic OS
 * providers. No claim about original-OS execution is made by this fixture. */
#include "phase_contract.c"

struct binding_record {
  ax_u32 budget, mode, fault, status, peak, api_peak, polls, live, files;
  ax_i32 returned;
};
struct binding_record binding_records[64];
char binding_outputs[64][160];
ax_u32 binding_cases, binding_failure;
static struct cas_view previous_view;
static char previous_session[CAS_SESSION_BYTES];
static int copy_text(char* output, size_t capacity, const char* input) {
  size_t bytes = strlen(input) + 1u;
  if (bytes > capacity)
    return 0;
  /* The destination extent is explicit and includes the checked terminator. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, input, bytes);
  return 1;
}
__attribute__((noinline)) void binding_checkpoint(void) {
  __asm__ volatile("nop");
}
enum binding_fault {
  BIND_NORMAL,
  BIND_VIEW_ALIAS,
  BIND_SESSION_ALIAS,
  BIND_REQUEST_ALIAS,
  BIND_CAPACITY,
  BIND_NAME_RANGE,
  BIND_ACTION,
  BIND_CANCEL,
  BIND_EXIT,
  BIND_LIMIT,
  BIND_QUOTA,
  BIND_UNKNOWN
};
static int check_binding(const char* text, ax_u32 budget, unsigned mode, unsigned fault,
                         int expected_return, int expected_status, const char* expected) {
  if (binding_cases >= 64)
    return 1;
  view.evaluation_mode = mode;
  if (mode == CAS_BINDING_SOURCE) {
    size_t length = strlen(text);
    const char* name = session;
    while (*name && (strncmp(name, text, length) || (name[length] != '=' && name[length] != '('))) {
      name = strchr(name, '\n');
      if (!name)
        return 2;
      ++name;
    }
    if (!*name)
      return 2;
    view.binding_begin = (uint32_t)(name - session);
    view.binding_length = (uint32_t)length + (fault == BIND_UNKNOWN);
    view.binding_action = CAS_BINDING_PREVIEW;
    if (fault == BIND_NAME_RANGE)
      view.binding_begin = (uint32_t)strlen(session) + 1u;
    if (fault == BIND_ACTION)
      view.binding_action = CAS_BINDING_NONE;
  } else {
    if (!copy_text(view.expression, CAS_EXPRESSION_BYTES, text))
      return 3;
  }
  previous_view = view;
  if (!copy_text(previous_session, sizeof(previous_session), session))
    return 3;
  char* output = mode == CAS_BINDING_SOURCE ? allocate(NULL, CAS_ANSWER_BYTES) : NULL;
  if (mode == CAS_BINDING_SOURCE && !output)
    return 4;
  if (output && !copy_text(output, CAS_ANSWER_BYTES, "untouched"))
    return 3;
  struct cas_evaluation request = {.version = CAS_PHASE_VERSION,
                                   .bytes = sizeof(request),
                                   .view = &view,
                                   .session = session,
                                   .session_capacity = sizeof(session),
                                   .heap_budget = fault == BIND_QUOTA ? 1024u : budget,
                                   .work_limit = fault == BIND_LIMIT ? 1u : 1000000u,
                                   .binding_output = output,
                                   .binding_capacity = output ? CAS_ANSWER_BYTES : 0};
  if (fault == BIND_VIEW_ALIAS)
    request.binding_output = view.answer;
  if (fault == BIND_SESSION_ALIAS)
    request.binding_output = session;
  if (fault == BIND_REQUEST_ALIAS)
    request.binding_output = (char*)&request;
  if (fault == BIND_CAPACITY)
    --request.binding_capacity;
  current_key = fault == BIND_CANCEL ? AX_KEY_ON_C : fault == BIND_EXIT ? AX_KEY_F6 : AX_KEY_NONE;
  fixture_phase_peak = fixture_live;
  int returned = cas_evaluate_phase(&api, &request);
  current_key = AX_KEY_NONE;
  struct binding_record* row = &binding_records[binding_cases];
  *row = (struct binding_record){budget,
                                 mode,
                                 fault,
                                 request.status,
                                 request.peak_bytes,
                                 fixture_phase_peak,
                                 request.polls,
                                 fixture_live,
                                 fixture_file_open,
                                 returned};
  const char* answer = output ? output : view.answer;
  size_t bytes = strlen(answer);
  if (bytes >= sizeof(binding_outputs[0]))
    bytes = sizeof(binding_outputs[0]) - 1u;
  /* Case index is checked above; bytes is clamped to this row's payload. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(binding_outputs[binding_cases], answer, bytes);
  binding_outputs[binding_cases][bytes] = 0;
  ++binding_cases;
  binding_checkpoint();
  int result = 0;
  if (returned != expected_return || (returned == AX_OK && request.status != expected_status))
    result = 5;
  else if (request.live_bytes || fixture_file_open ||
           fixture_live != (output ? CAS_ANSWER_BYTES : 0) ||
           request.peak_bytes > request.heap_budget)
    result = 6;
  else if (expected && strcmp(answer, expected))
    result = 7;
  else if (fault == BIND_EXIT && !request.exit_requested)
    result = 8;
  if (output) {
    /* Only the status/message response may change; every input, result, caret,
     * history field, saved value, and source checkpoint stays byte-identical. */
    if (returned == AX_OK) {
      previous_view.binding_status = view.binding_status;
      /* Both fields are the same fixed 64-byte member of cas_view. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(previous_view.message, view.message, sizeof(view.message));
      if (view.binding_status != request.status)
        result = 9;
    }
    if (memcmp(&view, &previous_view, sizeof(view)) || strcmp(session, previous_session))
      result = 10;
    if (release(NULL, output) || fixture_live)
      result = 11;
  }
  return result;
}
#define BIND(text, mode, fault, returned, status, answer)                                          \
  do {                                                                                             \
    int failed = check_binding(text, budget, mode, fault, returned, status, answer);               \
    if (failed) {                                                                                  \
      binding_failure = failed;                                                                    \
      return (int)binding_cases;                                                                   \
    }                                                                                              \
  } while (0)

int cas_binding_phase_entry(void) {
  for (unsigned large = 0; large < 2; ++large) {
    ax_u32 budget = large ? 49152 : 32768;
    first = (struct block*)arena.bytes;
    *first = (struct block){0, sizeof(arena.bytes) - sizeof(*first), 1, 0};
    /* Reset exactly the synthetic provider's fixed file-owner array. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memset(files, 0, sizeof(files));
    fixture_live = fixture_peak = fixture_calls = fixture_file_open = 0;
    view = (struct cas_view){.magic = CAS_PHASE_MAGIC,
                             .version = CAS_PHASE_VERSION,
                             .bytes = sizeof(view),
                             .expression = expression,
                             .expression_capacity = CAS_EXPRESSION_BYTES};
    session[0] = 0;
    BIND("a=list(x,1/3,vector(7),matrix(vector(2,3)),\"label\")\nx=9\n"
         "d=0.70710678118654746\nz=-0.0\nlarge=1.0e+20\n7/3",
         CAS_EVAL_EXACT, BIND_NORMAL, AX_OK, EIGEN_OK, "7/3\n");
    BIND("a", CAS_BINDING_SOURCE, BIND_NORMAL, AX_OK, EIGEN_OK,
         "list(x,1/3,vector(7),matrix(vector(2,3)),\"label\")\n");
    BIND("d", CAS_BINDING_SOURCE, BIND_NORMAL, AX_OK, EIGEN_OK, "0.70710678118654746\n");
    BIND("z", CAS_BINDING_SOURCE, BIND_NORMAL, AX_OK, EIGEN_OK, "-0.0\n");
    BIND("large", CAS_BINDING_SOURCE, BIND_NORMAL, AX_OK, EIGEN_OK, "1.0e+20\n");
    BIND("x", CAS_BINDING_SOURCE, BIND_NORMAL, AX_OK, EIGEN_OK, "9\n");
    BIND("a", CAS_BINDING_SOURCE, BIND_UNKNOWN, AX_OK, EIGEN_ERROR, "");
    for (unsigned fault = BIND_VIEW_ALIAS; fault <= BIND_ACTION; ++fault)
      BIND("a", CAS_BINDING_SOURCE, fault, AX_E_ABI, EIGEN_OK, "untouched");
    BIND("a", CAS_BINDING_SOURCE, BIND_CANCEL, AX_OK, EIGEN_CANCELLED, "");
    BIND("a", CAS_BINDING_SOURCE, BIND_EXIT, AX_OK, EIGEN_CANCELLED, "");
    BIND("a", CAS_BINDING_SOURCE, BIND_LIMIT, AX_OK, EIGEN_LIMIT, "");
    BIND("a", CAS_BINDING_SOURCE, BIND_QUOTA, AX_OK, EIGEN_OOM, "");
    BIND("a", CAS_BINDING_SOURCE, BIND_NORMAL, AX_OK, EIGEN_OK,
         "list(x,1/3,vector(7),matrix(vector(2,3)),\"label\")\n");
    BIND("last", CAS_EVAL_EXACT, BIND_NORMAL, AX_OK, EIGEN_OK, "7/3\n");
  }
  return 0;
}
