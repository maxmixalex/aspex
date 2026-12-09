/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_OBJECTS_H
#define EIGEN_COMPACT_OBJECTS_H
#include "aspex_objects.h"
#include <stddef.h>

#define CAS_OBJECT_ELEMENTS 16u
#define CAS_OBJECT_LITERAL_BYTES 257u
enum cas_object_issue {
  CAS_OBJECT_NONE,
  CAS_OBJECT_SERVICE,
  CAS_OBJECT_LAZY,
  CAS_OBJECT_ABSENT,
  CAS_OBJECT_KIND,
  CAS_OBJECT_SHAPE,
  CAS_OBJECT_CAPACITY,
  CAS_OBJECT_READ
};
/* This provider only borrows the live Core table for the current UI phase.
 * Object callbacks copy plain values; no original pointer is ever retained. */
struct cas_object_provider {
  const struct ax_objects_api* table;
  void* context;
  const struct ax_api* api;
};
ax_status cas_objects_open(const struct ax_api*, struct cas_object_provider*);
ax_status cas_objects_root(const struct cas_object_provider*, ax_u32 ordinal,
                           struct ax_object_root*);
ax_status cas_objects_inspect(const struct cas_object_provider*, ax_u32 ordinal,
                              struct ax_object_info*);
/* Preserve output on every failure, including closing a saved-list stream.
 * Only a currently lazy fixed list may use the optional bounded SDK reader;
 * live/unsaved values continue through the original copied-value callbacks.
 * Lists must contain numeric scalars and use the companion's ordered-list
 * constructor, including empty/singleton lists. Matrix shape is retained with
 * explicit constructors for singleton axes; zero matrix dimensions are invalid. */
ax_status cas_objects_literal(const struct cas_object_provider*, ax_u32 ordinal, char* output,
                              size_t capacity, enum cas_object_issue*);
#endif
