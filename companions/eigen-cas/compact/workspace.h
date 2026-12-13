/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_WORKSPACE_H
#define EIGEN_COMPACT_WORKSPACE_H
#include <stddef.h>
#include <stdint.h>
#define CAS_ENGINE_HEAP_BUDGET 32768u
#define CAS_ENGINE_HEAP_LARGE 49152u
/* Preferences share the existing CRC-protected session record. They are
 * removed before engine replay and never alter serialized variable values. */
int cas_workspace_append(char* session, size_t capacity, uint32_t budget);
uint32_t cas_workspace_restore(char* session);
#endif
