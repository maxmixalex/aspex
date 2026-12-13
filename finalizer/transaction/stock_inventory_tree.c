#include "stock_tree_internal.h"
#include "stock_inventory_internal.h"
static uint32_t overlap(const void* a, uint32_t an, const void* b, uint32_t bn) {
  uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
  return an && bn && (x > UINTPTR_MAX - an || y > UINTPTR_MAX - bn || (x < y + bn && y < x + an));
}
static uint32_t metadata_overlap(const struct ax_stock_inventory_member* m, uint32_t n,
                                 const uint8_t* absent, const void* p, uint32_t bytes) {
  if (overlap(m, n * sizeof *m, p, bytes) || (absent && overlap(absent, n, p, bytes)))
    return 1;
  for (uint32_t i = 0; i < n; ++i)
    if (overlap(m[i].name, m[i].name_units * 2u, p, bytes) ||
        overlap(m[i].slots, m[i].slot_count * sizeof *m[i].slots, p, bytes) ||
        overlap(m[i].links, m[i].link_count * sizeof *m[i].links, p, bytes))
      return 1;
  return 0;
}
static int32_t fail(struct ax_stock_inventory* s, int32_t status) {
  if (!s->poisoned)
    s->first_status = status;
  s->poisoned = 1;
  s->busy = 0;
  if (!s->parent->poisoned) {
    s->parent->first_status = status;
    s->parent->poisoned = 1;
  }
  return status;
}
static uint32_t tree_overlap(const struct ax_stock_tree_member* tree, uint32_t count, const void* p,
                             uint32_t bytes) {
  if (overlap(tree, count * sizeof *tree, p, bytes))
    return 1;
  for (uint32_t i = 0; i < count; ++i)
    if (metadata_overlap(&tree[i].member, 1, 0, p, bytes))
      return 1;
  return 0;
}
static void combined(const uint8_t roots[32], const uint8_t tree[32], uint8_t output[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, "AXINV002", 8);
  ax_sha256_update(&hash, roots, 32);
  ax_sha256_update(&hash, tree, 32);
  ax_sha256_end(&hash, output);
}
int32_t ax_stock_inventory_tree_digest(const struct ax_stock_inventory_member* roots, uint32_t rn,
                                       const uint8_t* absent,
                                       const struct ax_stock_tree_member* tree, uint32_t tn,
                                       struct ax_stock_tree_workspace* work, uint8_t output[32]) {
  if (!roots || !rn || !absent || !tree || !tn || !work || !output || rn > 256 || tn > 256 - rn)
    return AX_REMOVAL_E_ARGUMENT;
  uint8_t tree_hash[32], root_hash[32], result[32];
  /* The pure tree validator checks all lengths and rejects its workspace
   * overlapping any immutable metadata before it writes that workspace. */
  if (overlap(absent, rn, work, sizeof *work) || overlap(output, 32, work, sizeof *work))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = ax_stock_tree_digest(roots, rn, tree, tn, work, tree_hash);
  if (status)
    return status;
  if (metadata_overlap(roots, rn, absent, output, 32) || tree_overlap(tree, tn, output, 32) ||
      overlap(work, sizeof *work, output, 32) || overlap(absent, rn, work, sizeof *work))
    return AX_REMOVAL_E_ARGUMENT;
  status = ax_stock_inventory_digest(roots, rn, absent, root_hash);
  if (status)
    return status;
  combined(root_hash, tree_hash, result);
  for (uint32_t i = 0; i < 32; ++i)
    output[i] = result[i];
  return 0;
}
int32_t ax_stock_inventory_verify_tree_controls(struct ax_stock_inventory* s,
                                                const struct ax_stock_inventory_member* roots,
                                                uint32_t rn, const uint8_t* absent,
                                                const struct ax_stock_tree_member* tree,
                                                uint32_t tn, struct ax_stock_producer_fence* p,
                                                struct ax_stock_worker_continuity* w,
                                                uint32_t controls, uint8_t output[32]) {
  if (!s || !p || !w || !roots || !rn || !absent || !tree || !tn || !output || rn > 256 ||
      tn > 256 - rn || controls > 2 || s->initialized != 1 || !s->parent)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->busy)
    return AX_REMOVAL_E_BUSY;
  if (s->poisoned || !ax_stock_journal_quiescent(s->parent) || !s->parent->lease_owned)
    return AX_REMOVAL_E_RECOVERY;
  const void* owners[] = {s, s->parent, p, w};
  const uint32_t sizes[] = {sizeof *s, sizeof *s->parent, sizeof *p, sizeof *w};
  for (uint32_t i = 0; i < 4; ++i) {
    if (overlap(output, 32, owners[i], sizes[i]))
      return AX_REMOVAL_E_ARGUMENT;
    for (uint32_t j = 0; j < i; ++j)
      if (overlap(owners[i], sizes[i], owners[j], sizes[j]))
        return AX_REMOVAL_E_ARGUMENT;
  }
  struct ax_stock_tree_workspace* work = (struct ax_stock_tree_workspace*)s->chain.visited;
  uint8_t tree_hash[32], root_hash[32], result[32];
  if (overlap(absent, rn, work, sizeof *work) || overlap(output, 32, work, sizeof *work))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = ax_stock_tree_digest(roots, rn, tree, tn, work, tree_hash);
  if (status)
    return status;
  for (uint32_t i = 0; i < 4; ++i)
    if (metadata_overlap(roots, rn, absent, owners[i], sizes[i]) ||
        tree_overlap(tree, tn, owners[i], sizes[i]))
      return AX_REMOVAL_E_ARGUMENT;
  if (metadata_overlap(roots, rn, absent, output, 32) || tree_overlap(tree, tn, output, 32))
    return AX_REMOVAL_E_ARGUMENT;
  status = ax_stock_inventory_digest(roots, rn, absent, root_hash);
  if (status)
    return status;
  uint32_t bytes = s->chain.geometry.sector_bytes * s->chain.geometry.cluster_sectors;
  if (!bytes)
    return AX_REMOVAL_E_RECOVERY;
  for (uint32_t i = 0; i < tn; ++i)
    if (tree[i].member.link_count <
        tree[i].member.bytes / bytes + (tree[i].member.bytes % bytes != 0))
      return AX_REMOVAL_E_CONFLICT;
  s->busy = 1;
  status = ax_stock_tree_verify_native(s, roots, rn, absent, tree, tn, p, w, controls);
  if (status)
    return fail(s, status);
  s->busy = 0;
  uint32_t directories = 0;
  for (uint32_t i = 0; i < tn; ++i)
    directories += tree[i].parent_index == AX_STOCK_TREE_ROOT;
  status =
      ax_stock_inventory_verify_root_census(s, roots, rn, absent, controls, root_hash, directories);
  if (!status && (ax_stock_producer_check(p) || ax_stock_continuity_check(w)))
    status = AX_REMOVAL_E_RECOVERY;
  if (status)
    return fail(s, status);
  combined(root_hash, tree_hash, result);
  for (uint32_t i = 0; i < 32; ++i)
    output[i] = result[i];
  return 0;
}
int32_t ax_stock_inventory_verify_tree(struct ax_stock_inventory* s,
                                       const struct ax_stock_inventory_member* roots, uint32_t rn,
                                       const uint8_t* absent,
                                       const struct ax_stock_tree_member* tree, uint32_t tn,
                                       struct ax_stock_producer_fence* p,
                                       struct ax_stock_worker_continuity* w, uint8_t output[32]) {
  return ax_stock_inventory_verify_tree_controls(s, roots, rn, absent, tree, tn, p, w, 2, output);
}
