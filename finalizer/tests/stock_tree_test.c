#include "ax_stock_tree.h"
#include <assert.h>
#include <stdio.h>

static struct ax_stock_inventory_member root;
static struct ax_stock_tree_member tree[3];
static struct ax_stock_tree_workspace workspace;
static struct ax_archive_v2_slot slots[4], scans[2][3];
static struct ax_stock_chain_link links[4];
static uint16_t names[4][32];
static uint8_t result[32];

static void fill(void* p, uint8_t n, uint32_t bytes) {
  uint8_t* b = p;
  for (uint32_t i = 0; i < bytes; ++i)
    b[i] = n;
}
static void copy(void* p, const void* source, uint32_t bytes) {
  uint8_t* b = p;
  const uint8_t* s = source;
  for (uint32_t i = 0; i < bytes; ++i)
    b[i] = s[i];
}
static uint32_t equal(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static void put32(uint8_t* p, uint32_t n) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(n >> (8u * i));
}
static void set_cluster(uint8_t* p, uint32_t n) {
  p[26] = (uint8_t)n;
  p[27] = (uint8_t)(n >> 8);
  p[20] = (uint8_t)(n >> 16);
  p[21] = (uint8_t)(n >> 24);
}
static void name(uint32_t index, const char* text) {
  uint32_t n = 0;
  while (text[n]) {
    names[index][n] = (uint8_t)text[n];
    ++n;
  }
  names[index][n] = 0;
  struct ax_stock_inventory_member* m = index ? &tree[index - 1u].member : &root;
  m->name = names[index];
  m->name_units = n;
}
static void entry(uint32_t index, const char* sfn, const char* text, uint32_t at, uint32_t cluster,
                  uint32_t directory) {
  struct ax_stock_inventory_member* m = index ? &tree[index - 1u].member : &root;
  slots[index] = (struct ax_archive_v2_slot){
      .index = at, .role = AX_ARCHIVE_V2_SFN, .token_low = 900 + index, .token_high = at * 32u};
  copy(slots[index].raw, sfn, 11);
  slots[index].raw[11] = directory ? 0x10 : 0x20;
  set_cluster(slots[index].raw, cluster);
  put32(slots[index].raw + 28, directory ? 0u : 4u);
  links[index] = (struct ax_stock_chain_link){cluster, AX_STOCK_CHAIN_EOF};
  *m = (struct ax_stock_inventory_member){.bytes = directory ? 0u : 4u,
                                          .slots = slots + index,
                                          .slot_count = 1,
                                          .links = links + index,
                                          .link_count = 1};
  name(index, text);
  fill(m->content_sha256, (uint8_t)(index + 1u), 32);
}
static void dots(uint32_t index, uint32_t first, uint32_t parent) {
  for (uint32_t j = 0; j < 3; ++j)
    scans[index][j] = (struct ax_archive_v2_slot){
        .index = j, .role = AX_ARCHIVE_V2_SFN, .token_low = 1000 + index, .token_high = j * 32u};
  for (uint32_t j = 0; j < 2; ++j) {
    fill(scans[index][j].raw, ' ', 11);
    scans[index][j].raw[0] = '.';
    if (j)
      scans[index][j].raw[1] = '.';
    scans[index][j].raw[11] = 0x10;
    set_cluster(scans[index][j].raw, j ? parent : first);
  }
  tree[index].dot = scans[index][0];
  tree[index].dotdot = scans[index][1];
  assert(!ax_stock_tree_directory_digest(17818, first, parent, scans[index], 3,
                                         tree[index].member.content_sha256));
}
static void setup(void) {
  fill(&root, 0, sizeof(root));
  fill(tree, 0, sizeof(tree));
  fill(slots, 0, sizeof(slots));
  fill(scans, 0, sizeof(scans));
  fill(names, 0, sizeof(names));
  fill(result, 0xa5, sizeof(result));
  entry(0, "ROOT    DAT", "ROOT.DAT", 2, 2, 0);
  entry(1, "RECYCLER   ", "RECYCLER", 3, 10, 1);
  entry(2, "SID_DIR    ", "SID_DIR", 2, 11, 1);
  entry(3, "JWGKVSQ VMX", "JWGKVSQ.VMX", 2, 12, 0);
  tree[0].parent_index = AX_STOCK_TREE_ROOT;
  tree[1].parent_index = 0;
  tree[2].parent_index = 1;
  dots(0, 10, 0);
  dots(1, 11, 10);
}
static void unchanged(void) {
  for (uint32_t i = 0; i < 32; ++i)
    assert(result[i] == 0xa5);
}
static void valid_tree(void) {
  setup();
  assert(!ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result));
  uint8_t first[32];
  copy(first, result, 32);
  assert(!ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result));
  assert(equal(first, result, 32));
  tree[2].member.content_sha256[0] ^= 1;
  assert(!ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result));
  assert(!equal(first, result, 32));
  setup();
  /* Identical names and slot indexes in different directory scopes are valid. */
  copy(slots[3].raw, "ROOT    DAT", 11);
  name(3, "ROOT.DAT");
  assert(!ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result));
}
static void rejected_metadata(void) {
  for (uint32_t mode = 0; mode < 13; ++mode) {
    setup();
    switch (mode) {
    case 0:
      tree[0].parent_index = 0;
      break;
    case 1:
      tree[1].parent_index = 2;
      break;
    case 2:
      tree[2].parent_index = 2;
      break;
    case 3:
      tree[0].dotdot.raw[26] = 11;
      break;
    case 4:
      tree[1].dot.raw[26] = 12;
      break;
    case 5:
      tree[1].dot.raw[2] = 'X';
      break;
    case 6:
      tree[2].dot.raw[0] = '.';
      break;
    case 7:
      tree[1].member.bytes = 4;
      put32(slots[2].raw + 28, 4);
      break;
    case 8:
      slots[2].index = 1;
      break;
    case 9:
      slots[1].index = slots[0].index;
      break;
    case 10:
      slots[3].token_low = slots[0].token_low;
      slots[3].token_high = slots[0].token_high;
      break;
    case 11:
      tree[1].dot = tree[0].dot;
      break;
    case 12:
      slots[1].raw[11] |= 0x08;
      break;
    }
    assert(ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result) < 0);
    unchanged();
  }
  setup();
  links[3].cluster = 2;
  set_cluster(slots[3].raw, 2);
  assert(ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result) == AX_REMOVAL_E_CONFLICT);
  unchanged();
  setup();
  links[3].cluster = 11;
  set_cluster(slots[3].raw, 11);
  assert(ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result) == AX_REMOVAL_E_CONFLICT);
  unchanged();
  setup();
  copy(slots[0].raw, "recycler   ", 11);
  name(0, "recycler");
  assert(ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result) == AX_REMOVAL_E_CONFLICT);
  unchanged();
}
static void long_name_alias_collision(void) {
  setup();
  struct ax_archive_v2_slot full[2] = {slots[0], {0}};
  copy(full[0].raw, "RECYCLER   ", 11);
  full[1] = (struct ax_archive_v2_slot){
      .index = 1, .role = AX_ARCHIVE_V2_LFN, .token_low = 900, .token_high = 32};
  fill(full[1].raw, 0xff, 32);
  full[1].raw[0] = 0x41;
  full[1].raw[11] = 15;
  full[1].raw[12] = full[1].raw[26] = full[1].raw[27] = 0;
  full[1].raw[13] = ax_archive_v2_lfn_checksum(full[0].raw);
  static const uint8_t offsets[13] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  for (uint32_t i = 0; i < 9; ++i) {
    full[1].raw[offsets[i]] = (uint8_t)"LongName"[i];
    full[1].raw[offsets[i] + 1u] = 0;
  }
  root.slots = full;
  root.slot_count = 2;
  name(0, "LongName");
  /* Different formal names still conflict through their same exact SFN alias. */
  assert(ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result) == AX_REMOVAL_E_CONFLICT);
  unchanged();
  copy(slots[1].raw, "OTHERDIR   ", 11);
  name(1, "OTHERDIR");
  assert(!ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result));
}
static void alias_outputs(void) {
  for (uint32_t mode = 0; mode < 6; ++mode) {
    setup();
    uint8_t* out = mode == 0   ? (uint8_t*)&root
                   : mode == 1 ? (uint8_t*)tree
                   : mode == 2 ? (uint8_t*)names
                   : mode == 3 ? (uint8_t*)slots
                   : mode == 4 ? (uint8_t*)links
                               : workspace.visited;
    uint8_t saved[32];
    copy(saved, out, 32);
    assert(ax_stock_tree_digest(&root, 1, tree, 3, &workspace, out) == AX_REMOVAL_E_ARGUMENT);
    assert(equal(saved, out, 32));
  }
  setup();
  copy(workspace.visited, names[0], root.name_units * 2u);
  root.name = (const uint16_t*)workspace.visited;
  assert(ax_stock_tree_digest(&root, 1, tree, 3, &workspace, result) == AX_REMOVAL_E_ARGUMENT);
  unchanged();
}
static void directory_codec(void) {
  setup();
  uint8_t expected[32];
  copy(expected, tree[0].member.content_sha256, 32);
  assert(!ax_stock_tree_directory_digest(17818, 10, 0, scans[0], 3, result));
  assert(equal(expected, result, 32));
  for (uint32_t mode = 0; mode < 6; ++mode) {
    setup();
    switch (mode) {
    case 0:
      scans[0][2].raw[0] = 'X';
      break;
    case 1:
      scans[0][1].raw[0] = 0;
      break;
    case 2:
      scans[0][2].index = 3;
      break;
    case 3:
      scans[0][2].token_high = 1;
      break;
    case 4:
      scans[0][0].raw[26] = 11;
      break;
    case 5:
      scans[0][1].raw[26] = 12;
      break;
    }
    assert(ax_stock_tree_directory_digest(17818, 10, 0, scans[0], 3, result) < 0);
    unchanged();
  }
  setup();
  uint8_t saved[32];
  copy(saved, scans[0][2].raw, 32);
  assert(ax_stock_tree_directory_digest(17818, 10, 0, scans[0], 3, scans[0][2].raw) < 0);
  assert(equal(saved, scans[0][2].raw, 32));
  assert(ax_stock_tree_directory_digest(0, 10, 0, scans[0], 3, result) < 0);
  unchanged();
  /* Emit one exact canonical vector for independent Python packing/hash. */
  assert(!ax_stock_tree_directory_digest(17818, 10, 0, scans[0], 3, result));
  fputs("DIRECTORY_SHA=", stdout);
  for (uint32_t i = 0; i < 32; ++i)
    printf("%02x", result[i]);
  putchar('\n');
}
int main(void) {
  valid_tree();
  rejected_metadata();
  long_name_alias_collision();
  alias_outputs();
  directory_codec();
  puts("Retained stock tree metadata fixture passed");
  return 0;
}
