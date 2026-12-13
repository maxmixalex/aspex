/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_DIAGNOSTICS_H
#define ASPEX_DIAGNOSTICS_H
#include "aspex.h"
#include "ax_ui.h"
#ifdef AX_SERVICE_HARDWARE
#include "aspex_hardware_service.h"
#endif
#include <stdint.h>

struct ax_graphics_api;
struct ax_text_service;
struct diag_ui {
  const struct ax_api* api;
  void* surface;
  struct axui controls;
};
struct diag_optional {
  ax_status text_status, graphics_status;
  const struct ax_graphics_api* graphics;
  void* context;
  const struct ax_text_service* text;
  void* text_context;
};
struct diag_system {
  ax_status fat_status, original_status;
  struct ax_storage_status fat;
  struct ax_storage_space original;
  struct diag_optional optional;
#ifdef AX_SERVICE_HARDWARE
  ax_status hardware_status;
  struct ax_hardware_snapshot hardware;
#endif
};
enum diag_work {
  DIAG_INTEGER,
  DIAG_FLOAT,
  DIAG_COPY,
  DIAG_ALLOCATE,
  DIAG_PIXELS,
  DIAG_BATCH,
  DIAG_TEXT,
  DIAG_OPTIONAL_TEXT,
  DIAG_WORK_COUNT
};
struct diag_measurement {
  ax_status status;
  ax_u32 timed, started, ended, delta, completed, checksum;
  /* Zero means the original API's unspecified raw scale, never CPU cycles. */
  ax_u32 timer_hz;
};

int diag_open(struct diag_ui*, const struct ax_api*);
int diag_close(struct diag_ui*);
void diag_clear(const struct diag_ui*);
void diag_begin(struct diag_ui*, const char* english, const char* chinese);
void diag_keys(struct diag_ui*, const char* const english[6], const char* const chinese[6]);
const char* diag_label(const struct diag_ui*, const char* english, const char* chinese);
void diag_row(struct diag_ui*, ax_i32 y, const char* label, const char* value);
void diag_value(struct diag_ui*, ax_i32 y, const char* label, uint64_t value);
void diag_text(const struct diag_ui*, ax_i32 y, const char*);
void diag_field(const struct diag_ui*, ax_i32 y, const char*, uint64_t);
void diag_hex(const struct diag_ui*, ax_i32 y, const char*, ax_u32);
void diag_status(const struct diag_ui*, ax_i32 y, const char*, ax_status);
ax_status diag_present(const struct diag_ui*);
ax_u32 diag_key(const struct diag_ui*);
/* The complete u64 decimal representation, including a trailing zero. */
void diag_decimal(char output[21], uint64_t value);
void diag_discover(const struct ax_api*, struct diag_optional*);
void diag_collect(const struct ax_api*, struct diag_system*);
void diag_measure(const struct diag_ui*, enum diag_work, struct diag_measurement*);
int diag_system_main(const struct ax_api*);
int diag_benchmark_main(const struct ax_api*);
#endif
