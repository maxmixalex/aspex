/* SPDX-License-Identifier: MIT. C++ caller of independently C-compiled SDK archives. */
#include "aspex_unicode.h"
#include "ax_mathedit.h"
#include <string.h>

static_assert(sizeof(axm_node) == 42, "C++ must match the pinned ARM C archive enum ABI");

namespace {
struct Slot {
  alignas(8) unsigned char bytes[2048];
  bool used;
};
Slot slots[16];
bool reject, invalid_release;
unsigned outstanding;

void* allocate(void*, size_t bytes) {
  if (!reject && bytes <= sizeof(slots[0].bytes))
    for (auto& slot : slots)
      if (!slot.used) {
        slot.used = true;
        ++outstanding;
        return slot.bytes;
      }
  return nullptr;
}
void release(void*, void* allocation) {
  for (auto& slot : slots)
    if (allocation == slot.bytes && slot.used) {
      slot.used = false;
      --outstanding;
      return;
    }
  invalid_release = true;
}
} // namespace

#define CHECK(expression)                                                                          \
  do {                                                                                             \
    if (!(expression))                                                                             \
      return __LINE__;                                                                             \
  } while (0)

extern "C" int axm_cpp_contract_entry(void) {
  axm_node nodes[8]{};
  axm_tree tree{};
  CHECK(axm_init(&tree, nodes, 8) == AXM_OK);
  CHECK(axm_insert(&tree, '2') == AXM_OK);
  char output[256], checkpoint[512];
  CHECK(axm_serialize(&tree, output, sizeof(output)) == AXM_OK && !strcmp(output, "2"));
  axd_document document{};
  axd_node parsed[8]{};
  CHECK(axd_parse(&document, "1/2", 3, parsed, 8) == AXD_OK);
  CHECK(axd_extract(&document, document.root, output, sizeof(output)) == AXD_OK &&
        !strcmp(output, "1/2"));
  const axme_allocator memory{nullptr, allocate, release};
  axme_editor editor{};
  CHECK(axme_init(&editor, &memory, 16, 64) == AXM_OK);
  axme_history_limit(&editor, 1);
  const char* source = "sum(k,k,1,3)";
  CHECK(axme_load(&editor, source, strlen(source), 0) == AXM_OK);
  CHECK(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), nullptr) == AXM_OK &&
        !strcmp(output, "sum(k,1,3,k)"));
  reject = true;
  CHECK(axme_power(&editor, "2") == AXM_FULL);
  reject = false;
  CHECK(axme_export(&editor, AXME_SOURCE, output, sizeof(output), nullptr) == AXM_OK &&
        !strcmp(output, source));
  CHECK(axme_load(&editor, "1", 1, 0) == AXM_OK);
  CHECK(axme_wrap(&editor, AXM_FRACTION) == AXM_OK);
  size_t needed = 0;
  CHECK(axme_checkpoint_export(&editor, checkpoint, sizeof(checkpoint), &needed) == AXM_OK &&
        needed > 1);
  CHECK(axme_checkpoint_import(&editor, checkpoint, needed - 1) == AXM_OK);
  CHECK(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), nullptr) == AXM_INVALID);
  CHECK(axme_insert(&editor, "3", 1) == AXM_OK && axme_layout(&editor) == AXM_OK);
  CHECK(axme_undo(&editor) == AXM_OK && axme_redo(&editor) == AXM_OK);
  source = "unparsed{value}";
  CHECK(axme_load(&editor, source, strlen(source), 0) == AXME_FALLBACK);
  CHECK(axme_export(&editor, AXME_SOURCE, output, sizeof(output), nullptr) == AXM_OK &&
        !strcmp(output, source));
  CHECK(axme_load(&editor, "list(1)", 7, 0) == AXM_OK);
  output[0] = 'X';
  output[1] = 0;
  CHECK(axme_export(&editor, AXME_EIGENMATH, output, sizeof(output), nullptr) == AXM_UNSUPPORTED &&
        !strcmp(output, "X"));
  CHECK(axme_export(&editor, AXME_ASPEX_EIGENMATH, output, sizeof(output), nullptr) == AXM_OK &&
        !strcmp(output, "list(1)"));
  source = "system(eq(x,2))";
  CHECK(axme_load(&editor, source, strlen(source), 0) == AXM_OK);
  CHECK(axme_solve(&editor) == AXM_OK && axme_undo(&editor) == AXM_OK);
  CHECK(axme_export(&editor, AXME_SOURCE, output, sizeof(output), nullptr) == AXM_OK &&
        !strcmp(output, source));
  CHECK(axme_redo(&editor) == AXM_OK && axme_insert(&editor, "x", 1) == AXM_OK);
  CHECK(axme_export(&editor, AXME_ASPEX_EIGENMATH, output, sizeof(output), nullptr) == AXM_OK &&
        !strcmp(output, "solve(vector(((x)-(2))),vector(x))"));
  CHECK(axme_load(&editor, "list(1)", 7, 0) == AXM_OK);
  ax_u32 scalar = 0, consumed = 0, written = 0;
  const char pi[] = "\xcf\x80";
  CHECK(aspex_utf8_decode(pi, 2, &scalar, &consumed) == AX_OK && scalar == 0x3c0 && consumed == 2);
  ax_u16 utf16[1]{};
  CHECK(aspex_utf8_to_utf16(pi, 2, utf16, 1, &written) == AX_OK && written == 1 &&
        utf16[0] == 0x3c0);
  CHECK(aspex_utf16_to_utf8(utf16, 1, output, sizeof(output), &written) == AX_OK && written == 2 &&
        output[0] == pi[0] && output[1] == pi[1]);
  CHECK(axme_insert(&editor, pi, 2) == AXM_UNSUPPORTED);
  CHECK(axme_export(&editor, AXME_SOURCE, output, sizeof(output), nullptr) == AXM_OK &&
        !strcmp(output, "list(1)"));
  axme_destroy(&editor);
  CHECK(!outstanding && !invalid_release);
  return 0;
}
