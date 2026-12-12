#include "ax_stock_tree.h"
#include "stock_name_opaque.h"

static uint32_t overlap(const void* a, uint32_t an, const void* b, uint32_t bn) {
  uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
  return an && bn && (x > UINTPTR_MAX - an || y > UINTPTR_MAX - bn || (x < y + bn && y < x + an));
}
static uint32_t zero(const void* a, uint32_t count) {
  const uint8_t* p = a;
  for (uint32_t i = 0; i < count; ++i)
    if (p[i])
      return 0;
  return 1;
}
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static uint32_t cluster(const uint8_t* p) {
  return (uint32_t)p[26] | (uint32_t)p[27] << 8 | (uint32_t)p[20] << 16 | (uint32_t)p[21] << 24;
}
static void hash_word(struct ax_sha256* h, uint32_t n) {
  uint8_t p[4];
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(n >> (8u * i));
  ax_sha256_update(h, p, 4);
}
static uint32_t token_valid(const struct ax_archive_v2_slot* s) {
  return s->token_low && s->token_high < 4096u && !(s->token_high & 31u);
}
static uint32_t token_equal(const struct ax_archive_v2_slot* a,
                            const struct ax_archive_v2_slot* b) {
  return a->token_low == b->token_low && a->token_high == b->token_high;
}
static uint32_t directory(const struct ax_stock_inventory_member* m) {
  return (m->slots[0].raw[11] & 0x10u) != 0;
}
static uint32_t folded(uint32_t unit) {
  return unit >= 'a' && unit <= 'z' ? unit - ('a' - 'A') : unit;
}
static uint32_t names_equal(const uint8_t* a, uint32_t an, const uint8_t* b, uint32_t bn) {
  if (an != bn)
    return 0;
  for (uint32_t i = 0; i < an; i += 2u)
    if (folded((uint32_t)a[i] | (uint32_t)a[i + 1u] << 8) !=
        folded((uint32_t)b[i] | (uint32_t)b[i + 1u] << 8))
      return 0;
  return 1;
}
static int32_t derive(const struct ax_stock_inventory_member* m,
                      struct ax_archive_v2_names* names) {
  const uint8_t* nearest[AX_ARCHIVE_V2_MAX_LFN_SLOTS];
  for (uint32_t i = 1; i < m->slot_count; ++i)
    nearest[i - 1u] = m->slots[i].raw;
  int32_t status =
      directory(m)
          ? ax_archive_directory_classify(m->slots[0].raw, nearest, m->slot_count - 1u, names)
          : ax_archive_v2_classify(m->slots[0].raw, nearest, m->slot_count - 1u, names);
  if (status)
    return AX_REMOVAL_E_FORMAT;
  if (names->chain_status == AX_ARCHIVE_V2_UNRESOLVED_LFN &&
      !ax_stock_opaque_sfn_only(names, nearest, m->slot_count - 1u))
    return AX_REMOVAL_E_FORMAT;
  const uint8_t* expected =
      names->chain_status == AX_ARCHIVE_V2_VALID_LFN ? names->long_name : names->alias_name;
  uint32_t bytes =
      names->chain_status == AX_ARCHIVE_V2_VALID_LFN ? names->long_bytes : names->alias_bytes;
  if (bytes != m->name_units * 2u)
    return AX_REMOVAL_E_FORMAT;
  for (uint32_t i = 0; i < m->name_units; ++i)
    if (m->name[i] != ((uint32_t)expected[2u * i] | (uint32_t)expected[2u * i + 1u] << 8))
      return AX_REMOVAL_E_FORMAT;
  return 0;
}
static int32_t member_valid(const struct ax_stock_inventory_member* m, uint32_t allow_directory) {
  if (!m->name || !m->name_units || m->name_units > 255u || !m->slots || !m->slot_count ||
      m->slot_count > 21u || m->link_count > AX_STOCK_CHAIN_LIMIT - 2u ||
      (!m->links && m->link_count) || m->bytes > AX_ARCHIVE_V2_MAX_FILE_BYTES)
    return AX_REMOVAL_E_ARGUMENT;
  const struct ax_archive_v2_slot* s = m->slots;
  uint32_t is_directory = directory(m);
  if (s->role != AX_ARCHIVE_V2_SFN || !s->raw[0] || s->raw[0] == 0xe5u || s->raw[11] == 15u ||
      (s->raw[11] & 0xc8u) || (!allow_directory && is_directory) || word(s->raw + 28) != m->bytes ||
      (is_directory && (m->bytes || !m->link_count)) || !token_valid(s) ||
      s->index >= AX_ARCHIVE_V2_MAX_FILES || s->index + 1u < m->slot_count)
    return AX_REMOVAL_E_FORMAT;
  for (uint32_t i = 1; i < m->slot_count; ++i)
    if (m->slots[i].role != AX_ARCHIVE_V2_LFN || m->slots[i].index != s->index - i ||
        m->slots[i].raw[11] != 15u || !token_valid(m->slots + i))
      return AX_REMOVAL_E_FORMAT;
  uint32_t first = cluster(s->raw);
  if ((m->link_count ? m->links[0].cluster != first : first != 0) || (m->bytes && !m->link_count))
    return AX_REMOVAL_E_FORMAT;
  for (uint32_t i = 0; i < m->link_count; ++i)
    if (m->links[i].cluster < 2u || m->links[i].cluster >= AX_STOCK_CHAIN_LIMIT ||
        m->links[i].next !=
            (i + 1u == m->link_count ? AX_STOCK_CHAIN_EOF : m->links[i + 1u].cluster))
      return AX_REMOVAL_E_FORMAT;
  struct ax_archive_v2_names names;
  return derive(m, &names);
}
static uint32_t dot_valid(const struct ax_archive_v2_slot* s, uint32_t parent, uint32_t first) {
  if (s->role != AX_ARCHIVE_V2_SFN || s->index != parent || !token_valid(s) || s->raw[0] != '.' ||
      s->raw[1] != (parent ? '.' : ' ') || s->raw[11] != 0x10u || word(s->raw + 28) ||
      cluster(s->raw) != first)
    return 0;
  for (uint32_t i = 2; i < 11; ++i)
    if (s->raw[i] != ' ')
      return 0;
  return 1;
}
static uint32_t metadata_overlap(const struct ax_stock_inventory_member* m, const void* p,
                                 uint32_t bytes) {
  return overlap(m->name, m->name_units * 2u, p, bytes) ||
         overlap(m->slots, m->slot_count * sizeof(*m->slots), p, bytes) ||
         overlap(m->links, m->link_count * sizeof(*m->links), p, bytes);
}
static const struct ax_stock_inventory_member* item(const struct ax_stock_inventory_member* roots,
                                                    uint32_t root_count,
                                                    const struct ax_stock_tree_member* tree,
                                                    uint32_t index) {
  return index < root_count ? roots + index : &tree[index - root_count].member;
}
static uint32_t parent(const struct ax_stock_tree_member* tree, uint32_t root_count,
                       uint32_t index) {
  return index < root_count ? AX_STOCK_TREE_ROOT : tree[index - root_count].parent_index;
}
static uint32_t same_scope(const struct ax_stock_tree_member* tree, uint32_t root_count, uint32_t a,
                           uint32_t b) {
  return parent(tree, root_count, a) == parent(tree, root_count, b);
}
static int32_t name_collision(const struct ax_stock_inventory_member* a,
                              const struct ax_stock_inventory_member* b) {
  struct ax_archive_v2_names x, y;
  int32_t status = derive(a, &x);
  if (!status)
    status = derive(b, &y);
  if (status)
    return status;
  const uint8_t* xn = x.chain_status == AX_ARCHIVE_V2_VALID_LFN ? x.long_name : x.alias_name;
  uint32_t xb = x.chain_status == AX_ARCHIVE_V2_VALID_LFN ? x.long_bytes : x.alias_bytes;
  const uint8_t* yn = y.chain_status == AX_ARCHIVE_V2_VALID_LFN ? y.long_name : y.alias_name;
  uint32_t yb = y.chain_status == AX_ARCHIVE_V2_VALID_LFN ? y.long_bytes : y.alias_bytes;
  return names_equal(xn, xb, yn, yb) || names_equal(xn, xb, y.alias_name, y.alias_bytes) ||
                 names_equal(x.alias_name, x.alias_bytes, yn, yb) ||
                 names_equal(x.alias_name, x.alias_bytes, y.alias_name, y.alias_bytes)
             ? AX_REMOVAL_E_CONFLICT
             : 0;
}
static void hash_slot(struct ax_sha256* hash, const struct ax_archive_v2_slot* s, uint32_t role) {
  hash_word(hash, s->index);
  if (role)
    hash_word(hash, s->role);
  hash_word(hash, s->token_low);
  hash_word(hash, s->token_high);
  ax_sha256_update(hash, s->raw, 32);
}
static void hash_member(struct ax_sha256* h, const struct ax_stock_inventory_member* m) {
  hash_word(h, m->name_units);
  for (uint32_t i = 0; i < m->name_units; ++i) {
    uint8_t unit[2] = {(uint8_t)m->name[i], (uint8_t)(m->name[i] >> 8)};
    ax_sha256_update(h, unit, 2);
  }
  hash_word(h, m->bytes);
  hash_word(h, m->slot_count);
  for (uint32_t i = 0; i < m->slot_count; ++i)
    hash_slot(h, m->slots + i, 1);
  hash_word(h, m->link_count);
  for (uint32_t i = 0; i < m->link_count; ++i) {
    hash_word(h, m->links[i].cluster);
    hash_word(h, m->links[i].next);
  }
  ax_sha256_update(h, m->content_sha256, 32);
}

