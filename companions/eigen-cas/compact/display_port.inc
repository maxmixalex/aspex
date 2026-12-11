/* SPDX-License-Identifier: GPL-2.0-or-later
 * Appended to generated port.cpp: shares its allocator/output boundary only. */
#include "compact_display.h"

static void binding_source_text(U* value, unsigned depth) {
  eigen_poll();
  if (depth > 64)
    stop((char*)"variable preview exceeds expression depth");
  if (isstr(value)) {
    for (const unsigned char* text = (const unsigned char*)value->u.str; *text; ++text)
      if (*text < 32 || *text > 126 || *text == '"')
        stop((char*)"variable contains text unavailable in the editor");
  } else if (istensor(value)) {
    for (int i = 0; i < value->u.tensor->nelem; ++i)
      binding_source_text(value->u.tensor->elem[i], depth + 1);
  } else if (iscons(value)) {
    for (; iscons(value); value = cdr(value))
      binding_source_text(car(value), depth + 1);
  }
}

static int display_binding(int index, int approximate, int source_form, char* output,
                           size_t capacity) {
  /* This is a synchronous API boundary, never an evaluator callback. No init
   * is attempted: an unavailable Ans has no persistent value to display. */
  if (!output || !capacity || (approximate != 0 && approximate != 1) || eigen_display_active ||
      tos || frame != stack + TOS)
    return EIGEN_INVALID;
  output[0] = 0;
  status = EIGEN_OK;
  error_text[0] = 0;
  stats.peak_bytes = stats.live_bytes;
  stats.allocations = stats.poll_count = 0;
  U* answer = index >= 0 ? binding[index] : NULL;
  if (!answer || answer == symbol(index)) {
    eigen_record_error(index == LAST ? "Ans is not available" : "Variable is not available");
    return status;
  }
  eigen_display_pools pools;
  eigen_display_atoms_suspend(&pools);
  eigen_display_integers_suspend(&pools);
  eigen_display_text_suspend(&pools);
  allocation* previous_owned = owned;
  owned = NULL;
  U* registers[] = {p0, p1, p2, p3, p4, p5, p6, p7, p8, p9};
  int previous_expanding = expanding, previous_trigmode = trigmode;
  int previous_esc = esc_flag, previous_test = test_flag;
  int previous_exporting = eigen_exporting;
  p0 = p1 = p2 = p3 = p4 = p5 = p6 = p7 = p8 = p9 = symbol(NIL);
  expanding = 1;
  trigmode = esc_flag = 0;
  eigen_display_active = 1;
  /* A value copied into the editor must round-trip every binary64 bit. The
   * ordinary Ans display keeps its existing concise numeric presentation. */
  eigen_exporting = source_form;
  destination = output;
  destination_size = capacity;
  destination_used = 0;
  if (!setjmp(stop_return)) {
    if (source_form)
      binding_source_text(answer, 0);
    if (approximate) {
      push(answer);
      yyfloat();
      /* Check before normalization as well: 0*overflow must not collapse to
       * zero, and a finite exact rational must never become an infinity atom. */
      eigen_display_finite(stack[tos - 1], 0);
      eval();
      p0 = pop();
      eigen_display_finite(p0, 0);
    } else
      p0 = answer;
    printline(p0);
  }
  /* All temporary allocations belong to this separate list, including any
   * stranded by longjmp during an incomplete atom/tensor or integer creation.
   * Do not garbage-collect those partial objects; retire the complete list. */
  while (owned)
    eigen_free(owned + 1);
  owned = previous_owned;
  eigen_display_atoms_resume(&pools);
  eigen_display_integers_resume(&pools);
  eigen_display_text_resume(&pools);
  p0 = registers[0];
  p1 = registers[1];
  p2 = registers[2];
  p3 = registers[3];
  p4 = registers[4];
  p5 = registers[5];
  p6 = registers[6];
  p7 = registers[7];
  p8 = registers[8];
  p9 = registers[9];
  tos = 0;
  frame = stack + TOS;
  expanding = previous_expanding;
  trigmode = previous_trigmode;
  esc_flag = previous_esc;
  test_flag = previous_test;
  eigen_exporting = previous_exporting;
  eigen_display_active = 0;
  destination = NULL;
  destination_size = destination_used = 0;
  if (status != EIGEN_OK)
    output[0] = 0;
  return status;
}

int eigen_display_answer(int approximate, char* output, size_t capacity) {
  return display_binding(LAST, approximate, 0, output, capacity);
}

int eigen_finish_answer(int approximate, char* output, size_t capacity) {
  /* The phase already owns a complete serialized session. Its AST will be
   * destroyed immediately after this terminal rendering, so no suspended
   * atom/integer pools are needed. The ordinary read-only API above retains
   * its separate temporary allocation list and restoration guarantees. */
  if (!output || !capacity || (approximate != 0 && approximate != 1) || eigen_display_active ||
      tos || frame != stack + TOS)
    return EIGEN_INVALID;
  output[0] = 0;
  status = EIGEN_OK;
  error_text[0] = 0;
  stats.peak_bytes = stats.live_bytes;
  stats.allocations = stats.poll_count = 0;
  U* answer = binding[LAST];
  if (!answer || answer == symbol(LAST)) {
    eigen_record_error("Ans is not available");
    return status;
  }
  p0 = p1 = p2 = p3 = p4 = p5 = p6 = p7 = p8 = p9 = symbol(NIL);
  expanding = 1;
  trigmode = esc_flag = eigen_exporting = 0;
  eigen_display_active = 1;
  destination = output;
  destination_size = capacity;
  destination_used = 0;
  if (!setjmp(stop_return)) {
    if (approximate) {
      push(answer);
      yyfloat();
      eigen_display_finite(stack[tos - 1], 0);
      eval();
      p0 = pop();
      eigen_display_finite(p0, 0);
    } else
      p0 = answer;
    printline(p0);
  }
  eigen_display_active = 0;
  destination = NULL;
  destination_size = destination_used = 0;
  if (status != EIGEN_OK)
    output[0] = 0;
  /* Even a failed conversion can leave incomplete objects in the shared
   * allocation list. Only statistics and eigen_reset are valid after return;
   * the owner must retire the entire list without another GC/evaluation. */
  return status;
}

int eigen_display_variable(const char* name, size_t length, char* output, size_t capacity) {
  int index = -1;
  /* Compare only existing user names. usr_symbol would allocate a new symbol
   * for a failed lookup; evaluating the name would re-read later bindings. */
  if (name && length)
    for (int i = SYMBOL_A; i < NSYM; ++i) {
      if (i > SYMBOL_Z && i < USR_SYMBOLS)
        continue;
      if (symtab[i].u.printname && strlen(symtab[i].u.printname) == length &&
          !memcmp(name, symtab[i].u.printname, length)) {
        index = i;
        break;
      }
    }
  return display_binding(index, 0, 1, output, capacity);
}
