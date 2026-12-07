/* SPDX-License-Identifier: MIT */
#include "diagnostics.h"
#include "aspex_sdk.h"
#include "aspex_text.h"
#include <string.h>
#ifdef AX_API_V1_8_BYTES
#include "aspex_graphics_service.h"
#include "aspex_text_service.h"
#endif

static ax_u8 source[1024], destination[1024];
static const char* const names[DIAG_WORK_COUNT] = {
    "INTEGER ARITHMETIC", "SOFT FLOAT ARITHMETIC", "NEWLIB MEMCPY",    "RUNTIME ALLOC / FREE",
    "BASIC PIXELS",       "OPTIONAL BATCH DRAW",   "BASIC ASCII TEXT", "OPTIONAL FONT DRAW"};
static ax_status batch(const struct diag_optional* optional) {
#ifdef AX_API_V1_8_BYTES
  struct ax_graphics_blit request = {sizeof(request),
                                     {source, sizeof(source), 64, 64, 16, AX_GRAPHICS_GRAY8},
                                     {0, 0, 64, 16},
                                     96,
                                     62,
                                     0};
  return optional->graphics->submit(optional->context, &request);
#else
  (void)optional;
  return AX_E_UNAVAILABLE;
#endif
}
static ax_status font_draw(const struct diag_optional* optional, ax_u32* checksum) {
#ifdef AX_API_V1_8_BYTES
  static const char text[] = "ASPEX 31";
  const struct ax_text_style style = {sizeof(style), AX_TEXT_FONT_SMALL, 7, AX_TEXT_MISSING_ERROR,
                                      0};
  const struct ax_text_rect rectangle = {sizeof(rectangle), 96, 62, 160, 16};
  struct ax_text_metrics metrics = {.size = sizeof(metrics)};
  ax_status status = optional->text->draw(optional->text_context, text, sizeof(text) - 1, &style,
                                          &rectangle, &metrics);
  if (status != AX_OK)
    return status;
  if (metrics.size < sizeof(metrics) || metrics.scalar_count != sizeof(text) - 1 ||
      metrics.fit_scalars != sizeof(text) - 1 || metrics.flags)
    return AX_E_ABI;
  *checksum += metrics.draw_advance;
  return AX_OK;
#else
  (void)optional;
  (void)checksum;
  return AX_E_UNAVAILABLE;
#endif
}
void diag_measure(const struct diag_ui* ui, enum diag_work work, struct diag_measurement* output) {
  *output = (struct diag_measurement){.status = AX_E_ARGUMENT};
  if (!ui || !ui->api || (unsigned)work >= DIAG_WORK_COUNT)
    return;
  const struct ax_api* api = ui->api;
  struct diag_optional optional;
  if (work == DIAG_BATCH || work == DIAG_OPTIONAL_TEXT) {
    diag_discover(api, &optional);
    ax_status status = work == DIAG_BATCH ? optional.graphics_status : optional.text_status;
    if (status != AX_OK) {
      output->status = status;
      return;
    }
  }
  if (work == DIAG_ALLOCATE &&
      (!(api->capabilities & AX_CAP_MEMORY) || !api->mem_alloc || !api->mem_free)) {
    output->status = AX_E_UNAVAILABLE;
    return;
  }
  for (unsigned i = 0; i < sizeof(source); ++i)
    source[i] = (ax_u8)(i * 37u + 19u);
  ax_u32 integer = 0x84213975u;
  float real = 0.125f;
  unsigned chunks = work >= DIAG_PIXELS ? 8u : 64u;
  output->status = AX_OK;
  output->timed = 1;
  output->started = api->time_now();
  for (unsigned chunk = 0; chunk < chunks; ++chunk) {
    ax_u32 key = api->key_wait(0);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C) {
      output->status = AX_E_CANCELLED;
      break;
    }
    if (work == DIAG_INTEGER) {
      for (unsigned i = 0; i < 256; ++i) {
        integer = integer * 1664525u + 1013904223u;
        integer ^= integer >> 13;
      }
      output->completed += 256;
      output->checksum = integer;
    } else if (work == DIAG_FLOAT) {
      for (unsigned i = 0; i < 64; ++i)
        real = (real + 1.25f) * 0.75f / (real * 0.125f + 1.0f);
      output->completed += 64;
      _Static_assert(sizeof(real) == sizeof(output->checksum), "IEEE float-sized result");
      /* Copy equal-sized object representations without violating alias rules. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(&output->checksum, &real, sizeof(real));
    } else if (work == DIAG_COPY) {
      for (unsigned i = 0; i < 8; ++i) {
        destination[i] = 0;
        /* The real memcpy is the workload; both owned arrays are exactly 1024 B. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memcpy(destination, source, sizeof(source));
        output->checksum += destination[(chunk * 8u + i) % sizeof(source)];
        output->completed += sizeof(source);
      }
    } else if (work == DIAG_ALLOCATE) {
      for (unsigned i = 0; i < 4; ++i) {
        ax_u32 bytes = 64u << ((chunk + i) % 5u);
        ax_u8* memory = api->mem_alloc(api->context, bytes);
        if (!memory) {
          output->status = AX_E_RESOURCE;
          break;
        }
        memory[0] = (ax_u8)chunk;
        memory[bytes - 1] = (ax_u8)i;
        output->checksum += memory[0] + memory[bytes - 1];
        output->status = api->mem_free(api->context, memory);
        if (output->status != AX_OK)
          break;
        ++output->completed;
      }
    } else if (work == DIAG_PIXELS) {
      for (ax_i32 y = 0; y < 16; ++y)
        for (ax_i32 x = 0; x < 64; ++x)
          api->pixel(ui->surface, 96 + x, 62 + y, ((ax_u32)source[y * 64 + x] * 7u + 127u) / 255u);
      output->completed += sizeof(source);
    } else if (work == DIAG_TEXT || work == DIAG_OPTIONAL_TEXT) {
      for (unsigned i = 0; i < 4; ++i) {
        if (work == DIAG_TEXT)
          aspex_draw_text(api, ui->surface, 96, 62, "ASPEX 31", 7);
        else
          output->status = font_draw(&optional, &output->checksum);
        if (output->status != AX_OK)
          break;
        output->completed += 8;
      }
    } else {
      output->status = batch(&optional);
      if (output->status == AX_OK)
        output->completed += sizeof(source);
    }
    if (output->status != AX_OK)
      break;
  }
  output->ended = api->time_now();
  output->delta = output->ended - output->started;
}
static void draw(const struct diag_ui* ui, enum diag_work work,
                 const struct diag_measurement* result, int measured) {
  diag_clear(ui);
  diag_text(ui, 4, "ASPEX BOUNDED BENCHMARK");
  diag_text(ui, 19, names[work]);
  if (!measured) {
    diag_text(ui, 36, "READY - PRESS F3 TO START");
    diag_text(ui, 51, "F6 OR ON CANCELS WHILE RUNNING");
    diag_text(ui, 69, "TIME: ORIGINAL RAW UNITS");
    diag_text(ui, 83, "NO MS / HZ / CPU SPEED CLAIM");
    diag_text(ui, 97, "FIXED WORKLOAD. POLLING INCLUDED.");
  } else {
    diag_text(ui, 34,
              result->status == AX_OK              ? "COMPLETE"
              : result->status == AX_E_CANCELLED   ? "CANCELLED - PARTIAL WORK"
              : result->status == AX_E_UNAVAILABLE ? "UNAVAILABLE"
                                                   : "STOPPED WITH ERROR");
    diag_field(ui, 47,
               work == DIAG_COPY       ? "BYTES: "
               : work >= DIAG_TEXT     ? "CHARACTERS: "
               : work >= DIAG_PIXELS   ? "PIXELS: "
               : work == DIAG_ALLOCATE ? "ALLOC / FREE PAIRS: "
                                       : "ITERATIONS: ",
               result->completed);
    if (result->timed) {
      diag_field(ui, 59, "RAW START: ", result->started);
      diag_field(ui, 71, "RAW END: ", result->ended);
      diag_field(ui, 83, "RAW DELTA: ", result->delta);
    } else
      diag_text(ui, 65, "NO TIMING COLLECTED");
    if (result->status != AX_OK && result->status != AX_E_CANCELLED)
      diag_field(ui, 97, "ERROR CODE MAGNITUDE: ", (uint64_t)-(int64_t)result->status);
    else
      diag_hex(ui, 97, "CHECKSUM: ", result->checksum);
    diag_text(ui, 107, "U32 DELTA. ORIGINAL UNITS. POLL IN.");
  }
  diag_text(ui, 119, "F1 NEXT   F3 RUN   F6 EXIT");
}
int diag_benchmark_main(const struct ax_api* api) {
  struct diag_ui ui;
  if (!diag_open(&ui, api))
    return 1;
  enum diag_work work = DIAG_INTEGER;
  struct diag_measurement result = {0};
  int measured = 0;
  for (;;) {
    draw(&ui, work, &result, measured);
    ax_u32 key = diag_key(&ui);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return diag_close(&ui);
    if (key == AX_KEY_F1 || key == AX_KEY_RIGHT) {
      work = (enum diag_work)((work + 1) % DIAG_WORK_COUNT);
      measured = 0;
    } else if (key == AX_KEY_LEFT) {
      work = (enum diag_work)((work + DIAG_WORK_COUNT - 1) % DIAG_WORK_COUNT);
      measured = 0;
    } else if (key == AX_KEY_F3) {
      diag_clear(&ui);
      diag_text(&ui, 8, names[work]);
      diag_text(&ui, 27, "RUNNING - F6 OR ON TO CANCEL");
      diag_text(&ui, 43, "BOUNDED WORK. PLEASE WAIT.");
      ax_status presented = diag_present(&ui);
      if (presented != AX_OK && presented != AX_E_UNAVAILABLE)
        return diag_close(&ui);
      diag_measure(&ui, work, &result);
      measured = 1;
    }
  }
}
#ifndef DIAG_CONTRACT_TEST
int main(void) {
  return diag_benchmark_main(aspex_api());
}
#endif
