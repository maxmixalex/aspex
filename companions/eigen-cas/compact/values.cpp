/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "defs.h"

/* A private head distinguishes ordered values from calls and tensor tuples.
 * Its spelling starts with '#', so ordinary source cannot construct that head.
 * Existing CONS marking, comparison and rooting apply without a new atom ABI. */
int compact_is_list(U* value) {
  return car(value) == symbol(COMPACT_LIST_VALUE);
}

int compact_value_keyword(U* value) {
  return issymbol(value) && symnum(value) >= COMPACT_LIST && symnum(value) <= COMPACT_VALUE_LITERAL;
}

/* Explicit float() descends through list values just as through tensors.
 * The read-only display evaluator uses the same walker with its existing
 * binding/side-effect guard active; ordinary lookup of a list never walks it. */
void compact_float_list(void) {
  save();
  p1 = pop();
  int start = tos;
  push(symbol(COMPACT_LIST_VALUE));
  for (p1 = cdr(p1); iscons(p1); p1 = cdr(p1)) {
    push(car(p1));
    if (compact_is_list(car(p1)))
      compact_float_list();
    else {
      yyfloat();
      eval();
    }
  }
  list(tos - start);
  restore();
}

static U* unevaluated_vector(U* expression) {
  if (car(expression) != symbol(COMPACT_VECTOR))
    return expression;
  int count = length(expression) - 1;
  if (count < 1)
    stop((char*)"solve: variable and equation vectors must be nonempty");
  U* value = alloc_tensor(count);
  value->u.tensor->ndim = 1;
  value->u.tensor->dim[0] = count;
  for (int i = 0; i < count; ++i) {
    expression = cdr(expression);
    value->u.tensor->elem[i] = car(expression);
  }
  return value;
}

void compact_value_solver_arguments(void) {
  /* solve inspects equations and variable names before evaluation. Turning
   * an explicit vector into that same raw tensor must not run assignments or
   * replace a chosen unknown with its current binding. */
  save();
  p2 = unevaluated_vector(cadr(p1));
  p3 = unevaluated_vector(caddr(p1));
  push(car(p1));
  push(p2);
  push(p3);
  list(3);
  restore();
  p1 = pop();
}

static void arity(int count) {
  if (length(p1) != count + 1)
    stop((char*)"wrong number of container arguments");
}

void compact_value_tensor_cell(U* value) {
  if (compact_is_list(value) || isstr(value))
    stop((char*)"tensor cells must be scalar expressions; use list for nested values");
}

static void scalar(U* value) {
  compact_value_tensor_cell(value);
  if (istensor(value))
    stop((char*)"tensor cells must be scalar expressions; use list for nested values");
}

void eval_compact_list(void) {
  int start = tos;
  push(symbol(COMPACT_LIST_VALUE));
  for (p1 = cdr(p1); iscons(p1); p1 = cdr(p1)) {
    push(car(p1));
    eval();
  }
  list(tos - start);
}

void eval_compact_vector(void) {
  int start = tos;
  for (p1 = cdr(p1); iscons(p1); p1 = cdr(p1)) {
    push(car(p1));
    eval();
    scalar(stack[tos - 1]);
  }
  int count = tos - start;
  if (!count)
    stop((char*)"vector requires at least one cell");
  p2 = alloc_tensor(count);
  p2->u.tensor->ndim = 1;
  p2->u.tensor->dim[0] = count;
  for (int i = 0; i < count; ++i)
    p2->u.tensor->elem[i] = stack[start + i];
  tos = start;
  push(p2);
}

void eval_compact_matrix(void) {
  int start = tos, columns = 0;
  for (p1 = cdr(p1); iscons(p1); p1 = cdr(p1)) {
    push(car(p1));
    eval();
    U* row = stack[tos - 1];
    if (!istensor(row) || row->u.tensor->ndim != 1 || row->u.tensor->dim[0] < 1)
      stop((char*)"matrix requires nonempty vector rows");
    if (!columns)
      columns = row->u.tensor->dim[0];
    if (row->u.tensor->dim[0] != columns)
      stop((char*)"matrix rows must have equal length");
    for (int i = 0; i < columns; ++i)
      scalar(row->u.tensor->elem[i]);
  }
  int rows = tos - start;
  if (!rows)
    stop((char*)"matrix requires at least one row");
  p2 = alloc_tensor(eigen_product(rows, columns));
  p2->u.tensor->ndim = 2;
  p2->u.tensor->dim[0] = rows;
  p2->u.tensor->dim[1] = columns;
  for (int i = 0; i < rows; ++i)
    for (int j = 0; j < columns; ++j)
      p2->u.tensor->elem[i * columns + j] = stack[start + i]->u.tensor->elem[j];
  tos = start;
  push(p2);
}

