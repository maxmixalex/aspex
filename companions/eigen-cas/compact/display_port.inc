/* SPDX-License-Identifier: GPL-2.0-or-later
 * Appended to generated port.cpp: shares its allocator/output boundary only. */
#include "compact_display.h"

int eigen_display_answer(int approximate, char* output, size_t capacity) {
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
  U* answer = binding[LAST];
  if (!answer || answer == symbol(LAST)) {
    eigen_record_error("Ans is not available");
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
  p0 = p1 = p2 = p3 = p4 = p5 = p6 = p7 = p8 = p9 = symbol(NIL);
  expanding = 1;
  trigmode = esc_flag = 0;
  eigen_display_active = 1;
  destination = output;
  destination_size = capacity;
  destination_used = 0;
  if (!setjmp(stop_return)) {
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
  eigen_display_active = 0;
  destination = NULL;
  destination_size = destination_used = 0;
  if (status != EIGEN_OK)
    output[0] = 0;
  return status;
}
