/* SPDX-License-Identifier: MIT */
#include "ax_mathui.h"
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
static struct axm_node nodes[80];
static struct axm_box boxes[80];
static uint8_t work[80];
static struct axm_tree tree;
static int32_t width, top, bottom;
static unsigned texts, lines;
static void text(void* ctx, int32_t x, int32_t y, const char* s, size_t n) {
  (void)ctx;
  (void)s;
  assert(x >= 0 && x + (int32_t)n * 6 <= width);
  assert(y - 7 >= top && y <= bottom);
  ++texts;
}
static void line(void* ctx, int32_t x, int32_t y, int32_t x2, int32_t y2) {
  (void)ctx;
  assert(x >= 0 && x < width && x2 >= 0 && x2 < width);
  assert(y >= top && y <= bottom && y2 >= top && y2 <= bottom);
  ++lines;
}
static void insert(const char* s) {
  while (*s)
    assert(axm_insert(&tree, *s++) == 0);
}
static void fill(unsigned child, const char* s) {
  assert(axm_select(&tree, nodes[tree.root].child[child], 0) == 0);
  insert(s);
}
static void check(const char* expected) {
  char out[512];
  assert(axm_serialize(&tree, out, sizeof(out)) == 0 && !strcmp(out, expected));
  assert(axm_layout(&tree, boxes, 80, work, sizeof(work), NULL, NULL) == 0);
  width = boxes[tree.root].width;
  top = -boxes[tree.root].ascent;
  bottom = boxes[tree.root].descent;
  struct axm_painter p = {NULL, text, line};
  assert(axm_render(&tree, boxes, 0, 0, &p) == 0);
}
static int huge(void* ctx, const char* s, size_t n, struct axm_box* b) {
  (void)ctx;
  (void)s;
  (void)n;
  b->width = INT_MAX;
  b->ascent = 7;
  return 0;
}
int main(void) {
  assert(axm_init(&tree, nodes, 80) == 0);
  insert("x");
  assert(axm_wrap(&tree, AXM_FRACTION) == 0);
  insert("2");
  check("((x)/(2))");
  uint16_t numerator = nodes[tree.root].child[0], denominator = nodes[tree.root].child[1];
  assert(axm_move(&tree, boxes, AXM_UP) == AXM_OK && tree.selected == numerator);
  assert(axm_move(&tree, boxes, AXM_DOWN) == AXM_OK && tree.selected == denominator);
  assert(axm_move(&tree, boxes, AXM_RIGHT) == AXM_OK && tree.selected == denominator);

  assert(axm_backspace(&tree) == 0);
  char out[512];
  assert(axm_serialize(&tree, out, sizeof(out)) == AXM_INVALID && out[0] == 0);
  insert("3");
  assert(axm_wrap(&tree, AXM_POWER) == 0);
  insert("2");
  check("((x)/(((3)^(2))))");
  assert(axm_init(&tree, nodes, 80) == 0);
  insert("x+1");
  assert(axm_wrap(&tree, AXM_ROOT) == 0);
  check("sqrt(x+1)");
  assert(axm_init(&tree, nodes, 80) == 0);
  insert("1");
  assert(axm_wrap(&tree, AXM_MATRIX2) == 0);
  fill(1, "2");
  fill(2, "3");
  fill(3, "4");
  check("((1,2),(3,4))");
  assert(axm_move(&tree, boxes, AXM_UP) == AXM_OK && tree.selected == nodes[tree.root].child[1]);
  assert(axm_move(&tree, boxes, AXM_LEFT) == AXM_OK && tree.cursor == 0);
  assert(axm_move(&tree, boxes, AXM_LEFT) == AXM_OK && tree.selected == nodes[tree.root].child[0]);
  assert(axm_move(&tree, boxes, AXM_DOWN) == AXM_OK && tree.selected == nodes[tree.root].child[2]);

  assert(axm_init(&tree, nodes, 80) == 0);
  insert("x^2");
  assert(axm_wrap(&tree, AXM_INTEGRAL) == 0);
  fill(1, "0");
  fill(2, "1");
  fill(3, "x");
  check("defint(x^2,x,0,1)");
  assert(axm_init(&tree, nodes, 80) == 0);
  insert("k^2");
  assert(axm_wrap(&tree, AXM_SUM) == 0);
  fill(1, "1");
  fill(2, "n");
  fill(3, "k");
  check("sum(k,1,n,k^2)");
  assert(axm_serialize(&tree, out, 3) == AXM_FULL && out[0] == 0);
  boxes[tree.root].x[0] = INT_MIN;
  struct axm_painter malformed = {NULL, text, line};
  assert(axm_render(&tree, boxes, 0, 0, &malformed) == AXM_RANGE);
  nodes[tree.root].child[0] = tree.root;
  assert(axm_layout(&tree, boxes, 80, work, sizeof(work), NULL, NULL) == AXM_INVALID);
  assert(axm_serialize(&tree, out, sizeof(out)) == AXM_INVALID);
  assert(axm_init(&tree, nodes, 1) == 0);
  insert("a");
  assert(axm_wrap(&tree, AXM_FRACTION) == AXM_FULL && tree.used == 1 &&
         !strcmp(nodes[0].text, "a"));
  assert(axm_layout(&tree, boxes, 80, work, sizeof(work), huge, NULL) == AXM_RANGE);
  assert(axm_init(&tree, nodes, 80) == 0);
  for (int i = 0; i < 31; ++i)
    assert(axm_insert(&tree, 'x') == 0);
  assert(axm_insert(&tree, 'x') == AXM_FULL);
  for (unsigned n = 0; n < 32; ++n)
    nodes[0].text[n] = 'x';
  assert(axm_layout(&tree, boxes, 80, work, sizeof(work), NULL, NULL) == AXM_INVALID);
  assert(axm_init(&tree, nodes, 80) == 0);
  tree.used = 71;
  for (unsigned i = 0; i < 70; ++i) {
    nodes[i].kind = AXM_ROOT;
    nodes[i].child[0] = (uint16_t)(i + 1);
  }
  nodes[70].kind = AXM_TEXT;
  strcpy(nodes[70].text, "x");
  assert(axm_layout(&tree, boxes, 80, work, sizeof(work), NULL, NULL) == AXM_INVALID);
  assert(axm_serialize(&tree, out, sizeof(out)) == AXM_INVALID);
  /* Every added structure must reject each missing child before geometry reads. */
  for (unsigned kind = AXM_GROUP; kind <= AXM_SYMBOL; ++kind) {
    unsigned count = axm_child_count((enum axm_kind)kind);
    if (!count || count > 4)
      continue;
    for (unsigned missing = 0; missing < count; ++missing) {
      assert(axm_init(&tree, nodes, 80) == 0);
      tree.used = (uint16_t)(count + 1);
      nodes[0].kind = (enum axm_kind)kind;
      for (unsigned child = 0; child < count; ++child) {
        nodes[0].child[child] = (uint16_t)(child + 1);
        nodes[child + 1] =
            (struct axm_node){AXM_TEXT, {AXM_NONE, AXM_NONE, AXM_NONE, AXM_NONE}, "1"};
      }
      nodes[0].child[missing] = AXM_NONE;
      assert(axm_layout(&tree, boxes, 80, work, sizeof(work), NULL, NULL) == AXM_INVALID);
    }
  }
  printf("{\"status\":\"passed\",\"structures\":6,\"text_draws\":%u,\"rule_"
         "draws\":%u,\"cycles_depth_capacity_range\":true}\n",
         texts, lines);
  return 0;
}
