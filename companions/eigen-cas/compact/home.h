/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_HOME_H
#define EIGEN_COMPACT_HOME_H
#include <stddef.h>

/* The optional Home protocol accepts at most 30 printable ASCII units.
 * A single evaluator line ending is presentation, not part of the expression.
 * Native operator tokens that would gain an implicit Ans are excluded. */
static inline size_t cas_home_length(const char* text) {
  if (!text)
    return 0;
  size_t length = 0;
  while (length < 30 && text[length] && text[length] != '\n') {
    if ((unsigned char)text[length] < 32u || (unsigned char)text[length] > 126u)
      return 0;
    ++length;
  }
  if (!length || (text[length] && !(text[length] == '\n' && !text[length + 1])))
    return 0;
  if ((length == 1 &&
       (text[0] == '+' || text[0] == '-' || text[0] == '*' || text[0] == '/' || text[0] == '^')) ||
      (length == 2 && text[0] == '^' && text[1] == '2'))
    return 0;
  return length;
}
#endif
