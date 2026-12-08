#include <stddef.h>
/* Freestanding compiler support for zero-initialized Core-local structures.
 * This is not an application service or a second runtime. */
void* memset(void* p, int value, size_t n) {
  unsigned char* b = p;
  for (size_t i = 0; i < n; ++i)
    b[i] = (unsigned char)value;
  return p;
}

void* memcpy(void* destination, const void* source, size_t n) {
  unsigned char* d = destination;
  const unsigned char* s = source;
  for (size_t i = 0; i < n; ++i)
    d[i] = s[i];
  return destination;
}

size_t strlen(const char* value) {
  size_t size = 0;
  while (value[size])
    ++size;
  return size;
}
