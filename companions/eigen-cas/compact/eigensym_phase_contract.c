/* SPDX-License-Identifier: GPL-2.0-or-later
 * Real production ARM engine, supervisor, loader and optional leaves. Only the
 * OS allocator/files/key service are the maintained synthetic provider. */
#include "phase_contract.c"

struct eigen_record {
  ax_u32 budget, status, peak, api_peak, polls, allocations, leaf_opens, leaf_polls;
  ax_i32 returned;
  ax_u32 live, files, release_failures, fault, kind;
};
struct eigen_record eigen_records[192];
char eigen_answers[192][160];
ax_u32 eigen_cases, eigen_failure, eigen_allocations;
static ax_u32 eigen_work_limit;
static char prior[CAS_SESSION_BYTES], successful[CAS_SESSION_BYTES];
__attribute__((noinline)) void eigen_checkpoint(void) {
  __asm__ volatile("nop");
}
static void fresh(void) {
  first = (struct block*)arena.bytes;
  *first = (struct block){0, sizeof(arena.bytes) - sizeof(*first), 1, 0};
  memset(files, 0, sizeof(files));
  fixture_live = fixture_peak = fixture_calls = fixture_publish = fixture_file_open = 0;
  fixture_reads = fixture_phase_peak = 0;
  fixture_io = (struct io_record){0};
  fixture_fail_after_allocation = 0;
  fixture_leaf_fault = fixture_leaf_loading = fixture_leaf_cancel_after = 0;
  fixture_leaf_polls = fixture_leaf_opens = fixture_leaf_release_failures = 0;
  fixture_key_polls = fixture_leaf_import_polls = 0;
  fixture_active_request = NULL;
  fixture_leaf_allocation = NULL;
  current_key = AX_KEY_NONE;
  eigen_work_limit = 1000000;
  view = (struct cas_view){.magic = CAS_PHASE_MAGIC,
                           .version = CAS_PHASE_VERSION,
                           .bytes = sizeof(view),
                           .expression = expression,
                           .expression_capacity = sizeof(expression)};
  strcpy(session, "D=quote(7)\nQ=quote(9)\na=quote(11)\nlast=quote(1/3)\n");
}
static int check(const char* expression, ax_u32 budget, ax_u32 expected, const char* answer,
                 ax_u32 kind) {
  if (eigen_cases >= 192 || strlen(expression) >= CAS_EXPRESSION_BYTES)
    return 1;
  strcpy(view.expression, expression);
  strcpy(prior, session);
  struct cas_evaluation request = {.version = CAS_PHASE_VERSION,
                                   .bytes = sizeof(request),
                                   .view = &view,
                                   .session = session,
                                   .session_capacity = sizeof(session),
                                   .heap_budget = budget,
                                   .work_limit = eigen_work_limit};
  fixture_active_request = &request;
  ax_i32 returned = cas_evaluate_phase(&api, &request);
  fixture_active_request = NULL;
  struct eigen_record* row = &eigen_records[eigen_cases];
  *row = (struct eigen_record){budget,
                               request.status,
                               request.peak_bytes,
                               fixture_peak,
                               request.polls,
                               fixture_calls,
                               fixture_leaf_opens,
                               fixture_leaf_polls,
                               returned,
                               fixture_live,
                               fixture_file_open,
                               fixture_leaf_release_failures,
                               fixture_leaf_fault,
                               kind};
  size_t answer_bytes = strlen(view.answer);
  if (answer_bytes >= sizeof(eigen_answers[eigen_cases]))
    answer_bytes = sizeof(eigen_answers[eigen_cases]) - 1;
  memcpy(eigen_answers[eigen_cases], view.answer, answer_bytes);
  eigen_answers[eigen_cases][answer_bytes] = 0;
  ++eigen_cases;
  eigen_checkpoint();
  if (request.peak_bytes > budget || request.live_bytes || fixture_file_open)
    return 2;
  int terminal = fixture_leaf_fault == 7 || fixture_leaf_fault == 8;
  if (terminal) {
    if (returned != AX_E_RESOURCE || fixture_leaf_release_failures != 1 ||
        !fixture_leaf_allocation || !fixture_live || strcmp(prior, session))
      return 3;
    const unsigned char* bytes = fixture_leaf_allocation;
    for (unsigned i = 0; i < fixture_leaf_bytes; ++i)
      if (bytes[i])
        return 4;
  } else if (fixture_live || fixture_leaf_allocation)
    return 5;
  if (kind == 3 && request.status != EIGEN_OK && request.status != EIGEN_OOM)
    return 10;
  if (expected == UINT32_MAX) {
    if (returned == AX_OK && request.status == EIGEN_OK) {
      if (!answer || strcmp(view.answer, answer))
        return 6;
    } else if (strcmp(prior, session))
      return 7;
  } else if ((!terminal && returned != AX_OK) || (ax_u32)request.status != expected ||
             (answer && strcmp(view.answer, answer)))
    return 8;
  if (request.status != EIGEN_OK && strcmp(prior, session))
    return 9;
  return 0;
}
#define CHECK(expression, budget, status, answer, kind)                                            \
  do {                                                                                             \
    int result = check(expression, budget, status, answer, kind);                                  \
    if (result) {                                                                                  \
      eigen_failure = result;                                                                      \
      return (int)eigen_cases;                                                                     \
    }                                                                                              \
  } while (0)

