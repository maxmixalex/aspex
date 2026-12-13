/* SPDX-License-Identifier: MIT */
#include "ax_mathedit.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct memory {
  unsigned calls, fail, live;
  size_t bytes, peak;
};
struct block {
  size_t bytes;
};
static void* take(void* c, size_t n) {
  struct memory* m = c;
  if (++m->calls == m->fail)
    return NULL;
  struct block* b = malloc(sizeof(*b) + n);
  if (!b)
    return NULL;
  b->bytes = n;
  ++m->live;
  m->bytes += n;
  if (m->bytes > m->peak)
    m->peak = m->bytes;
  return b + 1;
}
static void drop(void* c, void* p) {
  struct memory* m = c;
  struct block* b = (struct block*)p - 1;
  assert(m->live && m->bytes >= b->bytes);
  --m->live;
  m->bytes -= b->bytes;
  free(b);
}
static struct memory mem;
static struct axme_allocator allocator = {&mem, take, drop};
static struct axme_editor editor;
static char output[16384];
static int32_t width, top, bottom;
static unsigned texts, lines;
static void text(void* c, int32_t x, int32_t y, const char* s, size_t n) {
  (void)c;
  assert(s && n);
  assert(x >= 0 && x + (int32_t)n * 6 <= width && y - 7 >= top && y <= bottom);
  ++texts;
}
static void line(void* c, int32_t x, int32_t y, int32_t xx, int32_t yy) {
  (void)c;
  assert(x >= 0 && xx >= 0 && x < width && xx < width && y >= top && yy >= top && y <= bottom &&
         yy <= bottom);
  ++lines;
}
static void render(void) {
  assert(axme_layout(&editor) == 0);
  struct axm_box* b = &editor.boxes[editor.tree.root];
  width = b->width;
  top = -b->ascent;
  bottom = b->descent;
  struct axm_painter p = {NULL, text, line};
  assert(axme_render(&editor, 0, 0, &p) == 0);
}
static void source(const char* expected) {
  assert(axme_export(&editor, AXME_SOURCE, output, sizeof(output), NULL) == 0);
  assert(!strcmp(output, expected));
}
static void load(const char* s) {
  assert(axme_load(&editor, s, strlen(s), AXD_PARSE_SPACED_PRODUCTS) >= 0);
  source(s);
  render();
}
int main(void) {
  assert(axme_init(&editor, &allocator, 8, 512) == 0);
  const char* samples[] = {"(x^2+1)/(sqrt(3)+2)",
                           "abs(x/2)",
                           "d(x^3,x)",
                           "d(x^3,x,2)",
                           "product(k^2,k,1,9)",
                           "limit(sin(x)/x,x,0)",
                           "x=1",
                           "system(eq(x+y,3),eq(x-y,1))",
                           "list(1)",
                           "vector(1)",
                           "((1/2,x^2,3),(4,5,6))",
                           "integral(sin(x),x)",
                           "defint(x^2,x,0,1)",
                           "complex(1,2)",
                           "A[1,2]",
                           "root(x,3)",
                           "constant(i)",
                           "constant(ans)",
                           "sum(x+1,x,1,n)",
                           "sum(d(x+1,x,2),x,1/2,root(n,2))",
                           "d(product(x+1,x,1,n),theta,root(n,2))",
                           "limit(x,x,1/(n+1),root(n,2))",
                           "d(x+1,x,2)",
                           "complex(1,x+2)",
                           "d(sqrt(theta)/(x^2+1),x,3)",
                           "sum((1/(k+1))^(n^2),k,1,10)",
                           "product(sqrt((k+1)/(k+2)),k,1,n)",
                           "defint(1/(x^2+1),x,-constant(infinity),constant(infinity))",
                           "limit((sin(theta)/theta)^2,theta,0,+1)",
                           "A[(n+1)^2]",
                           "abs(((1/(x+1),sqrt(theta)),(x^(1/(n+1)),root(2,n))))",
                           "symbol(theta)",
                           "pi+theta",
                           "x^-2",
                           "f(x,sqrt(2))"};
  for (unsigned i = 0; i < sizeof(samples) / sizeof(*samples); ++i) {
    load(samples[i]);
    assert(axme_export(&editor, AXME_NEUTRAL, output, sizeof(output), NULL) == 0);
    char again[16384];
    size_t bytes = strlen(output) + 1;
    assert(bytes <= sizeof(again));
    for (size_t j = 0; j < bytes; ++j)
      again[j] = output[j];
    assert(axme_load(&editor, again, strlen(again), 0) >= 0);
    render();
  }
  /* Source spans follow displayed nodes through conversion, edits and undo. */
  load("( x + 1 ) / sqrt( 3 )");
  uint16_t original_root = editor.tree.root;
  uint16_t numerator = axme_navigate(&editor, original_root, AXD_FIRST_CHILD);
  uint16_t denominator = axme_navigate(&editor, numerator, AXD_NEXT);
  assert(axme_navigate(&editor, denominator, AXD_PREVIOUS) == numerator);
  assert(axme_navigate(&editor, numerator, AXD_PARENT) == original_root);
  assert(axme_extract(&editor, numerator, output, sizeof(output)) == 0 &&
         !strcmp(output, "( x + 1 )"));
  assert(axme_extract(&editor, denominator, output, sizeof(output)) == 0 &&
         !strcmp(output, "sqrt( 3 )"));
  for (size_t j = 0; j < sizeof("guard"); ++j)
    output[j] = "guard"[j];
  assert(axme_extract(&editor, numerator, output, 3) == AXM_FULL && !strcmp(output, "guard"));
  assert(axme_insert(&editor, "4", 1) == 0 && editor.source_spans == NULL);
  assert(axme_undo(&editor) == 0);
  assert(axme_extract(&editor, numerator, output, sizeof(output)) == 0 &&
         !strcmp(output, "( x + 1 )"));
  load("12345678901234567890123456789012345678901234567890+(1/2)");
  uint16_t whole = editor.tree.root;
  uint16_t logical_left = axme_navigate(&editor, whole, AXD_FIRST_CHILD);
  uint16_t logical_right = axme_navigate(&editor, logical_left, AXD_NEXT);
  assert(axme_navigate(&editor, logical_left, AXD_FIRST_CHILD) == logical_left);
  assert(axme_extract(&editor, logical_left, output, sizeof(output)) == 0 &&
         !strcmp(output, "12345678901234567890123456789012345678901234567890"));
  assert(axme_extract(&editor, logical_right, output, sizeof(output)) == 0 &&
         !strcmp(output, "(1/2)"));
  assert(axme_navigate(&editor, logical_right, AXD_PREVIOUS) == logical_left);
  assert(axme_navigate(&editor, logical_right, AXD_PARENT) == whole);
  assert(axme_insert(&editor, "3", 1) == 0 && axme_undo(&editor) == 0);
  assert(axme_navigate(&editor, logical_left, AXD_NEXT) == logical_right);
  assert(axme_extract(&editor, logical_right, output, sizeof(output)) == 0 &&
         !strcmp(output, "(1/2)"));
  /* Source extraction retains memmove semantics inside the owned source buffer. */
  load("123456+(x+1)");
  uint16_t overlap_node = axme_navigate(&editor, editor.tree.root, AXD_FIRST_CHILD);
  assert(axme_extract(&editor, overlap_node, editor.source + 1, editor.source_length) == 0);
  assert(!strcmp(editor.source + 1, "123456"));
  load("sqrt(x+123)");
  overlap_node = axme_navigate(&editor, editor.tree.root, AXD_FIRST_CHILD);
  assert(axme_extract(&editor, overlap_node, editor.source + 4, editor.source_length - 3) == 0);
  assert(!strcmp(editor.source + 4, "x+123"));
  /* Nested typography remains structural, without a fixed sample depth. */
  char nested[512] = "theta";
  for (unsigned i = 0; i < 24; ++i) {
    size_t count = strlen(nested);
    assert(count + 7 < sizeof(nested));
    for (size_t j = count; j; --j)
      nested[j + 4] = nested[j - 1];
    for (unsigned j = 0; j < 5; ++j)
      nested[j] = "sqrt("[j];
    nested[count + 5] = ')';
    nested[count + 6] = 0;
    load(nested);
    assert(!editor.fallback && editor.tree.nodes[editor.tree.root].kind == AXM_ROOT);
  }
  load("x^(y^(z^(n^2)))");
  assert(!editor.fallback);
  render();
  load("((1,222),(10000,2))");
  int32_t centers[4] = {0};
  unsigned ci = 0;
  for (unsigned i = 0; i < editor.tree.used; ++i)
    if (editor.tree.nodes[i].kind == AXM_TEXT) {
      int32_t x, y;
      assert(axm_position(&editor.tree, editor.boxes, (uint16_t)i, &x, &y) == 0);
      centers[ci++] = x + editor.boxes[i].width / 2;
    }
  assert(ci == 4 && centers[0] == centers[2] && centers[1] == centers[3]);
  load("x^2");
  assert(editor.boxes[editor.tree.nodes[editor.tree.root].child[1]].width == 4 &&
         editor.boxes[editor.tree.nodes[editor.tree.root].child[1]].ascent == 5);
  render();
  int32_t script_x, script_y, expected_x, expected_y;
  assert(axm_position(&editor.tree, editor.boxes, editor.tree.selected, &expected_x, &expected_y) ==
         0);
  assert(axme_cursor_position(&editor, &script_x, &script_y) == 0 && script_x == expected_x + 4 &&
         script_y == expected_y);
  load("x+y");
  assert(axme_select_node(&editor, editor.tree.root) == 0);
  assert(axme_power(&editor, "2") == 0);
  render();
  assert(editor.boxes[editor.tree.root].x[0] == 6);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x+y)^(2))"));
  load("x/2");
  assert(axme_move(&editor, AXM_RIGHT) == 0);
  assert(axme_insert(&editor, "3", 1) == 0);
  render();
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)/(2))*3"));
  assert(axme_wrap(&editor, AXM_ROOT) == 0);
  render();
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)/(2))*sqrt(3)"));
  load("x");
  axme_history_limit(&editor, 1);
  assert(axme_power(&editor, "2") == 0 && editor.boundary_node == editor.tree.root);
  assert(axme_undo(&editor) == 0);
  source("x");
  assert(axme_redo(&editor) == 0);
  assert(axme_insert(&editor, "+1", 2) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)^(2))+1"));
  axme_history_limit(&editor, 4);
  load("solve(eq(x^2,1),x)");
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "solve(((((x)^(2)))-(1)),x)"));
  load("solve(system(eq(x+y,3),eq(x-y,1)),vector(x,y))");
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "solve((((x+y)-(3)),((x-y)-(1))),(x,y))"));
  load("limit(x,x,0)");
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "limit(x,x,0,0)"));
  source("limit(x,x,0)");
  load("limit(x,x,infty,-1)");
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "limit(x,x,infty,-1)"));
  load("infty");
  assert(editor.tree.nodes[editor.tree.root].kind == AXM_CONSTANT);
  assert(axme_export(&editor, AXME_NEUTRAL, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "constant(infinity)"));
  load("minfty");
  assert(width == 12);
  assert(axme_extract(&editor, editor.tree.root, output, sizeof(output)) == 0 &&
         !strcmp(output, "minfty"));
  assert(axme_navigate(&editor, editor.tree.root, AXD_FIRST_CHILD) == editor.tree.root);
  assert(axme_export(&editor, AXME_NEUTRAL, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "-constant(infinity)"));
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "-infty"));
  assert(axme_move(&editor, AXM_RIGHT) == 0 && axme_insert(&editor, "+1", 2) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "-infty+1"));
  assert(axme_undo(&editor) == 0);
  source("minfty");
  load("infinity");
  assert(editor.tree.nodes[editor.tree.root].kind == AXM_TEXT);
  load("list(1)");
  for (size_t j = 0; j < sizeof("unchanged"); ++j)
    output[j] = "unchanged"[j];
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == AXM_UNSUPPORTED &&
         !strcmp(output, "unchanged"));
  load("x");
  assert(axme_constant(&editor, "i") == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "sqrt(-1)"));
  render();
  assert(axme_insert(&editor, "2", 1) == 0);
  source("2");
  assert(axme_undo(&editor) == 0);
  assert(axme_backspace(&editor) == 0);
  assert(axme_insert(&editor, "3", 1) == 0);
  source("3");
  load("x");
  assert(axme_symbol(&editor, "theta") == 0);
  assert(editor.tree.cursor == 1);
  render();
  assert(width == 6);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "theta"));
  assert(axme_backspace(&editor) == 0);
  assert(axme_constant(&editor, "infinity") == 0);
  render();
  assert(width == 6);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "infty"));
  load("x");
  assert(axme_constant(&editor, "ans") == 0);
  render();
  assert(width == 18);
  assert(axme_export(&editor, AXME_NEUTRAL, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "constant(ans)"));
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "last"));
  load("1+");
  assert(axme_insert_constant(&editor, "ans") == 0);
  render();
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "1+last"));
  assert(axme_insert(&editor, "+2", 2) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "1+last+2"));
  assert(axme_undo(&editor) == 0 && axme_undo(&editor) == 0);
  source("1+");
  load("23");
  assert(axm_select(&editor.tree, editor.tree.root, 1) == 0);
  assert(axme_insert_symbol(&editor, "theta") == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "2*theta*3"));
  assert(axme_insert_constant(&editor, "ans") == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "2*theta*last*3"));
  load("list(1)");
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == AXM_UNSUPPORTED);
  load("x=1");
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == AXM_UNSUPPORTED);
  load("opaque{preserve-me}");
  assert(editor.fallback);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "opaque{preserve-me}"));
  char number[376];
  for (unsigned i = 0; i < 375; ++i)
    number[i] = (char)('0' + i % 10);
  number[375] = 0;
  load(number);
  assert(editor.tree.used > 10);
  assert(!editor.fallback);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, number));
  assert(axme_insert(&editor, "9", 1) == 0);
  assert(axme_undo(&editor) == 0);
  source(number);
  assert(axme_redo(&editor) == 0);
  assert(axme_backspace(&editor) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, number));
  assert(axme_scroll(&editor, 240, 38) == 0 && editor.scroll_x > 0);
  load("abcdef");
  assert(axme_select_range(&editor, editor.tree.root, 1, 4) == 0);
  assert(axme_wrap(&editor, AXM_ABS) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "a*abs(bcd)*ef"));
  assert(axme_undo(&editor) == 0);
  source("abcdef");
  assert(axme_insert(&editor, "X", 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "aXef"));
  /* Node names/exponents stop exactly at the 31-byte payload boundary. */
  char boundary_name[33];
  for (unsigned i = 0; i < 31; ++i)
    boundary_name[i] = 'a';
  boundary_name[31] = 0;
  load("x");
  assert(axme_function(&editor, boundary_name, 1) == 0);
  assert(axme_undo(&editor) == 0);
  source("x");
  boundary_name[31] = 'a';
  boundary_name[32] = 0;
  assert(axme_function(&editor, boundary_name, 1) == AXM_INVALID);
  assert(axme_power(&editor, boundary_name) == AXM_INVALID);
  assert(axme_wrap(&editor, (enum axm_kind)UINT32_MAX) == AXM_INVALID);
  source("x");
  load("x/2");
  assert(axme_select_node(&editor, editor.tree.root) == 0);
  assert(axme_function(&editor, "f", 3) == 0);
  assert(axme_insert(&editor, "3", 1) == 0);
  assert(axme_move(&editor, AXM_RIGHT) == 0);
  assert(axme_insert(&editor, "4", 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "f(((x)/(2)),3,4)"));
  assert(axme_undo(&editor) == 0);
  assert(axme_undo(&editor) == 0);
  assert(axme_undo(&editor) == 0);
  source("x/2");
  load("x/2");
  assert(axme_select_node(&editor, editor.tree.root) == 0);
  assert(axme_wrap(&editor, AXM_POWER) == 0);
  assert(axme_insert(&editor, "3", 1) == 0);
  render();
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((((x)/(2)))^(3))"));
  assert(axme_select_node(&editor, editor.tree.root) == 0);
  assert(axme_delete(&editor) == 0);
  assert(axme_insert(&editor, "7", 1) == 0);
  source("7");
  assert(axme_undo(&editor) == 0);
  assert(axme_undo(&editor) == 0);
  render();
  load("x");
  assert(axme_container(&editor, AXM_MATRIX, 3, 4) == 0);
  render();
  assert(editor.tree.used >= 12);
  char checkpoint[8192];
  size_t checkpoint_bytes;
  assert(axme_checkpoint_export(&editor, checkpoint, sizeof(checkpoint), &checkpoint_bytes) == 0);
  for (size_t short_capacity = 0; short_capacity < checkpoint_bytes; ++short_capacity) {
    char guarded[8192];
    for (size_t i = 0; i < sizeof(guarded); ++i)
      guarded[i] = '!';
    assert(axme_checkpoint_export(&editor, guarded, short_capacity, NULL) == AXM_FULL);
    for (size_t i = 0; i < sizeof(guarded); ++i)
      assert(guarded[i] == '!');
  }
  assert(axme_checkpoint_import(&editor, checkpoint, checkpoint_bytes - 1) == 0);
  render();
  assert(axme_insert(&editor, "9", 1) == 0);
  assert(axme_undo(&editor) == 0);
  char checkpoint_again[8192];
  assert(axme_checkpoint_export(&editor, checkpoint_again, sizeof(checkpoint_again), NULL) == 0 &&
         !strcmp(checkpoint, checkpoint_again));
  load("x");
  assert(axme_wrap(&editor, AXM_FRACTION) == 0);
  assert(axme_checkpoint_export(&editor, checkpoint, sizeof(checkpoint), &checkpoint_bytes) == 0);
  assert(axme_load(&editor, "replacement", 11, 0) == 0);
  assert(axme_checkpoint_import(&editor, checkpoint, checkpoint_bytes - 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == AXM_INVALID);
  assert(axme_insert(&editor, "2", 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)/(2))"));
  for (size_t cut = 0; cut < checkpoint_bytes - 1; ++cut) {
    assert(axme_checkpoint_import(&editor, checkpoint, cut) != 0);
    assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
           !strcmp(output, "((x)/(2))"));
  }
  load("");
  assert(axme_insert(&editor, "1", 1) == 0);
  assert(axme_wrap(&editor, AXM_FRACTION) == 0);
  assert(axme_insert(&editor, "3", 1) == 0);
  assert(axme_move(&editor, AXM_RIGHT) == 0);
  assert(axme_insert(&editor, "+1", 2) == 0);
  assert(axme_wrap(&editor, AXM_FRACTION) == 0);
  assert(axme_insert(&editor, "6", 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((1)/(3))+((1)/(6))"));
  load("");
  assert(axme_insert(&editor, "3+4", 3) == 0);
  assert(axme_wrap(&editor, AXM_POWER) == 0);
  assert(axme_insert(&editor, "2", 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "3+((4)^(2))"));
  load("");
  assert(axme_insert(&editor, "2*sin(x+1)", 10) == 0);
  assert(axme_function(&editor, "abs", 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "2*abs(sin(x+1))"));
  load("");
  assert(axme_insert(&editor, "1e-10", 5) == 0);
  assert(axme_wrap(&editor, AXM_POWER) == 0);
  assert(axme_insert(&editor, "2", 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((1e-10)^(2))"));
  load(number);
  assert(axme_wrap(&editor, AXM_FRACTION) == 0);
  assert(axme_insert(&editor, "2", 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0);
  assert(!memcmp(output + 2, number, 375) && !strcmp(output + 377, ")/(2))"));
  load("x/2");
  unsigned edge_used = editor.tree.used;
  assert(axme_move(&editor, AXM_RIGHT) == 0 && editor.boundary_node == editor.tree.root &&
         editor.tree.used == edge_used);
  int32_t caret_x, caret_y;
  assert(axme_cursor_position(&editor, &caret_x, &caret_y) == 0 &&
         caret_x == editor.boxes[editor.tree.root].width && caret_y == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)/(2))"));
  assert(axme_move(&editor, AXM_LEFT) == 0 && editor.boundary_node == AXM_NONE);
  assert(axme_move(&editor, AXM_RIGHT) == 0 && editor.boundary_node != AXM_NONE);
  assert(axme_checkpoint_export(&editor, checkpoint, sizeof(checkpoint), &checkpoint_bytes) == 0);
  assert(axme_insert(&editor, "+3", 2) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)/(2))+3"));
  assert(axme_undo(&editor) == 0 && editor.boundary_node != AXM_NONE);
  source("x/2");
  assert(axme_checkpoint_import(&editor, checkpoint, checkpoint_bytes - 1) == 0 &&
         editor.boundary_node == editor.tree.root);
  assert(axme_insert(&editor, "+4", 2) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)/(2))+4"));
  load("x/2");
  assert(axm_select(&editor.tree, editor.tree.nodes[editor.tree.root].child[0], 0) == 0);
  assert(axme_move(&editor, AXM_LEFT) == 0 && editor.boundary_node == editor.tree.root &&
         !editor.boundary_after);
  assert(axme_insert(&editor, "1+", 2) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "1+((x)/(2))"));
  const char* old_checkpoint = "AXME1:0,1,65535,65535,0,0,0;ABx";
  assert(axme_checkpoint_import(&editor, old_checkpoint, strlen(old_checkpoint)) == 0);
  source("x");
  /* Dialect selection is explicit even when all four arguments are symbols.
   * Nested aggregates normalize once, retain source spans, and survive edits. */
  const char* eigen_sum = "sum(k,a,b,product(j,c,d,k+j))";
  assert(axme_load(&editor, eigen_sum, strlen(eigen_sum), AXD_PARSE_EIGENMATH) == 0);
  source(eigen_sum);
  assert(axme_export(&editor, AXME_NEUTRAL, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "sum(product(k+j,j,c,d),k,a,b)"));
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, eigen_sum));
  /* The optional companion dialect retains shape instead of using grouped
   * scalars. Generic Eigenmath remains conservative and unchanged. */
  const char* retained[] = {"vector(1)", "matrix(vector(1))", "matrix(vector(1,2))",
                            "matrix(vector(1),vector(2))", "list(1,vector(2),\"label\")"};
  for (unsigned i = 0; i < sizeof(retained) / sizeof(*retained); ++i) {
    assert(axme_load(&editor, retained[i], strlen(retained[i]), 0) == AXM_OK);
    render();
    assert(axme_export(&editor, AXME_ASPEX_EIGENMATH, output, sizeof(output), NULL) == AXM_OK &&
           !strcmp(output, retained[i]));
    assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == AXM_UNSUPPORTED);
  }
  load("sum(constant(e)+constant(i),k,1,3)");
  assert(axme_export(&editor, AXME_ASPEX_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "sum(k,1,3,exp(1)+sqrt(-1))"));
  load("eq(x,2)");
  axme_history_limit(&editor, 1);
  uint16_t equation_cursor = editor.tree.selected;
  assert(axme_solve(&editor) == AXM_OK && editor.tree.nodes[editor.tree.selected].text[0] == 0);
  assert(axme_export(&editor, AXME_ASPEX_EIGENMATH, output, sizeof(output), NULL) == AXM_INVALID);
  assert(axme_undo(&editor) == AXM_OK && editor.tree.selected == equation_cursor);
  source("eq(x,2)");
  assert(axme_redo(&editor) == AXM_OK && axme_insert(&editor, "x", 1) == AXM_OK);
  assert(axme_export(&editor, AXME_ASPEX_EIGENMATH, output, sizeof(output), NULL) == AXM_OK &&
         !strcmp(output, "solve(((x)-(2)),x)"));
  load("system(eq(x,2))");
  assert(axme_solve(&editor) == AXM_OK && axme_insert(&editor, "x", 1) == AXM_OK);
  assert(axme_export(&editor, AXME_ASPEX_EIGENMATH, output, sizeof(output), NULL) == AXM_OK &&
         !strcmp(output, "solve(vector(((x)-(2))),vector(x))"));
  load("system(eq(x+y,3),eq(x-y,1))");
  assert(axme_solve(&editor) == AXM_OK);
  assert(axme_checkpoint_export(&editor, checkpoint, sizeof(checkpoint), &checkpoint_bytes) == 0);
  load("temporary");
  assert(axme_checkpoint_import(&editor, checkpoint, checkpoint_bytes - 1) == 0);
  assert(axme_insert(&editor, "x", 1) == AXM_OK && axme_move(&editor, AXM_RIGHT) == AXM_OK &&
         axme_insert(&editor, "y", 1) == AXM_OK);
  assert(axme_export(&editor, AXME_ASPEX_EIGENMATH, output, sizeof(output), NULL) == AXM_OK &&
         !strcmp(output, "solve(vector(((x+y)-(3)),((x-y)-(1))),vector(x,y))"));
  for (unsigned fail = 1; fail < 24; ++fail) {
    load("system(eq(x+y,3),eq(x-y,1))");
    mem.fail = mem.calls + fail;
    int rc = axme_solve(&editor);
    mem.fail = 0;
    if (!rc)
      assert(axme_undo(&editor) == AXM_OK);
    source("system(eq(x+y,3),eq(x-y,1))");
    render();
  }
  axme_history_limit(&editor, 4);
  /* Continue the original source-span/dialect checks from their prior input. */
  assert(axme_load(&editor, eigen_sum, strlen(eigen_sum), AXD_PARSE_EIGENMATH) == 0);
  uint16_t body = editor.tree.nodes[editor.tree.root].child[0];
  assert(axme_extract(&editor, body, output, sizeof(output)) == 0 &&
         !strcmp(output, "product(j,c,d,k+j)"));
  assert(axme_select_node(&editor, editor.tree.nodes[editor.tree.root].child[1]) == 0);
  assert(axme_insert(&editor, "1", 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "sum(k,1,b,product(j,c,d,k+j))"));
  assert(axme_undo(&editor) == 0);
  source(eigen_sum);
  load("sum(product(k+j,j,c,d),k,a,b)");
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, eigen_sum));
  /* Allocation failure at every point of an edit must preserve content and
   * history. Failures include growth, snapshots, compaction, and undo copies. */
  for (unsigned fail = 1; fail < 20; ++fail) {
    load("1234567890123456789012345678901");
    unsigned oldcalls = mem.calls;
    mem.fail = oldcalls + fail;
    int rc = axme_insert(&editor, "23", 2);
    mem.fail = 0;
    if (rc) {
      source("1234567890123456789012345678901");
      render();
    } else {
      assert(axme_undo(&editor) == 0);
      source("1234567890123456789012345678901");
    }
  }
  for (unsigned fail = 1; fail < 18; ++fail) {
    load("old");
    mem.fail = mem.calls + fail;
    int rc = axme_load(&editor, "((1,2),(3,4))", 13, 0);
    mem.fail = 0;
    if (rc < 0)
      source("old");
    else
      source("((1,2),(3,4))");
  }
  load("");
  axme_history_limit(&editor, 2);
  for (unsigned i = 0; i < 4096; ++i)
    assert(axme_insert(&editor, "7", 1) == 0);
  size_t required = 0;
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), &required) == 0 &&
         required == 4097);
  for (unsigned i = 0; i < 4096; ++i)
    assert(output[i] == '7');
  render();
  assert(axme_checkpoint_export(&editor, checkpoint, sizeof(checkpoint), &checkpoint_bytes) == 0 &&
         checkpoint_bytes < 8192);
  assert(axme_checkpoint_import(&editor, checkpoint, checkpoint_bytes - 1) == 0);
  assert(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         strlen(output) == 4096);
  assert(axme_scroll(&editor, 240, 38) == 0 && editor.scroll_x > 23000);
  axme_destroy(&editor);
  assert(!mem.live && !mem.bytes);
  printf("{\"status\":\"passed\",\"text_draws\":%u,\"lines\":%u,\"peak_bytes\":%zu,\"allocation_"
         "failure_atomic\":true,\"undo_redo\":true,\"long_digits\":375}\n",
         texts, lines, mem.peak);
  return 0;
}
