/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_HISTORY_H
#define EIGEN_HISTORY_H
#include <stddef.h>
#define HISTORY_COUNT 8u
#define HISTORY_LENGTH 256u
struct history {
  char entry[HISTORY_COUNT][HISTORY_LENGTH + 1];
  unsigned count;
  /* A displayed prefix is never an executable history expression. Complete
   * records are owned by the optional paged notebook and recalled by ordinal. */
  unsigned preview_mask;
};
void history_push(struct history*, const char*);
/* Appends comment records atomically; definitions remain unchanged on FULL. */
int history_append(const struct history*, char* session, size_t capacity);
void history_restore(struct history*, const char* session);
#endif
