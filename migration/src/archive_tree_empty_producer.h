/* Optional-helper empty scopes use the original cache/FAT services, never a
 * fabricated directory descriptor. No transport callback runs under the FS
 * lease. Each bounded output window is rechecked by a complete fresh proof;
 * an interrupted or changed scope therefore cannot finish an archive. */
static struct ax_archive_empty tree_empty_owner;
static struct ax_archive_tree_empty_scope tree_empty_scope;
static uint8_t tree_empty_visited[AX_ARCHIVE_EMPTY_VISITED_BYTES];

static void tree_empty_begin(struct tree_producer_node* n) {
  if (tree_empty_owner.initialized &&
      (!tree_empty_owner.closed || tree_empty_owner.scope_live || tree_empty_owner.cache.live ||
       tree_empty_owner.poisoned || tree_empty_owner.cache.poisoned))
    ax_archive_owner_uncertain(AX_E_IO);
  clear(&tree_empty_owner, sizeof tree_empty_owner);
  tree_take();
  struct ax_archive_directory_state root;
  tree_state(0, &root);
  int status = ax_archive_empty_begin_locked(&tree_empty_owner, n->path, n->scope.first_cluster,
                                             n->scope.parent_cluster, tree_empty_visited);
  if (status)
    ax_archive_owner_uncertain(status);
}

/* Return one only for a complete double-read empty proof. A known live slot
 * permits a certain close, followed by the ordinary FindFirst path. A failed
 * read, ambiguous close or changed pool never takes that fallback. */
static int tree_empty_classify(struct tree_producer_node* n) {
  tree_empty_begin(n);
  for (uint32_t step = 0; step < 5u * AX_ARCHIVE_TREE_MAX_SLOTS + 8u; ++step) {
    struct ax_archive_v2_slot slot;
    uint32_t present = 0;
    int status = ax_archive_empty_step_locked(&tree_empty_owner, &slot, &present);
    if (status)
      ax_archive_owner_uncertain(status);
    if (tree_empty_owner.nonempty) {
      if (!present || tree_empty_owner.event_kind != 3u)
        ax_archive_owner_uncertain(AX_E_IO);
      status = ax_archive_empty_close_locked(&tree_empty_owner);
      if (status)
        ax_archive_owner_uncertain(status);
      tree_give();
      return 0;
    }
    if (tree_empty_owner.closed) {
      status = ax_archive_empty_finish_locked(&tree_empty_owner, &tree_empty_scope.proof);
      if (status)
        ax_archive_owner_uncertain(status);
      tree_give();
      return 1;
    }
  }
  ax_archive_owner_uncertain(AX_E_RANGE);
}

static void tree_empty_raw(uint8_t* data, const struct ax_archive_v2_slot* slot) {
  tree_put(data, slot->index);
  tree_put(data + 4, slot->token_low);
  tree_put(data + 8, slot->token_high);
  tree_copy(data + 12, slot->raw, 32);
}

static uint32_t tree_empty_window(struct tree_producer_node* n, uint32_t kind, uint32_t start) {
  uint32_t width = kind == 21u ? 8u : AX_ARCHIVE_TREE_RAW_BYTES;
  uint32_t capacity = sizeof frame.data / width, seen = 0, saved = 0;
  tree_empty_begin(n);
  for (uint32_t step = 0; step < 5u * AX_ARCHIVE_TREE_MAX_SLOTS + 8u; ++step) {
    struct ax_archive_v2_slot slot;
    uint32_t present = 0;
    int status = ax_archive_empty_step_locked(&tree_empty_owner, &slot, &present);
    if (status || tree_empty_owner.nonempty)
      ax_archive_owner_uncertain(status ? status : AX_E_IO);
    uint32_t wanted = kind == 21u
                          ? tree_empty_owner.event_kind == 2u && tree_empty_owner.event_pass == 0u
                          : present && tree_empty_owner.event_kind == 1u &&
                                tree_empty_owner.event_pass == (kind == 17u ? 1u : 2u);
    if (wanted) {
      if (seen >= start && saved < capacity) {
        uint8_t* data = frame.data + saved * width;
        if (kind == 21u) {
          tree_put(data, tree_empty_owner.event_cluster);
          tree_put(data + 4, tree_empty_owner.event_next);
        } else {
          if (slot.index != seen)
            ax_archive_owner_uncertain(AX_E_IO);
          tree_empty_raw(data, &slot);
        }
        ++saved;
      }
      ++seen;
    }
    if (tree_empty_owner.closed) {
      struct ax_archive_empty_proof proof;
      status = ax_archive_empty_finish_locked(&tree_empty_owner, &proof);
      uint32_t expected =
          kind == 21u ? tree_empty_scope.proof.chain_count : tree_empty_scope.proof.eof_index + 1u;
      if (status || !equal(&proof, &tree_empty_scope.proof, sizeof proof) || seen != expected ||
          !saved || start >= expected || saved > expected - start)
        ax_archive_owner_uncertain(status ? status : AX_E_IO);
      tree_give();
      return saved;
    }
  }
  ax_archive_owner_uncertain(AX_E_RANGE);
}

static int tree_empty_emit(struct tree_producer_node* n, uint32_t depth) {
  uint32_t bytes = 0;
  const struct ax_archive_tree_scope* parent = &tree_nodes[depth - 1u].scope;
  int status =
      ax_archive_tree_empty_encode(parent, n->identity, n->identity_bytes, &tree_empty_scope.proof,
                                   frame.data, sizeof frame.data, &bytes);
  if (!status)
    status = ax_archive_tree_empty_decode(frame.data, bytes, parent, n->identity, n->identity_bytes,
                                          &tree_empty_scope);
  if (!status)
    status = emit(19, tree_empty_scope.id, bytes, 0, bytes, 1);
  ax_archive_tree_empty_digest_begin(&n->before, &tree_empty_scope);
  ax_archive_tree_empty_digest_begin(&n->after, &tree_empty_scope);
  const uint32_t kinds[3] = {21u, 17u, 18u};
  for (uint32_t pass = 0; !status && pass < 3u; ++pass) {
    uint32_t kind = kinds[pass], width = kind == 21u ? 8u : AX_ARCHIVE_TREE_RAW_BYTES;
    uint32_t total =
        kind == 21u ? tree_empty_scope.proof.chain_count : tree_empty_scope.proof.eof_index + 1u;
    for (uint32_t at = 0; !status && at < total;) {
      uint32_t count = tree_empty_window(n, kind, at);
      for (uint32_t i = 0; !status && i < count; ++i) {
        /* Forward copy is safe: the destination precedes every unread record.
         * emit changes only the frame header, never the buffered payload. */
        tree_copy(frame.data, frame.data + i * width, width);
        if (kind != 21u)
          status = ax_archive_tree_empty_digest_add(kind == 17u ? &n->before : &n->after,
                                                    &tree_empty_scope, frame.data, width);
        if (!status)
          status = emit(kind, tree_empty_scope.id, width, at + i, width, 0);
      }
      at += count;
    }
  }
  if (!status)
    status = ax_archive_tree_empty_end_encode(&tree_empty_scope, &n->before, &n->after, frame.data,
                                              sizeof frame.data, &bytes);
  return status ? status : emit(20, tree_empty_scope.id, bytes, 0, bytes, 0);
}
