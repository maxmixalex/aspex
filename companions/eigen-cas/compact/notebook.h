/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_NOTEBOOK_H
#define EIGEN_COMPACT_NOTEBOOK_H
#include "phase.h"
#include "aspex_paged.h"

/* Eight complete successful calculations, plus a separate commit slot.
 * Payloads are ordinary source text, never engine pointers or heap images.
 * The complete owner lives only in the UI overlay. */
#define CAS_NOTEBOOK_COUNT 8u
#define CAS_NOTEBOOK_SLOT_BYTES                                                                    \
  ((24u + CAS_EXPRESSION_BYTES + CAS_ANSWER_BYTES + CAS_SESSION_BYTES + 511u) & ~511u)
#define CAS_NOTEBOOK_LOGICAL_BYTES ((CAS_NOTEBOOK_COUNT + 1u) * CAS_NOTEBOOK_SLOT_BYTES)
struct cas_notebook_record {
  uint32_t slot, expression_crc, expression_bytes;
};
struct cas_notebook {
  struct axp_store* store;
  const struct ax_api* api;
  void* pending_release;
  struct cas_notebook_record records[CAS_NOTEBOOK_COUNT];
  uint32_t count, staging, generation;
};
/* Missing information/transient service, unknown capacity, host ownership,
 * dirty volume or insufficient FAT space leaves this feature unavailable.
 * Always close a nonempty owner after any result. */
ax_status cas_notebook_open(struct cas_notebook*, const struct ax_api*);
ax_status cas_notebook_append(struct cas_notebook*, const struct cas_view*, const char* session);
/* Persistent dual slots contain only the committed source records. Each UI
 * entry rebuilds a new transient page store; close discards its cache and
 * temporary file before the next engine phase. */
ax_status cas_notebook_load(struct cas_notebook*, const struct ax_api*);
ax_status cas_notebook_save(struct cas_notebook*);
/* A complete record is read and checked before changing either output. The
 * current variables change only when restore_variables is explicitly true.
 * A missing expression returns NOT_FOUND and preserves every output byte. */
ax_status cas_notebook_recall(struct cas_notebook*, const char* expression, struct cas_view*,
                              char* session, unsigned restore_variables);
ax_status cas_notebook_recall_at(struct cas_notebook*, uint32_t ordinal, struct cas_view*,
                                 char* session, unsigned restore_variables);
ax_status cas_notebook_history(struct cas_notebook*, struct history*);
/* Validate the complete record before borrowing one full input/result at a
 * time. The callback may render/copy it only for its duration. No live draft,
 * session, or persistent preview cache is modified. */
ax_status cas_notebook_preview(struct cas_notebook*, uint32_t ordinal, void* context,
                               void (*paint)(void*, unsigned part, const char* source));
ax_status cas_notebook_close(struct cas_notebook*);
#endif
