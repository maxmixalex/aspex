/* SPDX-License-Identifier: MIT. Freestanding UIKit aggregate initialization. */
#include <stddef.h>
void* memset(void* output, int value, size_t bytes) {
  unsigned char* p = output;
  while (bytes--)
    *p++ = (unsigned char)value;
  return output;
}