void eval_compact_tensor(void) {
  arity(2);
  push(cadr(p1));
  eval();
  p2 = pop();
  push(caddr(p1));
  eval();
  p3 = pop();
  if (!istensor(p2) || p2->u.tensor->ndim != 1 || !istensor(p3) || p3->u.tensor->ndim != 1)
    stop((char*)"tensor expects a shape vector and a flat cell vector");
  int rank = p2->u.tensor->nelem, count = 1, dimensions[MAXDIM];
  if (rank < 1 || rank > MAXDIM)
    stop((char*)"tensor rank out of range");
  for (int i = 0; i < rank; ++i) {
    push(p2->u.tensor->elem[i]);
    int dimension = pop_integer();
    if (dimension < 1)
      stop((char*)"tensor dimensions must be positive integers");
    dimensions[i] = dimension;
    count = eigen_product(count, dimension);
  }
  if (count != p3->u.tensor->nelem)
    stop((char*)"tensor shape and cell count differ");
  p4 = alloc_tensor(count);
  p4->u.tensor->ndim = rank;
  for (int i = 0; i < rank; ++i)
    p4->u.tensor->dim[i] = dimensions[i];
  for (int i = 0; i < count; ++i) {
    scalar(p3->u.tensor->elem[i]);
    p4->u.tensor->elem[i] = p3->u.tensor->elem[i];
  }
  push(p4);
}

static U* list_at(U* value, U* index) {
  if (!compact_is_list(value))
    stop((char*)"item expects an ordered list");
  push(index);
  int position = pop_integer();
  int count = length(value) - 1;
  if (position < 1 || position > count)
    stop((char*)"list index out of range");
  while (position--)
    value = cdr(value);
  return car(value);
}

void eval_compact_length(void) {
  arity(1);
  push(cadr(p1));
  eval();
  p2 = pop();
  if (compact_is_list(p2))
    push_integer(length(p2) - 1);
  else if (istensor(p2) && p2->u.tensor->ndim == 1)
    push_integer(p2->u.tensor->nelem);
  else
    stop((char*)"length expects a list or vector; use dim for matrix axes");
}

void eval_compact_item(void) {
  arity(2);
  push(cadr(p1));
  eval();
  p2 = pop();
  push(caddr(p1));
  eval();
  p3 = pop();
  push(list_at(p2, p3));
}

void compact_list_index(int count) {
  if (count != 2)
    stop((char*)"list indexing requires exactly one index");
  U* value = list_at(stack[tos - count], stack[tos - 1]);
  tos -= count;
  push(value);
}

void compact_list_set(int count) {
  if (count != 3)
    stop((char*)"list assignment requires exactly one index");
  int start = tos - count;
  /* Validate before constructing any replacement; original list stays rooted. */
  (void)list_at(stack[start + 1], stack[start + 2]);
  push(stack[start + 2]);
  int selected = pop_integer(), index = 1;
  push(symbol(COMPACT_LIST_VALUE));
  for (U* item = cdr(stack[start + 1]); iscons(item); item = cdr(item), ++index)
    push(index == selected ? stack[start] : car(item));
  list(tos - start - count);
  U* result = pop();
  tos = start;
  push(result);
}

void eval_compact_append(void) {
  arity(2);
  push(cadr(p1));
  eval();
  p2 = pop();
  if (!compact_is_list(p2))
    stop((char*)"append expects an ordered list");
  push(caddr(p1));
  eval();
  p3 = pop();
  int start = tos;
  push(symbol(COMPACT_LIST_VALUE));
  for (U* item = cdr(p2); iscons(item); item = cdr(item))
    push(car(item));
  push(p3);
  list(tos - start);
}

void eval_compact_concat(void) {
  int start = tos;
  push(symbol(COMPACT_LIST_VALUE));
  for (p1 = cdr(p1); iscons(p1); p1 = cdr(p1)) {
    push(car(p1));
    eval();
    p2 = pop();
    if (!compact_is_list(p2))
      stop((char*)"concat expects ordered lists");
    for (U* item = cdr(p2); iscons(item); item = cdr(item))
      push(car(item));
  }
  list(tos - start);
}

static void print_cell(U* value) {
  if (isstr(value)) {
    if (strpbrk(value->u.str, "\"\r\n")) {
      compact_value_print(value);
      return;
    }
    print_char('"');
    print_str(value->u.str);
    print_char('"');
  } else
    print_expr(value);
}

void compact_print_list(U* value) {
  print_str((char*)"list(");
  value = cdr(value);
  while (iscons(value)) {
    print_cell(car(value));
    value = cdr(value);
    if (iscons(value))
      print_char(',');
  }
  print_char(')');
}

int compact_print_tensor(U* value) {
  T* tensor = value->u.tensor;
  int explicit_shape = 0;
  for (int i = 0; i < tensor->ndim; ++i)
    explicit_shape |= tensor->dim[i] < 2;
  if (!explicit_shape)
    return 0;
  if (tensor->ndim == 1)
    print_str((char*)"vector(");
  else if (tensor->ndim == 2)
    print_str((char*)"matrix(");
  else {
    print_str((char*)"tensor(vector(");
    for (int i = 0; i < tensor->ndim; ++i) {
      if (i)
        print_char(',');
      char digits[10];
      unsigned number = (unsigned)tensor->dim[i], used = 0;
      do {
        digits[used++] = (char)('0' + number % 10u);
        number /= 10u;
      } while (number);
      while (used)
        print_char(digits[--used]);
    }
    print_str((char*)"),vector(");
  }
  for (int i = 0; i < tensor->nelem; ++i) {
    if (i)
      print_char(',');
    if (tensor->ndim == 2 && i % tensor->dim[1] == 0)
      print_str((char*)"vector(");
    print_cell(tensor->elem[i]);
    if (tensor->ndim == 2 && (i + 1) % tensor->dim[1] == 0)
      print_char(')');
  }
  print_char(')');
  if (tensor->ndim > 2)
    print_char(')');
  return 1;
}
