/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "session.h"
#include "workspace.h"
#include "aspex_sdk.h"
#include "draft.h"
#include "persistence.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static FILE* opened;
static int failed_close, failed_write, fail_read_at, fail_write_at, read_calls, write_calls;
static ax_i32 open_named(void* context, const char* name, ax_u32 mode) {
  (void)context;
  assert(!opened);
  opened = fopen(name, mode == AX_FILE_READ ? "rb" : "wb");
  return opened ? 1 : AX_E_NOT_FOUND;
}
static ax_i32 read_file(void* context, ax_i32 file, void* buffer, ax_u32 count) {
  (void)context;
  assert(file == 1 && opened);
  if (++read_calls == fail_read_at)
    return AX_E_IO;
  if (count > 3)
    count = 3;
  size_t read = fread(buffer, 1, count, opened);
  return ferror(opened) ? AX_E_IO : (ax_i32)read;
}
static ax_i32 write_file(void* context, ax_i32 file, const void* buffer, ax_u32 count) {
  (void)context;
  assert(file == 1 && opened);
  if (++write_calls == fail_write_at || failed_write)
    return AX_E_IO;
  if (count > 5)
    count = 5;
  size_t wrote = fwrite(buffer, 1, count, opened);
  return ferror(opened) ? AX_E_IO : (ax_i32)wrote;
}
static ax_status close_file(void* context, ax_i32 file) {
  (void)context;
  assert(file == 1 && opened);
  int failed = fclose(opened);
  opened = NULL;
  return failed || failed_close ? AX_E_IO : AX_OK;
}
static const struct ax_api api = {.file_open_named = open_named,
                                  .file_read = read_file,
                                  .file_write = write_file,
                                  .file_close = close_file};
