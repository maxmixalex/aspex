/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_FORMAT_H
#define EIGEN_COMPACT_FORMAT_H
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
int eigen_format_double(char*, size_t, double, unsigned);
int eigen_snprintf(char*, size_t, const char*, ...);
#ifdef __cplusplus
}
#endif
#endif
