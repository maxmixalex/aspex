/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef ASPEX_COMPACT_VALUES_H
#define ASPEX_COMPACT_VALUES_H

#if defined(__clang__)
/* The generated compact stop() always longjmps to the public API boundary.
 * Keep the analyzer's control flow consistent with that existing contract. */
__attribute__((analyzer_noreturn)) void stop(char*);
#endif

int compact_is_list(U*);
int compact_value_keyword(U*);
void compact_value_tensor_cell(U*);
void eval_compact_list(void);
void eval_compact_vector(void);
void eval_compact_matrix(void);
void eval_compact_tensor(void);
void eval_compact_length(void);
void eval_compact_item(void);
void eval_compact_append(void);
void eval_compact_concat(void);
void compact_float_list(void);
void compact_value_solver_arguments(void);
void compact_list_index(int);
void compact_list_set(int);
void compact_print_list(U*);
int compact_print_tensor(U*);
int compact_value_encoded(U*, unsigned);
int compact_value_replayable(U*, unsigned);
void compact_value_print(U*);
void compact_value_restore(void);
int eigen_session_importing(void);

#endif
