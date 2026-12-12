/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef COMPACT_DISPLAY_H
#define COMPACT_DISPLAY_H
/* Private to the generated Eigenmath translation units. Each display borrows
 * immutable existing values but owns separate atom, integer and printer pools.
 * The dimensions are checked beside the upstream definitions in prepare.py. */
struct eigen_display_pools {
  U* atoms[100];
  U* free_atoms;
  int atom_blocks, free_count;
  unsigned collection_count;
  unsigned int* integers[32];
  int integer_total, integer_free;
  char* text;
  int text_capacity;
};
void eigen_display_atoms_suspend(eigen_display_pools*);
void eigen_display_atoms_resume(const eigen_display_pools*);
void eigen_display_integers_suspend(eigen_display_pools*);
void eigen_display_integers_resume(const eigen_display_pools*);
void eigen_display_text_suspend(eigen_display_pools*);
void eigen_display_text_resume(const eigen_display_pools*);
extern int eigen_display_active;
int eigen_display_pure(U*);
void eigen_display_finite(U*, unsigned);
#endif
