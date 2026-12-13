/* SPDX-License-Identifier: MIT */
#include "stock_services.h"
#include <stddef.h>

/* Authored scope boundary and freestanding memory helpers for the target
 * fixture only. Neither this scope nor MMIO register contents are an OS run. */
struct ax_service_scope fixture_scope;
struct ax_service_scope* ax_resource_scope(void* context) {
  return context == &fixture_scope ? &fixture_scope : 0;
}
void fixture_set_child(ax_u32 value) {
  fixture_scope.child_scopes = value;
}
void* memset(void* output, int value, size_t bytes) {
  unsigned char* p = output;
  while (bytes--)
    *p++ = (unsigned char)value;
  return output;
}
void* memcpy(void* output, const void* input, size_t bytes) {
  unsigned char* to = output;
  const unsigned char* from = input;
  while (bytes--)
    *to++ = *from++;
  return output;
}
