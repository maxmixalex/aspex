/* SPDX-License-Identifier: MIT */
#include "ax_mathdoc.h"
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>

static struct axd_document document;
static struct axd_node nodes[AXD_MAX_NODES];
static struct axd_box boxes[AXD_MAX_NODES];
static unsigned char workspace[AXD_MAX_NODES];
static unsigned checks, drawings;
static int32_t width, top, bottom;
static void point(int32_t x, int32_t y) {
  assert(x >= 0 && x <= width && y >= top && y <= bottom);
  ++checks;
}
static void text(void* ctx, int32_t x, int32_t baseline, const char* s, size_t n) {
  (void)ctx;
  assert(s && n);
  point(x, baseline - 7);
  point(x + (int32_t)n * 6, baseline);
  ++drawings;
}
static void line(void* ctx, int32_t x, int32_t y, int32_t x2, int32_t y2) {
  (void)ctx;
  point(x, y);
  point(x2, y2);
  ++drawings;
}
static void verify_mode(const char* source, unsigned flags) {
  assert(axd_parse_ex(&document, source, strlen(source), nodes, AXD_MAX_NODES, flags) == AXD_OK);
  assert(axd_layout(&document, boxes, AXD_MAX_NODES, workspace, sizeof(workspace)) == AXD_OK);
  struct axd_box* b = &boxes[document.root];
  width = b->width;
  top = -b->ascent;
  bottom = b->descent;
  struct axd_painter painter = {NULL, text, line};
  assert(axd_render(&document, boxes, 0, 0, &painter) == AXD_OK);
  for (uint16_t id = 0; id < document.used; ++id) {
    int32_t x, y;
    assert(axd_position(&document, boxes, id, &x, &y) == AXD_OK);
    assert(x >= 0 && x + boxes[id].width <= width && y - boxes[id].ascent >= top &&
           y + boxes[id].descent <= bottom);
    char extracted[AXD_MAX_SOURCE + 1];
    assert(axd_extract(&document, id, extracted, sizeof(extracted)) == AXD_OK);
    assert(strlen(extracted) == (size_t)(nodes[id].end - nodes[id].begin));
    assert(!memcmp(extracted, source + nodes[id].begin, strlen(extracted)));
    if (id != document.root) {
      uint16_t parent = axd_navigate(&document, id, AXD_PARENT);
      assert(parent == nodes[id].parent);
    }
    ++checks;
  }
  assert(axd_render(&document, boxes, INT32_MAX, 0, &painter) == AXD_RANGE);
}
static void verify(const char* source) {
  verify_mode(source, 0);
}
int main(void) {
  const char* printed[] = {"1/3 x^3",
                           "1+4 x+6 x^2+4 x^3+x^4",
                           "(-1+x) (1+x) (1+x^2)",
                           "2 x sin(x)+x^2 cos(x)",
                           "-1/2 (-1)^(1/2)",
                           "((1/2 x,2 y),(sqrt(3) z,4))",
                           "x (y+1)",
                           "1.25e-10 x"};
  for (unsigned i = 0; i < sizeof(printed) / sizeof(printed[0]); ++i)
    verify_mode(printed[i], AXD_PARSE_SPACED_PRODUCTS);
  verify_mode("x (y+1)", AXD_PARSE_SPACED_PRODUCTS);
  assert(nodes[document.root].kind == AXD_INFIX && nodes[document.root].token == '*');
  verify_mode("x(y+1)", AXD_PARSE_SPACED_PRODUCTS);
  assert(nodes[document.root].kind == AXD_CALL);
  verify("x (y+1)");
  assert(nodes[document.root].kind == AXD_CALL); /* Original grammar is unchanged. */
  verify_mode("sum(k,1,4,k^2)", AXD_PARSE_EIGENMATH);
  uint16_t sum_name = nodes[document.root].first;
  uint16_t sum_body = nodes[sum_name].next;
  char sum_source[16];
  assert(axd_extract(&document, sum_body, sum_source, sizeof(sum_source)) == AXD_OK &&
         !strcmp(sum_source, "k^2"));
  verify_mode("sum(k,1,4,product(j,1,2,k+j))", AXD_PARSE_EIGENMATH);
  assert(axd_parse(&document, "1/3 x^3", 7, nodes, AXD_MAX_NODES) == AXD_SYNTAX);
  assert(axd_parse_ex(&document, "2x", 2, nodes, AXD_MAX_NODES, AXD_PARSE_SPACED_PRODUCTS) ==
         AXD_SYNTAX);
  assert(axd_parse_ex(&document, "1", 1, nodes, AXD_MAX_NODES, 2u) == AXD_INVALID &&
         document.root == AXD_NONE && !document.used);
  const char* samples[] = {"1/2",
                           "x^2+2*x+1",
                           "(x^2-1)/(x-1)",
                           "sqrt(2)",
                           "2^(1/2)",
                           "x^(-2)",
                           "x^y^z",
                           "-x^2",
                           "(-x)^2",
                           "f(x,y)",
                           "f()",
                           "integral(x^2,x)",
                           "defint(x^2,x,0,1)",
                           "sum(k^2,k,1,10)",
                           "A[1,2]!",
                           "((1,2,3),(4,5,6))",
                           "((1/2,x^2),(sqrt(3),4))",
                           "(1,2,3)",
                           "1.25e-10*x"};
  for (unsigned i = 0; i < sizeof(samples) / sizeof(samples[0]); ++i)
    verify(samples[i]);
  verify("(a+b)/(c+d)");
  uint16_t numerator = axd_navigate(&document, document.root, AXD_FIRST_CHILD);
  uint16_t denominator = axd_navigate(&document, numerator, AXD_NEXT);
  assert(axd_navigate(&document, denominator, AXD_PREVIOUS) == numerator);
  char exact[16] = "unchanged";
  assert(axd_extract(&document, numerator, exact, 2) == AXD_FULL && !strcmp(exact, "unchanged"));
  assert(axd_extract(&document, numerator, exact, sizeof(exact)) == AXD_OK &&
         !strcmp(exact, "(a+b)"));
  nodes[numerator].parent = numerator;
  assert(axd_layout(&document, boxes, AXD_MAX_NODES, workspace, sizeof(workspace)) == AXD_INVALID);
  const char* rejected[] = {"",
                            "1+",
                            "x^-2",
                            "((1,2),(3,4,5))",
                            "(((1,2),(3,4)),((1,2),(3,4)))",
                            "(1,2,3,4,5,6,7)",
                            "\"abc\"",
                            "2x",
                            "x=1",
                            "1\n2",
                            "1e-",
                            "f(,)"};
  for (unsigned i = 0; i < sizeof(rejected) / sizeof(rejected[0]); ++i) {
    assert(axd_parse(&document, rejected[i], strlen(rejected[i]), nodes, AXD_MAX_NODES) != AXD_OK);
    assert(document.root == AXD_NONE);
    ++checks;
  }
  assert(axd_parse(&document, "1+2", 3, nodes, 1) == AXD_FULL);
  char deep[200];
  for (unsigned i = 0; i < 80; ++i) {
    deep[i] = '(';
    deep[81 + i] = ')';
  }
  deep[80] = 'x';
  deep[161] = 0;
  assert(axd_parse(&document, deep, 161, nodes, AXD_MAX_NODES) == AXD_DEPTH);
  unsigned seed = 761;
  const char alphabet[] = "abc012+-*/^()[]!, .e";
  for (unsigned i = 0; i < 10000; ++i) {
    char random[128];
    unsigned length = 1 + (i % 126);
    for (unsigned j = 0; j < length; ++j) {
      seed = seed * 1664525u + 1013904223u;
      random[j] = alphabet[seed % (sizeof(alphabet) - 1)];
    }
    random[length] = 0;
    if (axd_parse(&document, random, length, nodes, AXD_MAX_NODES) == AXD_OK)
      verify(random);
    if (axd_parse_ex(&document, random, length, nodes, AXD_MAX_NODES, AXD_PARSE_SPACED_PRODUCTS) ==
        AXD_OK)
      verify_mode(random, AXD_PARSE_SPACED_PRODUCTS);
  }
  printf("{\"checks\":%u,\"draw_calls\":%u,\"parser_fuzz_cases\":20000}\n", checks, drawings);
  return 0;
}