static int typed_value_phases(ax_u32 budget) {
  fresh();
  fixture_leaf_mode = 1;
  static const char exact[] = "list(matrix(vector(1/3)),2^(1/2),list(pi,1/7))\n";
  CHECK("list(matrix(vector(1/3)),sqrt(2),list(pi,1/7))", budget, EIGEN_OK, exact, 10);
  strcpy(successful, session);
  view.evaluation_mode = CAS_DISPLAY_APPROXIMATE;
  CHECK("a=99", budget, EIGEN_OK,
        "list(matrix(vector(0.3333333333)),1.414213562,list(3.141592654,0.1428571429))\n", 11);
  if (strcmp(successful, session))
    return 210;
  view.evaluation_mode = CAS_DISPLAY_EXACT;
  CHECK("a=99", budget, EIGEN_OK, exact, 11);
  if (strcmp(successful, session))
    return 211;
  view.evaluation_mode = CAS_EVAL_EXACT;
  CHECK("M=matrix(vector(2))", budget, EIGEN_OK, "", 10);
  CHECK("eigen(M)", budget, EIGEN_OK, "", 10);
  CHECK("D", budget, EIGEN_OK, "matrix(vector(2))\n", 10);
  CHECK("Q", budget, EIGEN_OK, "matrix(vector(1))\n", 10);
  CHECK("det(D)", budget, EIGEN_OK, "2\n", 10);
  CHECK("V=vector(7)", budget, EIGEN_OK, "", 10);
  CHECK("length(V)", budget, EIGEN_OK, "1\n", 10);
  CHECK("V", budget, EIGEN_OK, "vector(7)\n", 10);
  CHECK("list()[1]", budget, EIGEN_ERROR, NULL, 12);
  CHECK("V", budget, EIGEN_OK, "vector(7)\n", 10);
  /* The 807-byte source has a short display, but its exact typed save exceeds
   * the 4096-byte session capacity. A failure must preserve the previous save. */
  char large[816];
  memcpy(large, "b=list(", 7);
  unsigned used = 7;
  for (unsigned i = 0; i < 200; ++i) {
    if (i)
      large[used++] = ',';
    memcpy(large + used, "1/3", 3);
    used += 3;
  }
  large[used++] = ')';
  large[used] = 0;
  CHECK(large, budget, EIGEN_OUTPUT_FULL, "output buffer full", 12);
  CHECK("V", budget, EIGEN_OK, "vector(7)\n", 10);
  return 0;
}

