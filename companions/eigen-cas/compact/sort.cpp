/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "stdafx.h"
#include "defs.h"

/* Every evaluator sorting call owns a bounded array of U pointers. Iterative
 * heapsort needs no temporary owner or recursion and retains O(n log n) work. */
static void sift(U** values, unsigned root, unsigned count,
                 int (*compare)(const void*, const void*)) {
  while (root < count / 2) {
    unsigned child = 2 * root + 1;
    if (child + 1 < count && compare(values + child, values + child + 1) < 0)
      ++child;
    if (compare(values + root, values + child) >= 0)
      return;
    U* value = values[root];
    values[root] = values[child];
    values[child] = value;
    root = child;
  }
}

void eigen_sort(U** values, unsigned count, int (*compare)(const void*, const void*)) {
  for (unsigned root = count / 2; root; --root)
    sift(values, root - 1, count, compare);
  while (count > 1) {
    --count;
    U* value = values[0];
    values[0] = values[count];
    values[count] = value;
    sift(values, 0, count, compare);
  }
}
