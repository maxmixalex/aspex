/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_PERSISTENCE_H
#define EIGEN_COMPACT_PERSISTENCE_H
#include "phase.h"
enum cas_persistence_operation { CAS_PERSIST_LOAD, CAS_PERSIST_SAVE };
struct cas_persistence {
  uint32_t version, bytes, capacity, generation, operation;
};
typedef int32_t (*cas_persistence_fn)(const struct ax_api*, struct cas_view*, char*,
                                      struct cas_persistence*);
int32_t cas_persistence_entry(const struct ax_api*, struct cas_view*, char*,
                              struct cas_persistence*);
#endif