int cas_eigensym_phase_entry(void) {
  for (unsigned large = 0; large < 2; ++large) {
    ax_u32 budget = large ? 49152 : 32768;
    int typed = typed_value_phases(budget);
    if (typed)
      return typed;
    fresh();
    fixture_leaf_mode = 1;
    CHECK("eigenval(((1,0),(0,2)))", budget, EIGEN_OK, "((1,0),(0,2))\n", 0);
    CHECK("eigenvec(((1,0),(0,2)))", budget, EIGEN_OK, "((1,0),(0,1))\n", 0);
    CHECK("eigen(((2,1),(1,2)))\n(D[1,1],D[2,2])", budget, EIGEN_OK, "(1,3)\n", 1);
    strcpy(successful, session);
    CHECK("last", budget, EIGEN_OK, "(1,3)\n", 1);
    CHECK("eigenval(((1,2),(3,4)))", budget, EIGEN_ERROR, "eigen: matrix is not symmetric", 2);
    if (strcmp(successful, session))
      return 200;
    CHECK("(D[1,1],D[2,2],a)", budget, EIGEN_OK, "(1,3,11)\n", 1);
    CHECK("eigenval(((1,x),(x,2)))", budget, EIGEN_ERROR, "eigen: matrix is not real numerical", 2);
    fresh();
    fixture_leaf_mode = 1;
    CHECK("eigen(((2,1,0),(1,2,1),(0,1,2)))", budget, EIGEN_OK, "", 8);
    static const char* const capacities[] = {"eigenval(unit(4))[1,1]", "eigenval(unit(8))[1,1]",
                                             "eigenval(unit(16))[1,1]", "eigenval(unit(32))[1,1]"};
    for (unsigned n = 0; n < sizeof(capacities) / sizeof(capacities[0]); ++n) {
      fresh();
      fixture_leaf_mode = 1;
      CHECK(capacities[n], budget, UINT32_MAX, "1\n", 3);
    }
    fresh();
    fixture_leaf_mode = 1;
    fixture_leaf_cancel_after = 1;
    CHECK("eigenval(unit(16))", budget, EIGEN_CANCELLED, "cancelled", 4);
    if (!fixture_leaf_polls || !fixture_leaf_opens)
      return 201;
    /* The callback is queried once per 64 evaluator polls. request.polls at
     * the callback still contains the completed import count; subtract those
     * key queries to obtain the actual expression-local cancellation poll.
     * Do not infer it from the aggregate import/eval/export phase counter. */
    ax_u32 cancelled_polls = 64u * (fixture_key_polls - fixture_leaf_import_polls / 64u);
    if (cancelled_polls <= fixture_leaf_import_polls)
      return 204; /* The selected quota must permit the prior session import. */
    fixture_leaf_cancel_after = 0;
    CHECK("(D,Q,last)", budget, EIGEN_OK, "(7,9,1/3)\n", 1);
    /* The same deterministic preparation reached the first in-leaf key poll
     * at cancelled_polls. Exhaust work at that poll without a key event. */
    fresh();
    fixture_leaf_mode = 1;
    eigen_work_limit = cancelled_polls - 1;
    CHECK("eigenval(unit(16))", budget, EIGEN_LIMIT, "work limit reached", 9);
    if (fixture_leaf_opens != 1)
      return 203;
    eigen_work_limit = 1000000;
    CHECK("(D,Q,last)", budget, EIGEN_OK, "(7,9,1/3)\n", 1);
    for (unsigned mode = 1; mode <= 2; ++mode)
      for (unsigned fault = 1; fault <= 9; ++fault) {
        fresh();
        fixture_leaf_mode = mode;
        CHECK("a=list(matrix(vector(1/3)),sqrt(2),list(pi,1/7))", budget, EIGEN_OK, "", 10);
        fixture_leaf_fault = fault;
        CHECK(mode == 1 ? "eigen(((2,1),(1,2)))" : "cos(1.0)", budget, EIGEN_ERROR,
              mode == 1 ? "eigen: numeric resource unavailable" : "numeric resource unavailable",
              5);
        if (fixture_leaf_opens != 1)
          return 202;
        if (fault != 7 && fault != 8) {
          fixture_leaf_fault = 0;
          CHECK("(D,Q,last)", budget, EIGEN_OK, "(7,9,1/3)\n", 1);
        }
      }
    fresh();
    fixture_leaf_mode = 1;
    CHECK("eigen(((2,1),(1,2)))", budget, EIGEN_OK, "", 6);
    eigen_allocations = fixture_calls;
    /* Every public allocation boundary through successful D/Q publication,
     * including engine/leaf images, engine arenas and result/session export. */
    for (unsigned cut = 1; cut < eigen_allocations; ++cut) {
      fresh();
      fixture_leaf_mode = 1;
      fixture_fail_after_allocation = cut;
      CHECK("eigen(((2,1),(1,2)))", budget, UINT32_MAX, NULL, 7);
      fixture_fail_after_allocation = 0;
      CHECK("(D,Q,last)", budget, EIGEN_OK, "(7,9,1/3)\n", 1);
    }
  }
  return 0;
}
