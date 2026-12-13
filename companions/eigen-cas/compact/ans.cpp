/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "defs.h"
#include "eigen_cas.h"

static int importing;

/* Internal successful-result publication bypasses the user-facing read-only
 * binding guard. This stores the actual rooted value, not printed text. */
void eigen_last_store(U* value) {
  binding[LAST] = value;
  arglist[LAST] = symbol(NIL);
}

void eigen_last_restore(void) {
  /* This is the sole writable replay form. quote is inspected as syntax;
   * its body is installed without evaluating functions or current bindings. */
  if (!importing || length(p1) != 3 || car(caddr(p1)) != symbol(QUOTE) ||
      length(caddr(p1)) != 2)
    stop((char*)"last is reserved for Ans");
  eigen_last_store(cadr(caddr(p1)));
  push(symbol(NIL));
}

extern "C" int eigen_import_session(const char* input, char* output, size_t capacity) {
  importing = 1;
  int result = eigen_eval(input, output, capacity);
  /* eigen_eval handles its own longjmp and always returns through here. */
  importing = 0;
  return result;
}
