/* SPDX-License-Identifier: MIT. Synthetic allocator; no device or firmware I/O. */
#include "ax_mathedit.h"
#include <assert.h>
#include <string.h>
#include <stdint.h>
#define ARENA_BYTES (96u * 1024u)
static union {
  uint64_t align;
  unsigned char bytes[ARENA_BYTES];
} arena;
struct block {
  uint32_t size, free;
};
static unsigned live, allocated, peak;
static char output[8192], checkpoint[8192], number[376];
volatile uint32_t axme_contract_result[6];
#if defined(__GNUC__) && !defined(__clang__)
__attribute__((noclone))
#endif
__attribute__((noinline)) void __assert_func(const char* file, int line, const char* function,
                                             const char* expression) {
  (void)file;
  (void)function;
  (void)expression;
  axme_contract_result[0] = (uint32_t)line;
  for (;;) {
  }
}
static void* allocate(void* context, size_t bytes) {
  (void)context;
  unsigned want = ((unsigned)bytes + 7u) & ~7u;
  for (unsigned at = 0; at < ARENA_BYTES;) {
    struct block* b = (struct block*)(arena.bytes + at);
    if (b->free && b->size >= want) {
      if (b->size > want + sizeof(*b)) {
        struct block* tail = (struct block*)(arena.bytes + at + sizeof(*b) + want);
        tail->size = b->size - want - sizeof(*b);
        tail->free = 1;
        b->size = want;
      }
      b->free = 0;
      ++live;
      allocated += b->size + sizeof(*b);
      if (allocated > peak)
        peak = allocated;
      return b + 1;
    }
    at += sizeof(*b) + b->size;
  }
  return NULL;
}
static void release(void* context, void* p) {
  (void)context;
  struct block* b = (struct block*)p - 1;
  assert(!b->free);
  b->free = 1;
  assert(live && allocated >= b->size + sizeof(*b));
  --live;
  allocated -= b->size + sizeof(*b);
  for (unsigned at = 0; at < ARENA_BYTES;) {
    struct block* current = (struct block*)(arena.bytes + at);
    unsigned next = at + sizeof(*current) + current->size;
    if (next < ARENA_BYTES && current->free) {
      struct block* following = (struct block*)(arena.bytes + next);
      if (following->free) {
        current->size += sizeof(*current) + following->size;
        continue;
      }
    }
    at = next;
  }
}
static int32_t width, top, bottom;
static void text(void* c, int32_t x, int32_t y, const char* value, size_t length) {
  (void)c;
  assert(value && length && x >= 0 && x + (int32_t)length * 6 <= width && y - 7 >= top &&
         y <= bottom);
}
static void line(void* c, int32_t x, int32_t y, int32_t xx, int32_t yy) {
  (void)c;
  assert(x >= 0 && xx >= 0 && x < width && xx < width && y >= top && yy >= top && y <= bottom &&
         yy <= bottom);
}
int axme_contract_entry(void) {
  ((struct block*)arena.bytes)->size = ARENA_BYTES - sizeof(struct block);
  ((struct block*)arena.bytes)->free = 1;
  struct axme_allocator memory = {NULL, allocate, release};
  struct axme_editor e;
  assert(axme_init(&e, &memory, 32, 256) == 0);
  axme_history_limit(&e, 1);
  const char* expressions[] = {"(x^2+1)/(sqrt(3)+2)",
                               "abs(x/2)",
                               "d(x^3,x,2)",
                               "product(k^2,k,1,9)",
                               "limit(sin(x)/x,x,0)",
                               "system(eq(x+y,3),eq(x-y,1))",
                               "list(1)",
                               "vector(1)",
                               "((1,222),(10000,2))",
                               "defint(x^2,x,0,1)",
                               "complex(1,2)",
                               "root(x,3)",
                               "symbol(theta)",
                               "constant(infinity)",
                               "constant(ans)",
                               "d(sqrt(theta)/(x^2+1),x,3)",
                               "sum((1/(k+1))^(n^2),k,1,10)",
                               "product(sqrt((k+1)/(k+2)),k,1,n)",
                               "defint(1/(x^2+1),x,-constant(infinity),constant(infinity))",
                               "limit((sin(theta)/theta)^2,theta,0,+1)",
                               "A[(n+1)^2]",
                               "abs(((1/(x+1),sqrt(theta)),(x^(1/(n+1)),root(2,n))))",
                               "solve(eq(x^2,1),x)",
                               "solve(system(eq(x+y,3),eq(x-y,1)),vector(x,y))"};
  unsigned count = sizeof(expressions) / sizeof(*expressions);
  for (unsigned i = 0; i < count; ++i) {
    assert(axme_load(&e, expressions[i], strlen(expressions[i]), 0) == 0);
    assert(axme_extract(&e, e.tree.root, output, sizeof(output)) == 0 &&
           !strcmp(output, expressions[i]));
    assert(axme_layout(&e) == 0);
    width = e.boxes[e.tree.root].width;
    top = -e.boxes[e.tree.root].ascent;
    bottom = e.boxes[e.tree.root].descent;
    struct axm_painter painter = {NULL, text, line};
    assert(axme_render(&e, 0, 0, &painter) == 0);
    size_t needed;
    assert(axme_checkpoint_export(&e, checkpoint, sizeof(checkpoint), &needed) == 0);
    assert(axme_checkpoint_import(&e, checkpoint, needed - 1) == 0);
    assert(axme_export(&e, AXME_NEUTRAL, output, sizeof(output), NULL) == 0);
  }
  const char* navigation = "12345678901234567890123456789012345678901234567890+(1/2)";
  assert(axme_load(&e, navigation, strlen(navigation), 0) == 0);
  uint16_t selected = axme_navigate(&e, e.tree.root, AXD_FIRST_CHILD);
  assert(axme_navigate(&e, selected, AXD_FIRST_CHILD) == selected);
  selected = axme_navigate(&e, selected, AXD_NEXT);
  assert(axme_extract(&e, selected, output, sizeof(output)) == 0 && !strcmp(output, "(1/2)"));
  assert(axme_load(&e, "minfty", 6, 0) == 0 && axme_layout(&e) == 0);
  assert(e.boxes[e.tree.root].width == 12);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "-infty"));
  assert(axme_load(&e, "limit(x,x,infty,-1)", strlen("limit(x,x,infty,-1)"), 0) == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "limit(x,x,infty,-1)"));
  /* Exercise grammar and geometric recursion well beyond a shallow sample. */
  char nested[192] = "theta";
  for (unsigned i = 0; i < 24; ++i) {
    size_t n = strlen(nested);
    assert(n + 7 <= sizeof(nested));
    for (size_t j = n; j; --j)
      nested[j + 4] = nested[j - 1];
    for (unsigned j = 0; j < 5; ++j)
      nested[j] = "sqrt("[j];
    nested[n + 5] = ')';
    nested[n + 6] = 0;
  }
  assert(axme_load(&e, nested, strlen(nested), 0) == 0);
  assert(axme_layout(&e) == 0 && e.tree.nodes[e.tree.root].kind == AXM_ROOT);
  assert(axme_load(&e, "x", 1, 0) == 0);
  assert(axme_power(&e, "2") == 0 && e.boundary_node == e.tree.root);
  assert(axme_undo(&e) == 0);
  assert(axme_extract(&e, e.tree.root, output, sizeof(output)) == 0 && !strcmp(output, "x"));
  assert(axme_redo(&e) == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)^(2))"));
  assert(axme_load(&e, "x+y", 3, 0) == 0);
  assert(axme_select_node(&e, e.tree.root) == 0 && axme_power(&e, "2") == 0);
  assert(e.boxes[e.tree.root].x[0] == 6);
  assert(axme_load(&e, "x/2", 3, 0) == 0 && axme_move(&e, AXM_RIGHT) == 0);
  assert(axme_insert(&e, "3", 1) == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)/(2))*3"));
  assert(axme_load(&e, "1+", 2, 0) == AXME_FALLBACK);
  assert(axme_insert_constant(&e, "ans") == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "1+last"));
  for (unsigned i = 0; i < 375; ++i)
    number[i] = (char)('0' + i % 10);
  number[375] = 0;
  assert(axme_load(&e, number, 375, 0) == 0);
  assert(axme_insert(&e, "9", 1) == 0);
  assert(axme_undo(&e) == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, number));
  assert(axme_redo(&e) == 0);
  assert(axme_backspace(&e) == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, number));
  assert(axme_scroll(&e, 240, 38) == 0 && e.scroll_x > 0);
  assert(axme_load(&e, "x", 1, 0) == 0);
  assert(axme_wrap(&e, AXM_FRACTION) == 0);
  size_t bytes;
  assert(axme_checkpoint_export(&e, checkpoint, sizeof(checkpoint), &bytes) == 0);
  assert(axme_load(&e, "other", 5, 0) == 0);
  assert(axme_checkpoint_import(&e, checkpoint, bytes - 1) == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == AXM_INVALID);
  assert(axme_insert(&e, "2", 1) == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)/(2))"));
  assert(axme_move(&e, AXM_RIGHT) == 0 && e.boundary_node == e.tree.root);
  assert(axme_checkpoint_export(&e, checkpoint, sizeof(checkpoint), &bytes) == 0);
  assert(axme_insert(&e, "+3", 2) == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((x)/(2))+3"));
  assert(axme_undo(&e) == 0 && e.boundary_node == e.tree.root);
  assert(axme_checkpoint_import(&e, checkpoint, bytes - 1) == 0 && e.boundary_node == e.tree.root);
  assert(axme_move(&e, AXM_LEFT) == 0 && e.boundary_node == AXM_NONE);
  assert(axme_load(&e, "", 0, 0) == 0);
  assert(axme_insert(&e, "1", 1) == 0);
  assert(axme_wrap(&e, AXM_FRACTION) == 0);
  assert(axme_insert(&e, "3", 1) == 0);
  assert(axme_move(&e, AXM_RIGHT) == 0);
  assert(axme_insert(&e, "+1", 2) == 0);
  assert(axme_wrap(&e, AXM_FRACTION) == 0);
  assert(axme_insert(&e, "6", 1) == 0);
  assert(axme_export(&e, AXME_EIGENMATH, output, sizeof(output), NULL) == 0 &&
         !strcmp(output, "((1)/(3))+((1)/(6))"));
  axme_destroy(&e);
  assert(!live && !allocated);
  axme_contract_result[0] = 0x41584d45;
  axme_contract_result[1] = count;
  axme_contract_result[2] = peak;
  axme_contract_result[3] = live;
  axme_contract_result[4] = sizeof(struct axm_node);
  axme_contract_result[5] = sizeof(struct axm_box);
  return 0;
}
