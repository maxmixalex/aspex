/* SPDX-License-Identifier: MIT. Freestanding UIKit aggregate initialization.
 * This example has no newlib startup, allocator, files or hidden task. */
#include <stddef.h>
void* memset(void* output, int value, size_t bytes) {
  unsigned char* p = output;
  while (bytes--)
    *p++ = (unsigned char)value;
  return output;
}
