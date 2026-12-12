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
static const char* const names[DIAG_WORK_COUNT] = {"Integer math",  "Decimal math", "Memory copy",
                                                   "Memory blocks", "Pixels",       "Image draw",
                                                   "Simple text",   "System text"};
static const char* const chinese_names[DIAG_WORK_COUNT] = {
    "整数运算", "小数运算", "内存复制", "内存分配", "像素绘制", "图像绘制", "简易文字", "系统文字"};

struct measurement_clock {
  ax_status (*read)(void*, ax_u32*);
  void* context;
};
static struct measurement_clock start_clock(const struct ax_api* api,
                                            struct diag_measurement* result) {
  struct measurement_clock clock = {NULL, NULL};
  result->timed = 1;
#ifdef AX_SERVICE_HARDWARE
  struct ax_service service;
  if (aspex_hardware_query(api, &service) == AX_OK) {
    const struct ax_hardware_api* hardware = service.table;
    if (hardware->microseconds(service.context, &result->started) == AX_OK) {
      clock.read = hardware->microseconds;
      clock.context = service.context;
      result->timer_hz = 1000000;
      return clock;
    }
  }
#endif
  result->started = api->time_now();
  return clock;
}
static void finish_clock(const struct ax_api* api, struct measurement_clock clock,
                         struct diag_measurement* result) {
  if (clock.read) {
    if (clock.read(clock.context, &result->ended) != AX_OK) {
      /* Preserve the completed workload, but never subtract unlike counters or
       * manufacture an elapsed time after a timer becomes unavailable. */
      result->timed = 0;
      result->ended = result->delta = 0;
      return;
    }
  } else {
    result->ended = api->time_now();
  }
  result->delta = result->ended - result->started;
}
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
  struct measurement_clock clock = start_clock(api, output);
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
  finish_clock(api, clock, output);
}
static void draw(struct diag_ui* ui, enum diag_work work, const struct diag_measurement* result,
                 int measured, int detail) {
  diag_begin(ui, "Benchmark", "性能测试");
  axui_section(&ui->controls, 15, diag_label(ui, names[work], chinese_names[work]));
  const char* unit = work == DIAG_COPY       ? diag_label(ui, "Bytes copied", "复制字节")
                     : work >= DIAG_TEXT     ? diag_label(ui, "Characters", "字符数")
                     : work >= DIAG_PIXELS   ? diag_label(ui, "Pixels", "像素数")
                     : work == DIAG_ALLOCATE ? diag_label(ui, "Memory blocks", "内存块数")
                                             : diag_label(ui, "Iterations", "循环次数");
  if (!measured) {
    const ax_u32 counts[] = {16384, 4096, 524288, 256, 8192, 8192, 256, 256};
    diag_row(ui, 34, diag_label(ui, "Status", "状态"), diag_label(ui, "Ready", "就绪"));
    diag_value(ui, 54, unit, counts[work]);
    diag_row(ui, 74, diag_label(ui, "Timer", "计时方式"), diag_label(ui, "Automatic", "自动选择"));
  } else if (detail) {
    int microseconds = result->timer_hz == 1000000;
    const char* start = microseconds ? diag_label(ui, "Start (us)", "开始(微秒)")
                                     : diag_label(ui, "Start ticks", "开始计时值");
    const char* end = microseconds ? diag_label(ui, "End (us)", "结束(微秒)")
                                   : diag_label(ui, "End ticks", "结束计时值");
    const char* elapsed = microseconds ? diag_label(ui, "Elapsed (us)", "耗时(微秒)")
                                       : diag_label(ui, "Elapsed ticks", "计时差值");
    if (result->timed) {
      diag_value(ui, 32, start, result->started);
      diag_value(ui, 48, end, result->ended);
      diag_value(ui, 64, elapsed, result->delta);
    } else {
      diag_row(ui, 32, start, "--");
      diag_row(ui, 48, end, "--");
      diag_row(ui, 64, elapsed, "--");
    }
    diag_value(ui, 80, diag_label(ui, "Checksum", "校验值"), result->checksum);
    if (result->status)
      diag_value(ui, 96, diag_label(ui, "Status code", "状态代码"),
                 (uint64_t)-(int64_t)result->status);
  } else {
    const char* state = result->status == AX_OK            ? diag_label(ui, "Complete", "完成")
                        : result->status == AX_E_CANCELLED ? diag_label(ui, "Cancelled", "已取消")
                        : result->status == AX_E_UNAVAILABLE
                            ? diag_label(ui, "Unavailable", "不可用")
                            : diag_label(ui, "Stopped", "已停止");
    diag_row(ui, 34, diag_label(ui, "Status", "状态"), state);
    diag_value(ui, 54, unit, result->completed);
    const char* elapsed = result->timer_hz == 1000000 ? diag_label(ui, "Elapsed (us)", "耗时(微秒)")
                                                      : diag_label(ui, "Elapsed ticks", "计时差值");
    if (result->timed)
      diag_value(ui, 74, elapsed, result->delta);
    else
      diag_row(ui, 74, elapsed, "--");
    axui_text(&ui->controls, 5, 98, 246, diag_label(ui, "Includes key checks", "含按键检查耗时"),
              AX_LCD_DARK);
  }
  const char* const keys[6] = {
      "Next", measured ? (detail ? "Back" : "Info") : "", measured ? "Again" : "Run", "", "",
      "Exit"};
  const char* const zh[6] = {
      "下项", measured ? (detail ? "返回" : "详情") : "", measured ? "再测" : "开始", "", "",
      "退出"};
  diag_keys(ui, keys, zh);
}
int diag_benchmark_main(const struct ax_api* api) {
  struct diag_ui ui;
  if (!diag_open(&ui, api))
    return 1;
  enum diag_work work = DIAG_INTEGER;
  struct diag_measurement result = {0};
  int measured = 0, detail = 0;
  for (;;) {
    draw(&ui, work, &result, measured, detail);
    ax_u32 key = diag_key(&ui);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return diag_close(&ui);
    if (key == AX_KEY_F1 || key == AX_KEY_RIGHT) {
      work = (enum diag_work)((work + 1) % DIAG_WORK_COUNT);
      measured = detail = 0;
    } else if (key == AX_KEY_LEFT) {
      work = (enum diag_work)((work + DIAG_WORK_COUNT - 1) % DIAG_WORK_COUNT);
      measured = detail = 0;
    } else if (key == AX_KEY_F2 && measured) {
      detail = !detail;
    } else if (key == AX_KEY_F3) {
      detail = 0;
      diag_begin(&ui, "Benchmark", "性能测试");
      axui_section(&ui.controls, 15, diag_label(&ui, names[work], chinese_names[work]));
      axui_text(&ui.controls, 5, 39, 246, diag_label(&ui, "Running...", "正在测试"), 7);
      const char* const cancel[6] = {"", "", "", "", "", "Cancel"};
      const char* const zh[6] = {"", "", "", "", "", "取消"};
      diag_keys(&ui, cancel, zh);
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
