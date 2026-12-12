/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_PORT_INTERNAL_H
#define EIGEN_PORT_INTERNAL_H
#include <stddef.h>
#include <stdint.h>
void* eigen_malloc(size_t n);
void eigen_free(void* p);
char* eigen_strdup(const char* s);
void eigen_poll(void);
void eigen_record_error(const char* s);
void eigen_parse_enter(void);
void eigen_parse_leave(void);
int eigen_product(int a, int b);
extern int eigen_exporting;
#define malloc eigen_malloc
#define free eigen_free
#define strdup eigen_strdup
#endif
