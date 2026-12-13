/* SPDX-License-Identifier: GPL-2.0-or-later
 * ARM/newlib engine fixture. The API allocator is simulated, not stock OS. */
#include "aspex_sdk.h"
#include "eigen_cas.h"
#include <stdint.h>
#include <string.h>

extern ax_status axf_app_entry(const struct ax_api*, const struct ax_call*, struct ax_result*);
static union {
  uint64_t align;
  unsigned char bytes[768 * 1024];
} arena;
struct block {
  struct block* next;
  uint32_t size, available, unused;
};
static struct block* first;
uint32_t fixture_live, fixture_peak, fixture_calls, fixture_cases;
uint32_t fixture_engine_live, fixture_newlib_retained, fixture_scope_released;
uint32_t fixture_typed_session_replay;
struct measurement {
  uint32_t live, peak, allocations, polls;
} fixture_measurements[32];
static void* allocate(void* context, ax_u32 bytes) {
  (void)context;
  bytes = (bytes + 15u) & ~15u;
  for (struct block* p = first; p; p = p->next) {
    if (!p->available || p->size < bytes)
      continue;
    if (p->size > bytes + sizeof(struct block) + 16u) {
      struct block* n = (struct block*)((unsigned char*)(p + 1) + bytes);
      n->next = p->next;
      n->size = p->size - bytes - sizeof(*n);
      n->available = 1;
      p->next = n;
      p->size = bytes;
    }
    p->available = 0;
    fixture_live += p->size;
    if (fixture_live > fixture_peak)
      fixture_peak = fixture_live;
    ++fixture_calls;
    /* Match ax_app_mem_alloc, including reused blocks. calloc intentionally
     * relies on this public API guarantee; stale fixture bytes are not RAM. */
    memset(p + 1, 0, bytes);
    return p + 1;
  }
  return NULL;
}
static ax_status release(void* context, void* pointer) {
  (void)context;
  if (!pointer)
    return AX_OK;
  struct block* p = (struct block*)pointer - 1;
  if (p->available)
    return AX_E_ARGUMENT;
  fixture_live -= p->size;
  p->available = 1;
  for (p = first; p && p->next;) {
    if (p->available && p->next->available) {
      p->size += sizeof(*p) + p->next->size;
      p->next = p->next->next;
    } else
      p = p->next;
  }
  return AX_OK;
}
static void* resize(void* context, void* pointer, ax_u32 bytes) {
  void* p = allocate(context, bytes);
  if (p && pointer) {
    struct block* b = (struct block*)pointer - 1;
    memcpy(p, pointer, b->size < bytes ? b->size : bytes);
    release(context, pointer);
  }
  return p;
}
static ax_i32 open_named(void* context, const char* name, ax_u32 mode) {
  (void)context;
  (void)name;
  (void)mode;
  return AX_E_NOT_FOUND;
}
static ax_i32 read_file(void* context, ax_i32 handle, void* p, ax_u32 n) {
  (void)context;
  (void)handle;
  (void)p;
  (void)n;
  return AX_E_IO;
}
static ax_i32 write_file(void* context, ax_i32 handle, const void* p, ax_u32 n) {
  (void)context;
  (void)handle;
  (void)p;
  (void)n;
  return AX_E_IO;
}
static ax_status close_file(void* context, ax_i32 handle) {
  (void)context;
  (void)handle;
  return AX_OK;
}
static const struct {
  const char *expression, *answer;
} cases[] = {
    {"1/3+1/6", "1/2\n"},
    {"100!", "93326215443944152681699238856266700490715968264381621468592963895"
             "21759999322991560894146397615651828625369792082722375825118521091"
             "6864000000000000000000000000\n"},
    {"simplify(sin(x)^2+cos(x)^2)", "1\n"},
    {"expand((x+1)^4)", "x^4 + 4 x^3 + 6 x^2 + 4 x + 1\n"},
    {"factor(x^4-1)", "(x - 1) (x + 1) (x^2 + 1)\n"},
    {"factor(360)", "2^3 3^2 5\n"},
    {"d(sin(x)*x^2,x)", "2 x sin(x) + x^2 cos(x)\n"},
    {"integral(x^2,x)", "1/3 x^3\n"},
    {"integral(sin(x),x)", "-cos(x)\n"},
    {"defint(x^2,x,0,1)", "1/3\n"},
    {"roots(x^2-2,x)", "(-2^(1/2),2^(1/2))\n"},
    {"det(((1,2),(3,4)))", "-2\n"},
    {"inv(((1,2),(3,4)))", "((-2,1),(3/2,-1/2))\n"},
    {"inner(((1,2),(3,4)),((5,6),(7,8)))", "((19,22),(43,50))\n"},
    {"float(sqrt(2))", "1.414213562\n"},
    {"solve(x^2-2,x)", "solve(x^2 - 2,x)\n"},
    {"simplify((x^2-1)/(x-1))", "(x^2 - 1) / (x - 1)\n"},
    {"a=7", ""},
    {"a+1", "8\n"},
};
static int cancel(void* context) {
  (void)context;
  return 1;
}
static char output[8192];
static char saved[4096];
int main(void) {
  eigen_configure(512u * 1024u, 1000000u);
  for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
    if (eigen_eval(cases[i].expression, output, sizeof(output)) || strcmp(output, cases[i].answer))
      return 100 + i;
    struct eigen_stats s = eigen_statistics();
    fixture_measurements[i] =
        (struct measurement){s.live_bytes, s.peak_bytes, s.allocations, s.poll_count};
    ++fixture_cases;
  }
  if (eigen_eval("f(x)=x^2+1\nb=quote(a)\ns=\"hello "
                 "world\"\nq=float(1/7)\nm=((1/3,2),(3,4))",
                 output, sizeof(output)))
    return 190;
  if (eigen_export_session(saved, sizeof(saved)) || !strstr(saved, "0.14285714285714285"))
    return 191;
  eigen_reset();
  if (eigen_eval(saved, output, sizeof(output)))
    return 192;
  if (eigen_eval("a=9\nb\nf(a)\nq==float(1/7)\ns\nm[1,1]", output, sizeof(output)) ||
      strcmp(output, "9\n82\n1\nhello world\n1/3\n"))
    return 193;
  fixture_typed_session_replay = 1;
  if (eigen_eval("1/0", output, sizeof(output)) != EIGEN_ERROR || eigen_statistics().live_bytes)
    return 201;
  if (eigen_eval("2+2", output, sizeof(output)) || strcmp(output, "4\n"))
    return 202;
  eigen_set_interrupt(cancel, NULL);
  if (eigen_eval("expand((x+1)^9)", output, sizeof(output)) != EIGEN_CANCELLED ||
      eigen_statistics().live_bytes)
    return 203;
  eigen_set_interrupt(NULL, NULL);
  if (eigen_eval("f(x)=f(x)\nf(1)", output, sizeof(output)) != EIGEN_ERROR)
    return 204;
  if (eigen_eval("zero(2147483647,2147483647)", output, sizeof(output)) != EIGEN_ERROR)
    return 205;
  if (eigen_eval("unit(65536)", output, sizeof(output)) != EIGEN_ERROR)
    return 207;
  char deep[262];
  memset(deep, '(', 130);
  deep[130] = '1';
  memset(deep + 131, ')', 130);
  deep[261] = 0;
  if (eigen_eval(deep, output, sizeof(output)) != EIGEN_LIMIT)
    return 208;
  if (eigen_eval("100!", output, 4) != EIGEN_OUTPUT_FULL)
    return 206;
  for (unsigned i = 0; i < 64; ++i) {
    eigen_configure(512u * 1024u, 1000000u);
    eigen_fail_after(i);
    if (eigen_eval("expand((x+1)^6)", output, sizeof(output)) != EIGEN_OOM ||
        eigen_statistics().live_bytes)
      return 300 + i;
    eigen_fail_after(SIZE_MAX);
    if (eigen_eval("2+2", output, sizeof(output)) || strcmp(output, "4\n"))
      return 400 + i;
    eigen_reset();
  }
  eigen_reset();
  fixture_engine_live = eigen_statistics().live_bytes;
  return fixture_engine_live ? 500 : 0;
}
int cas_contract_entry(void) {
  first = (struct block*)arena.bytes;
  *first = (struct block){NULL, sizeof(arena) - sizeof(*first), 1, 0};
  static const struct ax_api api = {.magic = AX_API_MAGIC,
                                    .major = 1,
                                    .minor = 7,
                                    .size = sizeof(struct ax_api),
                                    .capabilities = AX_CAP_MEMORY | AX_CAP_APP_FILES |
                                                    AX_CAP_NAMED_FILES | AX_CAP_REALLOC,
                                    .context = &arena,
                                    .mem_alloc = allocate,
                                    .mem_free = release,
                                    .mem_realloc = resize,
                                    .file_open_named = open_named,
                                    .file_read = read_file,
                                    .file_write = write_file,
                                    .file_close = close_file};
  struct ax_result result = {0};
  struct ax_call call = {0};
  ax_status status = axf_app_entry(&api, &call, &result);
  fixture_newlib_retained = fixture_live;
  /* Runtime owns API allocations for the invocation, including newlib's
   * reentrancy caches; simulate that separate scope boundary explicitly. */
  for (;;) {
    struct block* p = first;
    while (p && p->available)
      p = p->next;
    if (!p)
      break;
    fixture_scope_released += p->size;
    release(&arena, p + 1);
  }
  return status ? 800 : (int)result.value.number;
}