int32_t ax_stock_tree_directory_digest(uint32_t revision, uint32_t first_cluster,
                                       uint32_t parent_cluster,
                                       const struct ax_archive_v2_slot* slots, uint32_t count,
                                       uint8_t output[32]) {
  if (!slots || !output || count < 3u || count > AX_ARCHIVE_V2_MAX_FILES ||
      (revision != 17818u && revision != 19148u) || first_cluster < 2u ||
      first_cluster >= AX_STOCK_CHAIN_LIMIT ||
      (parent_cluster && (parent_cluster < 2u || parent_cluster >= AX_STOCK_CHAIN_LIMIT)) ||
      first_cluster == parent_cluster || overlap(slots, count * sizeof(*slots), output, 32))
    return AX_REMOVAL_E_ARGUMENT;
  if (!dot_valid(slots, 0, first_cluster) || !dot_valid(slots + 1, 1, parent_cluster))
    return AX_REMOVAL_E_FORMAT;
  for (uint32_t i = 0; i < count; ++i)
    if (slots[i].index != i || !token_valid(slots + i) || (!slots[i].raw[0]) != (i + 1u == count))
      return AX_REMOVAL_E_FORMAT;
  struct ax_sha256 hash;
  uint8_t result[32];
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, "AXDIRS01", 8);
  hash_word(&hash, revision);
  hash_word(&hash, first_cluster);
  hash_word(&hash, parent_cluster);
  for (uint32_t i = 0; i < count; ++i)
    hash_slot(&hash, slots + i, 0);
  hash_word(&hash, count - 1u);
  ax_sha256_end(&hash, result);
  for (uint32_t i = 0; i < 32; ++i)
    output[i] = result[i];
  return 0;
}
static const struct ax_archive_v2_slot* all_slot(const struct ax_stock_inventory_member* roots,
                                                 uint32_t root_count,
                                                 const struct ax_stock_tree_member* tree,
                                                 uint32_t index, uint32_t number) {
  const struct ax_stock_inventory_member* m = item(roots, root_count, tree, index);
  if (number < m->slot_count)
    return m->slots + number;
  const struct ax_stock_tree_member* t = tree + index - root_count;
  return number == m->slot_count ? &t->dot : &t->dotdot;
}
static uint32_t all_slot_count(const struct ax_stock_inventory_member* m) {
  return m->slot_count + (directory(m) ? 2u : 0u);
}
int32_t ax_stock_tree_digest(const struct ax_stock_inventory_member* roots, uint32_t root_count,
                             const struct ax_stock_tree_member* tree, uint32_t count,
                             struct ax_stock_tree_workspace* work, uint8_t output[32]) {
  if ((!roots && root_count) || !tree || !count || !work || !output ||
      root_count > AX_ARCHIVE_V2_MAX_FILES - 2u ||
      count > AX_ARCHIVE_V2_MAX_FILES - 2u - root_count)
    return AX_REMOVAL_E_ARGUMENT;
  uint32_t total = root_count + count;
  if (overlap(roots, root_count * sizeof(*roots), work, sizeof(*work)) ||
      overlap(roots, root_count * sizeof(*roots), output, 32) ||
      overlap(tree, count * sizeof(*tree), work, sizeof(*work)) ||
      overlap(tree, count * sizeof(*tree), output, 32) || overlap(work, sizeof(*work), output, 32))
    return AX_REMOVAL_E_ARGUMENT;
  /* Validate pointed lengths before overlap arithmetic or scratch mutation. */
  for (uint32_t i = 0; i < total; ++i) {
    const struct ax_stock_inventory_member* m = item(roots, root_count, tree, i);
    int32_t status = member_valid(m, i >= root_count);
    if (status)
      return status;
    if (metadata_overlap(m, work, sizeof(*work)) || metadata_overlap(m, output, 32))
      return AX_REMOVAL_E_ARGUMENT;
  }
  for (uint32_t i = 0; i < count; ++i) {
    const struct ax_stock_tree_member* t = tree + i;
    uint32_t parent_cluster = 0;
    if (t->parent_index != AX_STOCK_TREE_ROOT) {
      if (t->parent_index >= i || !directory(&tree[t->parent_index].member) ||
          t->member.slots[0].index + 1u - t->member.slot_count < 2u)
        return AX_REMOVAL_E_FORMAT;
      parent_cluster = cluster(tree[t->parent_index].member.slots[0].raw);
    }
    uint32_t depth = directory(&t->member), ancestor = t->parent_index;
    while (ancestor != AX_STOCK_TREE_ROOT) {
      if (++depth > 4)
        return AX_REMOVAL_E_FORMAT;
      ancestor = tree[ancestor].parent_index;
    }
    if (t->parent_index == AX_STOCK_TREE_ROOT && !directory(&t->member))
      return AX_REMOVAL_E_FORMAT;
    if (directory(&t->member)) {
      if (!dot_valid(&t->dot, 0, cluster(t->member.slots[0].raw)) ||
          !dot_valid(&t->dotdot, 1, parent_cluster))
        return AX_REMOVAL_E_FORMAT;
    } else if (!zero(&t->dot, sizeof(t->dot)) || !zero(&t->dotdot, sizeof(t->dotdot))) {
      return AX_REMOVAL_E_FORMAT;
    }
  }
  for (uint32_t i = 0; i < total; ++i) {
    const struct ax_stock_inventory_member* a = item(roots, root_count, tree, i);
    for (uint32_t j = 0; j < i; ++j) {
      const struct ax_stock_inventory_member* b = item(roots, root_count, tree, j);
      if (same_scope(tree, root_count, i, j)) {
        uint32_t a_start = a->slots[0].index + 1u - a->slot_count;
        uint32_t b_start = b->slots[0].index + 1u - b->slot_count;
        if (a_start <= b->slots[0].index && b_start <= a->slots[0].index)
          return AX_REMOVAL_E_CONFLICT;
        int32_t status = name_collision(a, b);
        if (status)
          return status;
      }
    }
    for (uint32_t x = 0; x < all_slot_count(a); ++x)
      for (uint32_t j = 0; j <= i; ++j) {
        const struct ax_stock_inventory_member* b = item(roots, root_count, tree, j);
        uint32_t bound = j == i ? x : all_slot_count(b);
        for (uint32_t y = 0; y < bound; ++y)
          if (token_equal(all_slot(roots, root_count, tree, i, x),
                          all_slot(roots, root_count, tree, j, y)))
            return AX_REMOVAL_E_CONFLICT;
      }
  }
  for (uint32_t i = 0; i < sizeof(work->visited); ++i)
    work->visited[i] = 0;
  for (uint32_t i = 0; i < total; ++i) {
    const struct ax_stock_inventory_member* m = item(roots, root_count, tree, i);
    for (uint32_t j = 0; j < m->link_count; ++j) {
      uint32_t n = m->links[j].cluster, at = n / 8u;
      uint8_t mask = (uint8_t)(1u << (n & 7u));
      if (work->visited[at] & mask)
        return AX_REMOVAL_E_CONFLICT;
      work->visited[at] |= mask;
    }
  }
  struct ax_sha256 hash;
  uint8_t result[32];
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, "AXTREE01", 8);
  hash_word(&hash, root_count);
  hash_word(&hash, count);
  for (uint32_t i = 0; i < root_count; ++i)
    hash_member(&hash, roots + i);
  for (uint32_t i = 0; i < count; ++i) {
    hash_word(&hash, tree[i].parent_index);
    hash_member(&hash, &tree[i].member);
    if (directory(&tree[i].member)) {
      hash_slot(&hash, &tree[i].dot, 0);
      hash_slot(&hash, &tree[i].dotdot, 0);
    }
  }
  ax_sha256_end(&hash, result);
  for (uint32_t i = 0; i < 32; ++i)
    output[i] = result[i];
  return 0;
}
