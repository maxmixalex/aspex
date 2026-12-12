/* SPDX-License-Identifier: GPL-2.0-or-later
 * Unbuffered dual-slot session I/O through the public invocation API.
 */
#include "session.h"
#include "workspace.h"
#include "aspex_sdk.h"
#include "draft.h"
#include <limits.h>
#include <string.h>
/* Typed values must never reach an older reader as ordinary function calls.
 * New records use both a distinct namespace and an explicit format version;
 * the old dual slots are read-only migration inputs and remain a downgrade
 * checkpoint. Prefer the new lineage whenever either new slot is valid. */
static const char* names[2][2] = {{"session2.0.cas", "session2.1.cas"},
                                  {"session.0.cas", "session.1.cas"}};
static unsigned restored_legacy;
int cas_workspace_append(char* data, size_t capacity, uint32_t budget) {
  if (!data || (budget != CAS_ENGINE_HEAP_BUDGET && budget != CAS_ENGINE_HEAP_LARGE))
    return -1;
  size_t length = 0;
  while (length < capacity && data[length])
    ++length;
  unsigned newline = length && data[length - 1] != '\n';
  if (length == capacity || capacity - length < 10u + newline)
    return -1;
  if (newline)
    data[length++] = '\n';
  /* Capacity above reserves all nine bytes and the terminating NUL. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(data + length, budget == CAS_ENGINE_HEAP_LARGE ? "#W:49152\n" : "#W:32768\n", 10);
  return 0;
}
uint32_t cas_workspace_restore(char* data) {
  uint32_t budget = CAS_ENGINE_HEAP_BUDGET;
  unsigned records = 0;
  char* read = data;
  char* write = data;
  while (*read) {
    char* end = strchr(read, '\n');
    end = end ? end + 1 : read + strlen(read);
    size_t bytes = (size_t)(end - read);
    if (bytes >= 3 && !memcmp(read, "#W:", 3)) {
      ++records;
      budget = bytes == 9 && !memcmp(read, "#W:49152\n", 9) ? CAS_ENGINE_HEAP_LARGE
                                                            : CAS_ENGINE_HEAP_BUDGET;
    } else {
      /* Both ranges belong to the same terminated buffer; write never exceeds read. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memmove(write, read, bytes);
      write += bytes;
    }
    read = end;
  }
  *write = 0;
  return records == 1 ? budget : CAS_ENGINE_HEAP_BUDGET;
}
static uint32_t crc(const unsigned char* s, size_t n) {
  uint32_t c = ~0u;
  for (size_t i = 0; i < n; ++i) {
    c ^= s[i];
    for (unsigned j = 0; j < 8; ++j)
      c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
  }
  return ~c;
}
static uint32_t u32(const unsigned char* p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static void put32(unsigned char* p, uint32_t n) {
  for (unsigned i = 0; i < 4; ++i)
    p[i] = (unsigned char)(n >> (i * 8));
}
static int read_exact(const struct ax_api* api, ax_i32 file, void* data, size_t bytes) {
  unsigned char* p = data;
  while (bytes) {
    ax_u32 request = bytes > 4096 ? 4096 : (ax_u32)bytes;
    ax_i32 received = api->file_read(api->context, file, p, request);
    if (received <= 0 || (ax_u32)received > request)
      return 0;
    p += received;
    bytes -= (ax_u32)received;
  }
  return 1;
}
static int write_exact(const struct ax_api* api, ax_i32 file, const void* data, size_t bytes) {
  const unsigned char* p = data;
  while (bytes) {
    ax_u32 request = bytes > 4096 ? 4096 : (ax_u32)bytes;
    ax_i32 written = api->file_write(api->context, file, p, request);
    if (written <= 0 || (ax_u32)written > request)
      return 0;
    p += written;
    bytes -= (ax_u32)written;
  }
  return 1;
}
static int read_slot(unsigned legacy, unsigned slot, char* data, size_t cap, uint32_t* generation) {
  const struct ax_api* api = aspex_api();
  unsigned char h[20], trailing;
  ax_i32 file = api->file_open_named(api->context, names[legacy][slot], AX_FILE_READ);
  if (file < 0)
    return 0;
  int valid = read_exact(api, file, h, sizeof(h)) && !memcmp(h, legacy ? "ECS1" : "ECS2", 4) &&
              u32(h + 4) == (legacy ? 1u : 2u);
  uint32_t n = valid ? u32(h + 12) : 0;
  valid = valid && u32(h + 8) > 0 && (u32(h + 8) & 1u) == slot && n < cap;
  if (valid)
    valid = read_exact(api, file, data, n) && crc((const unsigned char*)data, n) == u32(h + 16) &&
            api->file_read(api->context, file, &trailing, 1) == 0;
  if (api->file_close(api->context, file) != AX_OK)
    valid = 0;
  if (!valid)
    return 0;
  data[n] = 0;
  *generation = u32(h + 8);
  return 1;
}
int session_load(char* data, size_t cap, uint32_t* generation) {
  if (!data || !cap || !generation || !aspex_api())
    return -1;
  restored_legacy = 0;
  for (unsigned legacy = 0; legacy < 2; ++legacy) {
    uint32_t a = 0, b = 0;
    int av = read_slot(legacy, 0, data, cap, &a), bv = read_slot(legacy, 1, data, cap, &b);
    unsigned chosen = bv && (!av || b > a) ? 1u : 0u;
    if (av || bv) {
      if (!read_slot(legacy, chosen, data, cap, generation))
        return -1;
      restored_legacy = legacy;
      return 1;
    }
  }
  data[0] = 0;
  *generation = 0;
  return 0;
}
int session_save(const char* data, uint32_t* generation) {
  const struct ax_api* api = aspex_api();
  if (!data || !generation || *generation == UINT32_MAX || !api)
    return -1;
  size_t n = strlen(data);
  if (n > UINT32_MAX)
    return -1;
  uint32_t next = *generation + 1u;
  unsigned char h[20];
  /* Four constant bytes within the twenty-byte local header. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(h, "ECS2", 4);
  put32(h + 4, 2);
  put32(h + 8, next);
  put32(h + 12, (uint32_t)n);
  put32(h + 16, crc((const unsigned char*)data, n));
  ax_i32 file = api->file_open_named(api->context, names[0][next & 1u], AX_FILE_WRITE);
  if (file < 0)
    return -1;
  int ok = write_exact(api, file, h, sizeof(h)) && write_exact(api, file, data, n);
  /* No buffered FILE exists: every byte has already crossed file_write. */
  if (api->file_close(api->context, file) != AX_OK)
    ok = 0;
  if (ok) {
    *generation = next;
    restored_legacy = 0;
  }
  return ok ? 0 : -1;
}

