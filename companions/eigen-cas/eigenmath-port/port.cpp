/* SPDX-License-Identifier: GPL-2.0-or-later
 * Aspex companion experiment, independent of the Prizm UI by gbl08ma. */
#include "defs.h"
#include "eigen_cas.h"
#undef malloc
#undef free
#undef strdup

#if defined(__clang__)
// The port-generated stop() always longjmps to stop_return; it never returns.
__attribute__((analyzer_noreturn)) void stop(char*);
#endif

struct alignas(max_align_t) allocation {
  allocation *next, *prev;
  size_t charged;
};
static_assert(sizeof(allocation) % alignof(max_align_t) == 0,
              "Every tracked payload must retain malloc alignment");
static allocation* owned;
static size_t memory_budget = 512u * 1024u, work_limit = 1000000u;
static size_t fail_after = SIZE_MAX;
static struct eigen_stats stats;
static int status;
static char error_text[128];
static char* destination;
static size_t destination_size, destination_used;
static char input_copy[4097];
static eigen_interrupt interrupt_callback;
static void* interrupt_context;
static unsigned parse_depth;
int eigen_exporting;
void eigen_parse_enter(void) {
  if (++parse_depth > 64) {
    status = EIGEN_LIMIT;
    stop((char*)"parser depth limit");
  }
  eigen_poll();
}
void eigen_parse_leave(void) {
  --parse_depth;
}
int eigen_product(int a, int b) {
  if (a < 0 || b < 0 || (b && a > INT_MAX / b))
    stop((char*)"tensor dimension overflow");
  return a * b;
}

void eigen_record_error(const char* s) {
  if (status == EIGEN_OK)
    status = EIGEN_ERROR;
  size_t i = 0;
  for (; s[i] && i + 1 < sizeof(error_text); ++i)
    error_text[i] = s[i];
  error_text[i] = 0;
}
void eigen_poll(void) {
  if (++stats.poll_count > work_limit) {
    status = EIGEN_LIMIT;
    stop((char*)"work limit reached");
  }
  if ((stats.poll_count & 63u) == 0 && interrupt_callback &&
      interrupt_callback(interrupt_context)) {
    status = EIGEN_CANCELLED;
    stop((char*)"cancelled");
  }
}
void* eigen_malloc(size_t n) {
  if (!n)
    n = 1;
  if (!fail_after || n > SIZE_MAX - sizeof(allocation) ||
      sizeof(allocation) + n > memory_budget - stats.live_bytes) {
    status = EIGEN_OOM;
    stop((char*)"memory budget exhausted");
  }
  allocation* p = (allocation*)malloc(sizeof(allocation) + n);
  if (!p) {
    status = EIGEN_OOM;
    stop((char*)"allocator exhausted");
  }
  if (fail_after != SIZE_MAX)
    --fail_after;
  p->charged = sizeof(allocation) + n;
  p->prev = NULL;
  p->next = owned;
  if (owned)
    owned->prev = p;
  owned = p;
  stats.live_bytes += p->charged;
  if (stats.live_bytes > stats.peak_bytes)
    stats.peak_bytes = stats.live_bytes;
  ++stats.allocations;
  return p + 1;
}
void eigen_free(void* ptr) {
  if (!ptr)
    return;
  allocation* p = (allocation*)ptr - 1;
  if (p->prev)
    p->prev->next = p->next;
  else
    owned = p->next;
  if (p->next)
    p->next->prev = p->prev;
  stats.live_bytes -= p->charged;
  free(p);
}
char* eigen_strdup(const char* s) {
  size_t len = strlen(s) + 1;
  char* p = (char*)eigen_malloc(len);
  memcpy(p, s, len);
  return p;
}
void printchar(int c) {
  if (destination_used + 1 >= destination_size) {
    status = EIGEN_OUTPUT_FULL;
    stop((char*)"output buffer full");
  }
  destination[destination_used++] = (char)c;
  destination[destination_used] = 0;
}
void printchar_nowrap(int c) {
  printchar(c);
}
void printstr(char* s) {
  while (*s)
    printchar(*s++);
}
void display(U* p) {
  printline(p);
}
void clear_term(void) {}
void eval_display(void) {
  eval_print();
}
void eval_draw(void) {
  stop((char*)"draw is not included in this companion");
}
void eval_finetiming(void) {
  stop((char*)"Prizm hardware timing is not supported");
}

void eigen_reset_init(void);
void eigen_reset_scan(void);
void eigen_reset_mstr(void);
void eigen_reset_alloc(void);
void eigen_reset_bignum(void);
extern int run_startup_script_again;
extern void set_rnd_seed(int);

