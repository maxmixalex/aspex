#include "stock_tree_internal.h"
#include "stock_file_scope_internal.h"
#include "aspex_boot.h"

static uint32_t same(const void* a, const void* b, uint32_t n) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < n; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static uint32_t is_dir(const struct ax_stock_inventory_member* m) {
  return (m->slots[0].raw[11] & 0x10u) != 0;
}
static uint32_t first(const struct ax_stock_inventory_member* m) {
  return m->link_count ? m->links[0].cluster : 0;
}
static uint32_t equal_slot(const struct ax_archive_v2_slot* a, const struct ax_archive_v2_slot* b) {
  return a->index == b->index && a->token_low == b->token_low && a->token_high == b->token_high &&
         same(a->raw, b->raw, 32);
}
static void hash_word(struct ax_sha256* h, uint32_t n) {
  uint8_t b[4];
  for (uint32_t i = 0; i < 4; ++i)
    b[i] = (uint8_t)(n >> (8u * i));
  ax_sha256_update(h, b, 4);
}
static int32_t guard(struct ax_stock_inventory* s, struct ax_stock_producer_fence* p,
                     struct ax_stock_worker_continuity* w) {
  if (!p || !w || p->worker != w || ax_stock_producer_check(p) || ax_stock_continuity_check(w) ||
      !s->parent->lease_owned || s->parent->poisoned ||
      (s->child.active ? ax_stock_fs_borrow_check(&s->child)
                       : !ax_stock_journal_quiescent(s->parent)))
    return AX_REMOVAL_E_RECOVERY;
  return 0;
}
static int32_t path_for(struct ax_stock_inventory* s, const struct ax_stock_tree_member* tree,
                        uint32_t at) {
  uint32_t ancestry[4], n = 0;
  while (at != AX_STOCK_TREE_ROOT) {
    if (n == 4)
      return AX_REMOVAL_E_FORMAT;
    ancestry[n++] = at;
    at = tree[at].parent_index;
  }
  uint32_t used = 3;
  s->tree_path[0] = 'A';
  s->tree_path[1] = ':';
  s->tree_path[2] = '/';
  while (n) {
    const uint8_t* raw = tree[ancestry[--n]].member.slots[0].raw;
    if (used > 3)
      s->tree_path[used++] = '/';
    uint32_t base = 8, ext = 3;
    while (base && raw[base - 1] == ' ')
      --base;
    while (ext && raw[8 + ext - 1] == ' ')
      --ext;
    if (!base || used + base + ext + 2 >= sizeof s->tree_path)
      return AX_REMOVAL_E_FORMAT;
    for (uint32_t i = 0; i < base; ++i)
      s->tree_path[used++] = (char)raw[i];
    if (ext)
      s->tree_path[used++] = '.';
    for (uint32_t i = 0; i < ext; ++i)
      s->tree_path[used++] = (char)raw[8 + i];
  }
  s->tree_path[used] = 0;
  return 0;
}
static int32_t reader_begin(struct ax_stock_inventory* s, const struct ax_stock_tree_member* tree,
                            uint32_t scope) {
  if (!ax_stock_journal_quiescent(s->parent))
    return AX_REMOVAL_E_RECOVERY;
  s->child = (struct ax_stock_fs_borrow){0};
  s->reader = (struct ax_stock_file_reader){0};
  int32_t status = ax_stock_fs_borrow_begin(&s->child, s->parent);
  if (!status && scope == AX_STOCK_TREE_ROOT)
    status = ax_stock_file_reader_init(&s->reader, &s->child);
  else if (!status) {
    uint32_t parent = tree[scope].parent_index;
    status = path_for(s, tree, scope);
    if (!status)
      status = ax_stock_file_reader_init_scoped(
          &s->reader, &s->child, s->tree_path, first(&tree[scope].member),
          parent == AX_STOCK_TREE_ROOT ? 0 : first(&tree[parent].member));
  }
  return status;
}
static int32_t reader_end(struct ax_stock_inventory* s) {
  int32_t status = ax_stock_file_reader_end(&s->reader);
  return status ? status : ax_stock_fs_borrow_end(&s->child);
}
static uint32_t children(const struct ax_stock_tree_member* tree, uint32_t n, uint32_t scope,
                         uint32_t directories) {
  uint32_t result = 0;
  for (uint32_t i = 0; i < n; ++i)
    result += tree[i].parent_index == scope && is_dir(&tree[i].member) == directories;
  return result;
}
static const struct ax_archive_v2_slot* expected_slot(const struct ax_stock_inventory_member* roots,
                                                      uint32_t rn, const uint8_t* absent,
                                                      const struct ax_stock_tree_member* tree,
                                                      uint32_t tn, uint32_t scope, uint32_t index) {
  if (scope == AX_STOCK_TREE_ROOT)
    for (uint32_t i = 0; i < rn; ++i)
      if (!absent[i])
        for (uint32_t j = 0; j < roots[i].slot_count; ++j)
          if (roots[i].slots[j].index == index)
            return roots[i].slots + j;
  for (uint32_t i = 0; i < tn; ++i)
    if (tree[i].parent_index == scope)
      for (uint32_t j = 0; j < tree[i].member.slot_count; ++j)
        if (tree[i].member.slots[j].index == index)
          return tree[i].member.slots + j;
  return 0;
}
static int32_t scan(struct ax_stock_inventory* s, const struct ax_stock_inventory_member* roots,
                    uint32_t rn, const uint8_t* absent, const struct ax_stock_tree_member* tree,
                    uint32_t tn, uint32_t scope, struct ax_stock_producer_fence* p,
                    struct ax_stock_worker_continuity* w, uint32_t controls) {
  uint32_t wanted = children(tree, tn, scope, 0) + children(tree, tn, scope, 1), live = 0,
           control_mask = 0, control_lfn = 0, previous_lfn = 0;
  uint32_t limit = AX_ARCHIVE_V2_MAX_FILES;
  if (scope == AX_STOCK_TREE_ROOT) {
    wanted += controls;
    for (uint32_t i = 0; i < rn; ++i)
      wanted += !absent[i];
  } else {
    uint64_t capacity = (uint64_t)tree[scope].member.link_count * s->chain.geometry.sector_bytes *
                        s->chain.geometry.cluster_sectors / 32u;
    if (capacity < limit)
      limit = (uint32_t)capacity;
  }
  int32_t status = guard(s, p, w);
  if (!status)
    status = reader_begin(s, tree, scope);
  if (!status)
    status = ax_stock_directory_reader_begin(&s->reader);
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, "AXDIRS01", 8);
  hash_word(&hash, AX_BOOT_REVISION);
  if (scope != AX_STOCK_TREE_ROOT) {
    hash_word(&hash, first(&tree[scope].member));
    uint32_t parent = tree[scope].parent_index;
    hash_word(&hash, parent == AX_STOCK_TREE_ROOT ? 0 : first(&tree[parent].member));
  }
  uint32_t ended = 0;
  for (uint32_t index = 0; !status && index < limit; ++index) {
    struct ax_archive_v2_slot slot;
    status = guard(s, p, w);
    if (!status)
      status = ax_stock_directory_reader_next(&s->reader, &slot);
    if (!status)
      status = guard(s, p, w);
    if (status)
      break;
    hash_word(&hash, slot.index);
    hash_word(&hash, slot.token_low);
    hash_word(&hash, slot.token_high);
    ax_sha256_update(&hash, slot.raw, 32);
    if (scope != AX_STOCK_TREE_ROOT && index < 2) {
      if (!equal_slot(&slot, index ? &tree[scope].dotdot : &tree[scope].dot))
        status = AX_REMOVAL_E_CONFLICT;
      continue;
    }
    const struct ax_archive_v2_slot* expected =
        expected_slot(roots, rn, absent, tree, tn, scope, index);
    if (expected && !equal_slot(&slot, expected)) {
      status = AX_REMOVAL_E_CONFLICT;
      break;
    }
    /* A control LFN is private to this scan and must bind the very next
     * unregistered SFN. The directory streaming reader does not use lfn or
     * derived; reuse those owned buffers without enlarging the resident state. */
    if (control_lfn && (expected || !slot.raw[0] || slot.raw[0] == 0xe5u || slot.raw[11] == 15u)) {
      status = AX_REMOVAL_E_CONFLICT;
      break;
    }
    uint32_t preceded_lfn = previous_lfn;
    previous_lfn = slot.raw[11] == 15u;
    if (!slot.raw[0]) {
      hash_word(&hash, index);
      ended = 1;
      break;
    }
    if (slot.raw[0] == 0xe5u)
      continue;
    if (!expected) {
      if (scope == AX_STOCK_TREE_ROOT && controls && slot.raw[11] == 15u && !preceded_lfn) {
        s->reader.lfn[0] = slot;
        control_lfn = 1;
        continue;
      }
      uint32_t control = 0;
      if (scope == AX_STOCK_TREE_ROOT && slot.raw[11] != 15u && !(slot.raw[11] & 0xd8u)) {
        if (same(slot.raw, "AXUR0   DAT", 11))
          control = 1;
        else if (same(slot.raw, "AXUR1   DAT", 11))
          control = 2;
      }
      if (!control || (control_mask & control) || (preceded_lfn && !control_lfn)) {
        status = AX_REMOVAL_E_CONFLICT;
        break;
      }
      if (control_lfn) {
        const uint8_t* lfn = s->reader.lfn[0].raw;
        if (s->reader.lfn[0].index + 1u != slot.index || slot.raw[12] ||
            ax_archive_v2_classify(slot.raw, &lfn, 1, &s->reader.derived) ||
            s->reader.derived.chain_status != AX_ARCHIVE_V2_VALID_LFN ||
            s->reader.derived.long_bytes != 18u || s->reader.derived.alias_bytes != 18u ||
            !same(s->reader.derived.long_name, s->reader.derived.alias_name, 18)) {
          status = AX_REMOVAL_E_CONFLICT;
          break;
        }
        control_lfn = 0;
      }
      control_mask |= control;
    }
    live += slot.raw[11] != 15u;
  }
  uint8_t digest[32];
  ax_sha256_end(&hash, digest);
  if (!status &&
      (!ended || control_lfn || live != wanted ||
       (scope == AX_STOCK_TREE_ROOT &&
        (control_mask & 1u) + ((control_mask >> 1) & 1u) != controls) ||
       (scope != AX_STOCK_TREE_ROOT && !same(digest, tree[scope].member.content_sha256, 32))))
    status = AX_REMOVAL_E_CONFLICT;
  if (!status)
    status = reader_end(s);
  if (!status)
    status = guard(s, p, w);
  return status;
}
int32_t ax_stock_tree_verify_native(struct ax_stock_inventory* s,
                                    const struct ax_stock_inventory_member* roots, uint32_t rn,
                                    const uint8_t* absent, const struct ax_stock_tree_member* tree,
                                    uint32_t tn, struct ax_stock_producer_fence* p,
                                    struct ax_stock_worker_continuity* w, uint32_t controls) {
  int32_t status = scan(s, roots, rn, absent, tree, tn, AX_STOCK_TREE_ROOT, p, w, controls);
  for (uint32_t i = 0; !status && i < tn; ++i) {
    const struct ax_stock_inventory_member* m = &tree[i].member;
    status = guard(s, p, w);
    if (!status)
      status = ax_stock_chain_check(&s->chain, m->links, m->link_count, 0);
    if (status)
      break;
    if (is_dir(m)) {
      if (children(tree, tn, i, 0) + children(tree, tn, i, 1))
        status = scan(s, roots, rn, absent, tree, tn, i, p, w, 0);
      else {
        status = path_for(s, tree, i);
        struct ax_archive_empty_proof proof;
        s->tree_empty = (struct ax_stock_empty){0};
        uint32_t parent = tree[i].parent_index;
        if (!status)
          status = ax_stock_empty_verify(
              &s->tree_empty, s->parent, &s->chain, p, w, s->tree_path, m->links, m->link_count,
              parent == AX_STOCK_TREE_ROOT ? 0 : first(&tree[parent].member), &proof);
        if (!status && (!equal_slot(&proof.dots[0], &tree[i].dot) ||
                        !equal_slot(&proof.dots[1], &tree[i].dotdot) ||
                        !same(proof.scope_sha256, m->content_sha256, 32)))
          status = AX_REMOVAL_E_CONFLICT;
      }
    } else {
      uint32_t parent = tree[i].parent_index;
      status = reader_begin(s, tree, parent);
      if (!status)
        status = ax_stock_file_scan_exact(&s->reader, m->name, m->name_units);
      if (!status &&
          (s->reader.phase != AX_STOCK_FILE_PRESENT ||
           s->reader.observed_files != children(tree, tn, parent, 0) ||
           s->reader.observed_nonfiles != children(tree, tn, parent, 1) ||
           s->reader.bytes != m->bytes ||
           s->reader.slot_count - (s->reader.boundary_kind == AX_ARCHIVE_V2_OUTER_BOUNDARY) !=
               m->slot_count ||
           !same(s->reader.slots, m->slots, m->slot_count * sizeof *m->slots)))
        status = AX_REMOVAL_E_CONFLICT;
      if (!status)
        status = guard(s, p, w);
      if (!status)
        status = ax_stock_file_open_bound(&s->reader);
      if (!status)
        status = ax_stock_file_read_digest(&s->reader, &s->content);
      if (!status &&
          (s->content.bytes != m->bytes || !same(s->content.sha256, m->content_sha256, 32)))
        status = AX_REMOVAL_E_CONFLICT;
      if (!status)
        status = reader_end(s);
    }
    if (!status)
      status = ax_stock_chain_check(&s->chain, m->links, m->link_count, 0);
    if (!status)
      status = guard(s, p, w);
  }
  return status;
}