static const char* draft_names[2][2] = {{"editor2.0.cas", "editor2.1.cas"},
                                        {"editor.0.cas", "editor.1.cas"}};
static uint32_t crc_step(uint32_t value, const unsigned char* data, size_t bytes) {
  for (size_t i = 0; i < bytes; ++i) {
    value ^= data[i];
    for (unsigned bit = 0; bit < 8; ++bit)
      value = (value >> 1) ^ (0xedb88320u & (0u - (value & 1u)));
  }
  return value;
}
static size_t bounded_length(const char* data, size_t capacity) {
  size_t n = 0;
  while (n < capacity && data[n])
    ++n;
  return n;
}
static int draft_read(unsigned legacy, uint32_t generation, struct cas_view* view,
                      const unsigned char* expected) {
  const struct ax_api* api = aspex_api();
  if (!api || !generation || (view && !view->math_checkpoint))
    return -1;
  ax_i32 file =
      api->file_open_named(api->context, draft_names[legacy][generation & 1u], AX_FILE_READ);
  if (file < 0)
    return 0;
  unsigned char header[64], buffer[512];
  int valid = read_exact(api, file, header, sizeof(header)) && !memcmp(header, "ECED", 4) &&
              (legacy ? (u32(header + 4) == 1 || u32(header + 4) == 2) : u32(header + 4) == 3) &&
              u32(header + 8) == generation && u32(header + 60) == crc(header, 60) &&
              (!expected || !memcmp(header, expected, sizeof(header)));
  uint32_t lengths[3] = {0, 0, 0};
  if (valid) {
    for (unsigned i = 0; i < 3; ++i)
      lengths[i] = u32(header + 12 + 4 * i);
    valid = lengths[0] < CAS_EXPRESSION_BYTES && lengths[1] < CAS_ANSWER_BYTES &&
            lengths[2] < CAS_MATH_CHECKPOINT_BYTES && u32(header + 24) <= lengths[0] &&
            u32(header + 28) <= 1 && u32(header + 32) <= (u32(header + 4) == 1 ? 7u : 63u) &&
            u32(header + 36) <= 1 && u32(header + 40) >= (legacy ? 2u : 1u) &&
            u32(header + 40) <= 6 && u32(header + 44) >= (legacy ? 2u : 1u) &&
            u32(header + 44) <= 6 && u32(header + 48) <= 1 &&
            u32(header + 52) <= CAS_ANSWER_BYTES && (u32(header + 28) || !lengths[2]);
  }
  char* outputs[3] = {view ? view->expression : NULL, view ? view->answer : NULL,
                      view ? view->math_checkpoint : NULL};
  uint32_t value = ~0u;
  for (unsigned part = 0; valid && part < 3; ++part) {
    uint32_t offset = 0;
    while (valid && offset < lengths[part]) {
      uint32_t bytes = lengths[part] - offset;
      if (bytes > sizeof(buffer))
        bytes = sizeof(buffer);
      valid = read_exact(api, file, buffer, bytes) && !memchr(buffer, 0, bytes);
      if (valid) {
        value = crc_step(value, buffer, bytes);
        if (outputs[part])
          /* lengths[part] was checked against this exact output; bytes fits
           * the local chunk and its remaining suffix. */
          // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
          memcpy(outputs[part] + offset, buffer, bytes);
        offset += bytes;
      }
    }
    if (valid && outputs[part])
      outputs[part][lengths[part]] = 0;
  }
  valid = valid && ~value == u32(header + 56) && api->file_read(api->context, file, buffer, 1) == 0;
  if (api->file_close(api->context, file) != AX_OK)
    valid = 0;
  if (!valid)
    return -1;
  if (view) {
    view->math_checkpoint_bytes = lengths[2];
    view->cursor = u32(header + 24);
    view->natural = u32(header + 28);
    view->input_flags = (uint8_t)(u32(header + 32) & 7u);
    view->answer_approximate = (u32(header + 32) >> 3) & 1u;
    view->answer_is_ans = (u32(header + 32) >> 4) & 1u;
    view->error_active = (u32(header + 32) >> 5) & 1u;
    view->error_offset = UINT32_MAX;
    view->evaluation_mode = CAS_EVAL_EXACT;
    view->result_valid = u32(header + 36);
    view->matrix_rows = u32(header + 40);
    view->matrix_columns = u32(header + 44);
    view->result_text = u32(header + 48);
    view->answer_page = u32(header + 52);
    view->result_selection = view->input_selection = 0xffffu;
    view->function_mode = view->selected = view->replace_end = 0;
  }
  return 1;
}
int cas_draft_load(struct cas_view* view, uint32_t generation) {
  if (!view || !view->expression || view->expression_capacity != CAS_EXPRESSION_BYTES)
    return -1;
  /* A first streaming pass validates the complete record before touching any
   * editor bytes. The application resets the editor if the second pass fails. */
  int status = draft_read(restored_legacy, generation, NULL, NULL);
  return status == 1 ? draft_read(restored_legacy, generation, view, NULL) : status;
}
int cas_draft_stage(const struct cas_view* view, uint32_t generation) {
  const struct ax_api* api = aspex_api();
  if (!api || !view || !view->expression || !view->expression_capacity ||
      view->expression_capacity > CAS_EXPRESSION_BYTES || !generation || view->natural > 1 ||
      view->input_flags > 7 || view->result_valid > 1 || view->result_text > 1 ||
      view->answer_approximate > 1 || view->answer_is_ans > 1 || view->error_active > 1 ||
      view->matrix_rows < 1 || view->matrix_rows > 6 || view->matrix_columns < 1 ||
      view->matrix_columns > 6)
    return -1;
  const char* inputs[3] = {view->expression, view->answer, view->math_checkpoint};
  size_t lengths[3] = {bounded_length(inputs[0], view->expression_capacity),
                       bounded_length(inputs[1], CAS_ANSWER_BYTES),
                       view->natural ? view->math_checkpoint_bytes : 0};
  if (lengths[0] >= view->expression_capacity || lengths[1] >= CAS_ANSWER_BYTES ||
      lengths[2] >= CAS_MATH_CHECKPOINT_BYTES || view->cursor > lengths[0] ||
      view->answer_page > CAS_ANSWER_BYTES ||
      (lengths[2] && (!inputs[2] || bounded_length(inputs[2], lengths[2] + 1u) != lengths[2])))
    return -1;
  unsigned char header[64] = {'E', 'C', 'E', 'D'};
  put32(header + 4, 3);
  put32(header + 8, generation);
  uint32_t value = ~0u;
  for (unsigned i = 0; i < 3; ++i) {
    put32(header + 12 + 4 * i, (uint32_t)lengths[i]);
    value = crc_step(value, (const unsigned char*)inputs[i], lengths[i]);
  }
  put32(header + 24, view->cursor);
  put32(header + 28, view->natural);
  put32(header + 32, view->input_flags | (view->answer_approximate << 3) |
                         (view->answer_is_ans << 4) | (view->error_active << 5));
  put32(header + 36, view->result_valid);
  put32(header + 40, view->matrix_rows);
  put32(header + 44, view->matrix_columns);
  put32(header + 48, view->result_text);
  put32(header + 52, view->answer_page);
  put32(header + 56, ~value);
  put32(header + 60, crc(header, 60));
  ax_i32 file = api->file_open_named(api->context, draft_names[0][generation & 1u], AX_FILE_WRITE);
  if (file < 0)
    return -1;
  int valid = write_exact(api, file, header, sizeof(header));
  for (unsigned i = 0; valid && i < 3; ++i)
    valid = write_exact(api, file, inputs[i], lengths[i]);
  if (api->file_close(api->context, file) != AX_OK)
    valid = 0;
  return valid && draft_read(0, generation, NULL, header) == 1 ? 0 : -1;
}
