/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_SESSION_H
#define EIGEN_SESSION_H
#include <stddef.h>
#include <stdint.h>
/* Two generation/CRC-protected private files. Never replaces the current
 * verified generation. A missing/invalid pair is reported as empty. */
int session_load(char* data, size_t capacity, uint32_t* generation);
int session_save(const char* data, uint32_t* generation);
#endif