const struct ax_api* aspex_api(void) {
  return &api;
}
static unsigned phase_started, phase_ended, phase_cleanup_failure;
int cas_runtime_begin(const struct ax_api* candidate) {
  assert(candidate == &api && !opened);
  ++phase_started;
  return 0;
}
unsigned cas_runtime_end(void) {
  assert(!opened);
  ++phase_ended;
  return phase_cleanup_failure;
}
static void draft_transport(void) {
  static struct cas_view original, recovered;
  static char original_expression[CAS_EXPRESSION_BYTES], recovered_expression[CAS_EXPRESSION_BYTES];
  static char original_checkpoint[CAS_MATH_CHECKPOINT_BYTES];
  static char recovered_checkpoint[CAS_MATH_CHECKPOINT_BYTES];
  recovered.math_checkpoint = recovered_checkpoint;
  recovered.expression = recovered_expression;
  recovered.expression_capacity = CAS_EXPRESSION_BYTES;
  original = (struct cas_view){.natural = 1,
                               .expression = original_expression,
                               .expression_capacity = CAS_EXPRESSION_BYTES,
                               .math_checkpoint = original_checkpoint,
                               .input_flags = 3,
                               .result_valid = 1,
                               .answer_approximate = 1,
                               .answer_is_ans = 1,
                               .error_active = 1,
                               .matrix_rows = 3,
                               .matrix_columns = 4,
                               .answer_page = 2};
  /* Transport is deliberately independent of AST decoding. The UI tests use
   * real AXME checkpoints; here all payload extents and late corruption matter. */
  for (unsigned i = 0; i < 375; ++i)
    original.expression[i] = (char)('0' + i % 10);
  original.cursor = 375;
  for (unsigned i = 0; i < CAS_ANSWER_BYTES - 1; ++i)
    original.answer[i] = (char)('0' + (i + 7) % 10);
  for (unsigned i = 0; i < CAS_MATH_CHECKPOINT_BYTES - 1; ++i)
    original.math_checkpoint[i] = (char)('A' + i % 26);
  original.math_checkpoint_bytes = CAS_MATH_CHECKPOINT_BYTES - 1;
  assert(cas_draft_load(&recovered, 1) == 0);
  assert(!cas_draft_stage(&original, 1));
  memset(&recovered, 0xcc, sizeof(recovered));
  memset(recovered_expression, 0xcc, sizeof(recovered_expression));
  recovered.math_checkpoint = recovered_checkpoint;
  recovered.expression = recovered_expression;
  recovered.expression_capacity = CAS_EXPRESSION_BYTES;
  assert(cas_draft_load(&recovered, 1) == 1);
  assert(!strcmp(original.expression, recovered.expression) &&
         !strcmp(original.answer, recovered.answer) &&
         !strcmp(original.math_checkpoint, recovered.math_checkpoint) && recovered.cursor == 375 &&
         recovered.natural == 1 && recovered.result_valid == 1 && recovered.input_flags == 3 &&
         recovered.matrix_rows == 3 && recovered.matrix_columns == 4 &&
         recovered.answer_page == 2 && recovered.answer_approximate == 1 &&
         recovered.answer_is_ans == 1 && recovered.error_active == 1 &&
         recovered.error_offset == UINT32_MAX && recovered.evaluation_mode == CAS_EVAL_EXACT &&
         recovered.math_checkpoint_bytes == CAS_MATH_CHECKPOINT_BYTES - 1);
  assert(!cas_draft_stage(&original, 1));
  original.expression[0] = '9';
  assert(!cas_draft_stage(&original, 2));
  /* An uncommitted next draft never changes which session generation loads. */
  assert(cas_draft_load(&recovered, 1) == 1 && recovered.expression[0] == '0');
  assert(cas_draft_load(&recovered, 2) == 1 && recovered.expression[0] == '9');
  assert(cas_draft_load(&recovered, 4) == -1); /* Same slot, wrong generation. */
  for (unsigned fail = 1; fail <= 20; ++fail) {
    read_calls = write_calls = 0;
    fail_write_at = (int)(fail * 7u);
    assert(cas_draft_stage(&original, 3) == -1 && !opened);
    fail_write_at = 0;
    assert(cas_draft_load(&recovered, 2) == 1 && recovered.expression[0] == '9');
  }
  assert(!cas_draft_stage(&original, 3));
  for (unsigned fail = 1; fail <= 20; ++fail) {
    read_calls = 0;
    fail_read_at = (int)(fail * 11u);
    memset(&recovered, 0xcc, sizeof(recovered));
    memset(recovered_expression, 0xcc, sizeof(recovered_expression));
    recovered.math_checkpoint = recovered_checkpoint;
    recovered.expression = recovered_expression;
    recovered.expression_capacity = CAS_EXPRESSION_BYTES;
    assert(cas_draft_load(&recovered, 3) == -1 && !opened);
    assert((unsigned char)recovered.expression[0] == 0xcc); /* Validation precedes copy. */
    fail_read_at = 0;
  }
  FILE* file = fopen("editor2.1.cas", "r+b");
  assert(file && !fseek(file, 6000, SEEK_SET));
  int byte = fgetc(file);
  assert(byte != EOF && !fseek(file, -1, SEEK_CUR) && fputc(byte ^ 1, file) != EOF &&
         !fclose(file));
  assert(cas_draft_load(&recovered, 3) == -1 && cas_draft_load(&recovered, 2) == 1);
  assert(!cas_draft_stage(&original, 3));
  file = fopen("editor2.1.cas", "ab");
  assert(file && fputc('!', file) != EOF && !fclose(file));
  assert(cas_draft_load(&recovered, 3) == -1);
  failed_close = 1;
  assert(cas_draft_stage(&original, 3) == -1 && !opened);
  failed_close = 0;
  assert(cas_draft_load(&recovered, 2) == 1);
  original.natural = 0;
  original.expression[0] = '5';
  assert(!cas_draft_stage(&original, 3) && cas_draft_load(&recovered, 3) == 1);
  assert(!recovered.natural && !recovered.math_checkpoint_bytes && !recovered.math_checkpoint[0]);
  original.cursor = CAS_EXPRESSION_BYTES;
  assert(cas_draft_stage(&original, 4) == -1);
  puts("editor draft: long payloads, generation binding, inactive-slot failures, CRC/EOF and short "
       "I/O PASS");
}
static uint32_t checksum(const unsigned char* data, size_t size) {
  uint32_t crc = UINT32_MAX;
  for (size_t i = 0; i < size; ++i) {
    crc ^= data[i];
    for (unsigned bit = 0; bit < 8; ++bit)
      crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
  }
  return ~crc;
}
static void word(unsigned char* data, uint32_t value) {
  for (unsigned i = 0; i < 4; ++i)
    data[i] = (unsigned char)(value >> (8u * i));
}
static void session_migration(void) {
  assert(!remove("session2.0.cas") && !remove("session2.1.cas"));
  const char old_text[] = "a=quote(7)\n";
  unsigned char old_header[20] = {'E', 'C', 'S', '1'};
  word(old_header + 4, 1);
  word(old_header + 8, 1);
  word(old_header + 12, sizeof(old_text) - 1u);
  word(old_header + 16, checksum((const unsigned char*)old_text, sizeof(old_text) - 1u));
  FILE* old = fopen("session.1.cas", "wb");
  assert(old && fwrite(old_header, 1, sizeof(old_header), old) == sizeof(old_header) &&
         fwrite(old_text, 1, sizeof(old_text) - 1u, old) == sizeof(old_text) - 1u && !fclose(old));
  char restored_checkpoint[CAS_MATH_CHECKPOINT_BYTES];
  char draft_expression[CAS_EXPRESSION_BYTES] = {0},
       restored_expression[CAS_EXPRESSION_BYTES] = {0};
  struct cas_view draft = {.natural = 0,
                           .matrix_rows = 2,
                           .matrix_columns = 2,
                           .expression = draft_expression,
                           .expression_capacity = CAS_EXPRESSION_BYTES};
  struct cas_view restored = {.math_checkpoint = restored_checkpoint,
                              .expression = restored_expression,
                              .expression_capacity = CAS_EXPRESSION_BYTES};
  strcpy(draft.expression, "old draft");
  assert(!cas_draft_stage(&draft, 1));
  unsigned char old_draft[128];
  FILE* current = fopen("editor2.1.cas", "rb");
  assert(current);
  size_t bytes = fread(old_draft, 1, sizeof(old_draft), current);
  assert(bytes > 64 && bytes < sizeof(old_draft) && !fclose(current));
  word(old_draft + 4, 1);
  word(old_draft + 60, checksum(old_draft, 60));
  old = fopen("editor.1.cas", "wb");
  assert(old && fwrite(old_draft, 1, bytes, old) == bytes && !fclose(old));
  char text[256];
  uint32_t generation = 0;
  assert(session_load(text, sizeof(text), &generation) == 1 && generation == 1 &&
         !strcmp(text, old_text));
  assert(cas_draft_load(&restored, generation) == 1 && !strcmp(restored.expression, "old draft") &&
         !restored.answer_approximate);
  strcpy(draft.expression, "matrix(vector(1))");
  draft.matrix_rows = draft.matrix_columns = 1;
  assert(!cas_draft_stage(&draft, 2));
  failed_write = 1;
  assert(session_save("new=quote(axvalue(\"1L0.\"))\n", &generation) == -1 && generation == 1);
  failed_write = 0;
  assert(session_load(text, sizeof(text), &generation) == 1 && generation == 1 &&
         !strcmp(text, old_text));
  assert(cas_draft_load(&restored, 1) == 1 && !strcmp(restored.expression, "old draft"));
  assert(!session_save("new=quote(axvalue(\"1L0.\"))\n", &generation) && generation == 2);
  assert(session_load(text, sizeof(text), &generation) == 1 && generation == 2 &&
         strstr(text, "axvalue("));
  assert(cas_draft_load(&restored, generation) == 1 && restored.matrix_rows == 1 &&
         restored.matrix_columns == 1 && !strcmp(restored.expression, draft.expression));
  /* An unchanged old reader discovers only ECS1 and its matching old draft.
   * Their entire bytes survive both a failed migration and a successful save. */
  unsigned char saved[128];
  old = fopen("session.1.cas", "rb");
  assert(old && fread(saved, 1, sizeof(saved), old) == sizeof(old_header) + sizeof(old_text) - 1u &&
         !memcmp(saved, old_header, sizeof(old_header)) &&
         !memcmp(saved + sizeof(old_header), old_text, sizeof(old_text) - 1u) && !fclose(old));
  old = fopen("editor.1.cas", "rb");
  assert(old && fread(saved, 1, sizeof(saved), old) == bytes && !memcmp(saved, old_draft, bytes) &&
         !fclose(old));
  /* Even a copied new record cannot pass the old reader's version predicate. */
  current = fopen("session2.0.cas", "rb");
  assert(current && fread(saved, 1, 20, current) == 20 &&
         (memcmp(saved, "ECS1", 4) || saved[4] != 1) && !fclose(current));
  /* Unknown future versions never replay through today's decoder. */
  current = fopen("session2.0.cas", "r+b");
  assert(current && !fseek(current, 4, SEEK_SET) && fputc(99, current) != EOF && !fclose(current));
  assert(session_load(text, sizeof(text), &generation) == 1 && generation == 1 &&
         !strcmp(text, old_text));
  puts("typed sessions: old-reader isolation, read-only migration, matching drafts, failed save "
       "and unknown-version fallback PASS");
}
static void persistence_phase(void) {
  const char* files[] = {"session2.0.cas", "session2.1.cas", "session.0.cas", "session.1.cas",
                         "editor2.0.cas",  "editor2.1.cas",  "editor.0.cas",  "editor.1.cas"};
  for (unsigned i = 0; i < sizeof(files) / sizeof(*files); ++i)
    (void)remove(files[i]);
  static char source[CAS_EXPRESSION_BYTES], checkpoint[CAS_MATH_CHECKPOINT_BYTES];
  static char definitions[CAS_SESSION_BYTES];
  struct cas_view view = {.magic = CAS_PHASE_MAGIC,
                          .version = CAS_PHASE_VERSION,
                          .bytes = sizeof(view),
                          .initialized = 1,
                          .expression = source,
                          .expression_capacity = sizeof(source),
                          .math_checkpoint = checkpoint,
                          .heap_budget = CAS_ENGINE_HEAP_BUDGET};
  struct cas_persistence state = {CAS_PHASE_VERSION, sizeof(state), sizeof(definitions), 0,
                                  CAS_PERSIST_LOAD};
  assert(cas_persistence_entry(&api, &view, definitions, &state) == 0);
  assert(!state.generation && !definitions[0] && !strcmp(source, "1/3+1/6") && view.natural);
  strcpy(definitions, "a=quote(7)\n");
  strcpy(source, "a+");
  strcpy(checkpoint, "incomplete serialized editor");
  view.math_checkpoint_bytes = (uint32_t)strlen(checkpoint);
  view.cursor = 2;
  view.heap_budget = CAS_ENGINE_HEAP_LARGE;
  strcpy(view.answer, "7\n");
  view.result_valid = 1;
  history_push(&view.command_history, "a");
  state.operation = CAS_PERSIST_SAVE;
  assert(cas_persistence_entry(&api, &view, definitions, &state) == 0);
  assert(state.generation == 1 && !view.save_failed && !strcmp(definitions, "a=quote(7)\n"));
  strcpy(source, "discard");
  memset(&view.command_history, 0, sizeof(view.command_history));
  state.operation = CAS_PERSIST_LOAD;
  assert(cas_persistence_entry(&api, &view, definitions, &state) == 0);
  assert(state.generation == 1 && !strcmp(definitions, "a=quote(7)\n") && !strcmp(source, "a+") &&
         !strcmp(checkpoint, "incomplete serialized editor") &&
         view.math_checkpoint_bytes == strlen(checkpoint) && view.cursor == 2 &&
         view.heap_budget == CAS_ENGINE_HEAP_LARGE && view.command_history.count == 1);
  strcpy(definitions, "a=quote(9)\n");
  state.operation = CAS_PERSIST_SAVE;
  failed_write = 1;
  assert(cas_persistence_entry(&api, &view, definitions, &state) == 1);
  assert(state.generation == 1 && view.save_failed && !strcmp(definitions, "a=quote(9)\n"));
  failed_write = 0;
  state.operation = CAS_PERSIST_LOAD;
  assert(cas_persistence_entry(&api, &view, definitions, &state) == 0);
  assert(state.generation == 1 && !strcmp(definitions, "a=quote(7)\n"));
  /* Engine exit can save a compact source with no logical natural checkpoint. */
  strcpy(source, "7");
  view.expression_capacity = 2;
  view.natural = view.math_checkpoint_bytes = 0;
  view.math_checkpoint = NULL;
  view.cursor = 1;
  state.operation = CAS_PERSIST_SAVE;
  assert(cas_persistence_entry(&api, &view, definitions, &state) == 0 && state.generation == 2);
  unsigned before = phase_started;
  state.bytes = 0;
  assert(cas_persistence_entry(&api, &view, definitions, &state) == AX_E_ABI &&
         phase_started == before);
  state.bytes = sizeof(state);
  state.generation = UINT32_MAX;
  assert(cas_persistence_entry(&api, &view, definitions, &state) == 1 &&
         state.generation == UINT32_MAX);
  phase_cleanup_failure = 1;
  assert(cas_persistence_entry(&api, &view, definitions, &state) == AX_E_RESOURCE);
  phase_cleanup_failure = 0;
  assert(phase_started == phase_ended && !opened);
  puts("persistence phase: real short I/O, draft/history/workspace roundtrip, failed-save "
       "preservation, compact exit, generation and cleanup guards PASS");
}
int main(void) {
  draft_transport();
  char data[4096];
  uint32_t generation = 0;
  assert(session_load(data, sizeof(data), &generation) == 0 && !data[0]);
  assert(session_save("a=7\n", &generation) == 0 && generation == 1);
  assert(session_save("a=9\n", &generation) == 0 && generation == 2);
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 2 &&
         !strcmp(data, "a=9\n"));
  FILE* file = fopen("session2.0.cas", "r+b");
  assert(file);
  assert(!fseek(file, 20, SEEK_SET));
  assert(fputc('!', file) != EOF);
  assert(!fclose(file));
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 1 &&
         !strcmp(data, "a=7\n"));
  failed_write = 1;
  assert(session_save("a=11\n", &generation) == -1 && generation == 1);
  failed_write = 0;
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 1 &&
         !strcmp(data, "a=7\n"));
  failed_close = 1;
  assert(session_save("a=13\n", &generation) == -1 && generation == 1);
  failed_close = 0;
  /* The bytes of a failed close may already be complete. Recovery accepts
   * only a complete CRC-checked record; the live receipt never advanced. */
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 2 &&
         !strcmp(data, "a=13\n"));
  file = fopen("session2.0.cas", "ab");
  assert(file);
  assert(fputc('!', file) != EOF);
  assert(!fclose(file));
  assert(session_load(data, sizeof(data), &generation) == 1 && generation == 1 &&
         !strcmp(data, "a=7\n"));
  assert(session_load(data, 2, &generation) == 0);
  generation = UINT32_MAX;
  assert(session_save("a=1\n", &generation) == -1 && generation == UINT32_MAX);
  generation = 1;
  for (unsigned i = 0; i < 100; i++) {
    assert(session_save("matrix=((1/3,2),(3,4))\n", &generation) == 0);
    uint32_t wanted = generation;
    assert(session_load(data, sizeof(data), &generation) == 1 && generation == wanted &&
           !strcmp(data, "matrix=((1/3,2),(3,4))\n"));
  }
  assert(!opened);
  /* The choice uses the same complete CRC record as variable definitions;
   * legacy files remain 32 KiB and malformed preferences cannot raise it. */
  strcpy(data, "a=quote(7)\n#H:a+1\n");
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_BUDGET &&
         !strcmp(data, "a=quote(7)\n#H:a+1\n"));
  for (unsigned i = 0; i < 2; ++i) {
    uint32_t budget = i ? CAS_ENGINE_HEAP_BUDGET : CAS_ENGINE_HEAP_LARGE;
    assert(cas_workspace_append(data, sizeof(data), budget) == 0);
    assert(session_save(data, &generation) == 0);
    memset(data, 0xcc, sizeof(data));
    assert(session_load(data, sizeof(data), &generation) == 1);
    assert(cas_workspace_restore(data) == budget && !strcmp(data, "a=quote(7)\n#H:a+1\n"));
  }
  strcpy(data, "#W:65536\na=7\n");
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_BUDGET && !strcmp(data, "a=7\n"));
  strcpy(data, "#W:49152\na=7\n#W:49152\n");
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_BUDGET && !strcmp(data, "a=7\n"));
  strcpy(data, "#W:49152");
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_BUDGET && !data[0]);
  strcpy(data, "a=7\n");
  assert(cas_workspace_append(data, 13, CAS_ENGINE_HEAP_LARGE) == -1 && !strcmp(data, "a=7\n"));
  assert(cas_workspace_append(data, 14, CAS_ENGINE_HEAP_LARGE) == 0);
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_LARGE && !strcmp(data, "a=7\n"));
  assert(cas_workspace_append(data, sizeof(data), 65536) == -1 && !strcmp(data, "a=7\n"));
  strcpy(data, "a=7");
  assert(cas_workspace_append(data, sizeof(data), CAS_ENGINE_HEAP_LARGE) == 0);
  assert(cas_workspace_restore(data) == CAS_ENGINE_HEAP_LARGE && !strcmp(data, "a=7\n"));
  char unterminated[2] = {'a', 'b'};
  assert(cas_workspace_append(unterminated, sizeof(unterminated), CAS_ENGINE_HEAP_LARGE) == -1 &&
         unterminated[0] == 'a' && unterminated[1] == 'b');
  puts("compact session: short I/O, CRC/trailing recovery, failure receipts, 100 generations PASS");
  puts("workspace: CRC persistence, legacy default, malformed/duplicate records, bounded append "
       "PASS");
  session_migration();
  persistence_phase();
  return 0;
}