void eigen_reset(void) {
  while (owned)
    eigen_free(owned + 1);
  eigen_reset_init();
  eigen_reset_scan();
  eigen_reset_mstr();
  eigen_reset_alloc();
  eigen_reset_bignum();
  memset(symtab, 0, NSYM * sizeof(U));
  memset(binding, 0, NSYM * sizeof(U*));
  memset(arglist, 0, NSYM * sizeof(U*));
  memset(stack, 0, TOS * sizeof(U*));
  frame = stack + TOS;
  tos = 0;
  p0 = p1 = p2 = p3 = p4 = p5 = p6 = p7 = p8 = p9 = NULL;
  zero = one = imaginaryunit = NULL;
  expanding = esc_flag = test_flag = draw_flag = trigmode = 0;
  run_startup_script_again = 0;
  parse_depth = 0;
  eigen_exporting = 0;
  set_rnd_seed(1);
}
void eigen_configure(size_t budget_bytes, size_t poll_limit) {
  eigen_reset();
  memory_budget = budget_bytes;
  work_limit = poll_limit;
  fail_after = SIZE_MAX;
  interrupt_callback = NULL;
  interrupt_context = NULL;
}
void eigen_fail_after(size_t n) {
  fail_after = n;
}
void eigen_set_interrupt(eigen_interrupt callback, void* context) {
  interrupt_callback = callback;
  interrupt_context = context;
}
int eigen_eval(const char* input, char* output, size_t capacity) {
  status = EIGEN_OK;
  error_text[0] = 0;
  stats.peak_bytes = stats.live_bytes;
  stats.allocations = stats.poll_count = 0;
  destination = output;
  destination_size = capacity;
  destination_used = 0;
  if (output && capacity)
    output[0] = 0;
  if (!input || !output || capacity == 0)
    return EIGEN_INVALID;
  size_t len = 0;
  while (input[len] && len < sizeof(input_copy))
    ++len;
  if (len >= sizeof(input_copy))
    return EIGEN_INVALID;
  memcpy(input_copy, input, len + 1);
  run(input_copy);
  if (status != EIGEN_OK)
    eigen_reset();
  destination = NULL;
  destination_size = destination_used = 0;
  return status;
}
const char* eigen_error(void) {
  return error_text;
}
struct eigen_stats eigen_statistics(void) {
  return stats;
}
extern jmp_buf stop_return;
/* The old printer has no syntax for an axis of length one, or a string
 * containing quotes/newlines. Refuse these before writing a misleading save.
 * Bounds are deliberately tighter than the parser's limit to allow quote(). */
static int replayable(U* p, unsigned depth) {
  if (!p || depth > 28)
    return 0;
  if (isstr(p))
    return strpbrk(p->u.str, "\"\r\n") == NULL;
  if (isdouble(p))
    return isfinite(p->u.d);
  if (istensor(p)) {
    T* t = p->u.tensor;
    for (int d = 0; d < t->ndim; ++d)
      if (t->dim[d] < 2)
        return 0;
    if (depth + (unsigned)t->ndim > 28)
      return 0;
    for (int i = 0; i < t->nelem; ++i)
      if (!replayable(t->elem[i], depth + t->ndim))
        return 0;
  } else if (iscons(p)) {
    while (iscons(p)) {
      if (!replayable(car(p), depth + 1))
        return 0;
      p = cdr(p);
    }
  }
  return 1;
}
int eigen_export_session(char* output, size_t capacity) {
  status = EIGEN_OK;
  error_text[0] = 0;
  destination = output;
  destination_size = capacity;
  destination_used = 0;
  if (!output || !capacity)
    return EIGEN_INVALID;
  output[0] = 0;
  stats.poll_count = 0;
  if (!setjmp(stop_return)) {
    init();
    for (int i = SYMBOL_A; i < NSYM; ++i) {
      if (i > SYMBOL_Z && i < USR_SYMBOLS)
        continue;
      if (symtab[i].u.printname && binding[i] != symbol(i) && !replayable(binding[i], 0)) {
        strcpy(error_text, "session value cannot be represented by replay syntax");
        destination = NULL;
        destination_size = destination_used = 0;
        return EIGEN_INVALID;
      }
    }
    eigen_exporting = 1;
    for (int i = SYMBOL_A; i < NSYM; ++i) {
      if (i > SYMBOL_Z && i < USR_SYMBOLS)
        continue;
      U* sym = symbol(i);
      if (!sym->u.printname || binding[i] == sym)
        continue;
      printstr(sym->u.printname);
      if (arglist[i] != symbol(NIL))
        print_arg_list(arglist[i]);
      printchar('=');
      int function = arglist[i] != symbol(NIL);
      if (!function)
        printstr((char*)"quote(");
      print(binding[i]);
      if (!function)
        printchar(')');
      printchar('\n');
    }
  }
  eigen_exporting = 0;
  /* Output overflow happens only after mstr has released its temporary copy;
   * the expression tree remains valid. An allocator failure still requires
   * the full reset because upstream temporaries can be stranded by longjmp. */
  if (status != EIGEN_OK && status != EIGEN_OUTPUT_FULL)
    eigen_reset();
  destination = NULL;
  destination_size = destination_used = 0;
  return status;
}
