/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "history.h"
#include <string.h>
void history_push(struct history* h, const char* source) {
  size_t n = strlen(source);
  if (!n || n > HISTORY_LENGTH || strchr(source, '\n') || strchr(source, '\r'))
    return;
  if (h->count && !(h->preview_mask & (1u << (h->count - 1u))) &&
      strlen(h->entry[h->count - 1]) == n && !memcmp(h->entry[h->count - 1], source, n))
    return;
  if (h->count == HISTORY_COUNT) {
    memmove(h->entry, h->entry + 1, (HISTORY_COUNT - 1) * sizeof(h->entry[0]));
    h->preview_mask >>= 1;
    --h->count;
  }
  h->preview_mask &= ~(1u << h->count);
  memcpy(h->entry[h->count++], source, n + 1);
}
int history_append(const struct history* h, char* session, size_t capacity) {
  size_t n = strlen(session), needed = n + 1;
  for (unsigned i = 0; i < h->count; ++i)
    if (!(h->preview_mask & (1u << i)))
      needed += strlen(h->entry[i]) + 4;
  if (n && session[n - 1] != '\n')
    ++needed;
  if (needed > capacity)
    return -1;
  if (n && session[n - 1] != '\n')
    session[n++] = '\n';
  for (unsigned i = 0; i < h->count; ++i) {
    if (h->preview_mask & (1u << i))
      continue;
    memcpy(session + n, "#H:", 3);
    n += 3;
    size_t length = strlen(h->entry[i]);
    memcpy(session + n, h->entry[i], length);
    n += length;
    session[n++] = '\n';
  }
  session[n] = 0;
  return 0;
}
void history_restore(struct history* h, const char* session) {
  h->count = 0;
  h->preview_mask = 0;
  for (const char* line = session; *line;) {
    const char* end = strchr(line, '\n');
    if (!end)
      end = line + strlen(line);
    size_t n = (size_t)(end - line);
    if (n > 3 && n <= HISTORY_LENGTH + 3 && !memcmp(line, "#H:", 3)) {
      char value[HISTORY_LENGTH + 1];
      memcpy(value, line + 3, n - 3);
      value[n - 3] = 0;
      history_push(h, value);
    }
    line = *end ? end + 1 : end;
  }
}
