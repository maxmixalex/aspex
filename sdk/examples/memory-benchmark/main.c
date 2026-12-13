/* SPDX-License-Identifier: MIT. Bounded independent AXF workload. */
#include "aspex_paged.h"
#include "aspex_display.h"
#include "aspex_sdk.h"
#include "ax_ui.h"

struct run_result {
  ax_status workload, cleanup;
  ax_u32 verified_bytes, pin_guard, limit_guard;
  struct axp_stats stats;
};
struct allocation_result {
  ax_u32 largest_tested, first_failed, attempts, recovery;
  ax_status status;
};
static ax_status display_status;
static struct axui controls;
static const char* label(const char* english, const char* chinese) {
  return axui_label(&controls, english, chinese);
}
static void keys(const char* const english[6], const char* const chinese[6]) {
  const char* labels[6];
  for (unsigned i = 0; i < 6; ++i)
    labels[i] = label(english[i], chinese[i]);
  axui_softkeys(&controls, labels);
}
static ax_status present(const struct ax_api* api) {
  if (controls.status)
    return controls.status;
  display_status = aspex_display_present(api);
  /* The older ordinary display configuration can still refresh periodically.
   * Unavailable is retained for the result screen, never called LCD success. */
  return display_status == AX_E_UNAVAILABLE ? AX_OK : display_status;
}
static void clear(const struct ax_api* api, void* surface) {
  (void)api;
  (void)surface;
  axui_begin(&controls, label("Memory test", "内存测试"));
}
static void number(const struct ax_api* api, void* surface, ax_i32 y, const char* label,
                   ax_u32 value) {
  (void)api;
  (void)surface;
  char row[11], digits[10];
  ax_u32 length = 0, count = 0;
  do {
    digits[count++] = (char)('0' + value % 10u);
    value /= 10u;
  } while (value);
  while (count)
    row[length++] = digits[--count];
  row[length] = 0;
  axui_row(&controls, y, label, row, 0);
}
static ax_u8 pattern(ax_u32 offset) {
  return (ax_u8)((offset * 37u) ^ (offset >> 8) ^ (offset >> 16) ^ 0xa5u);
}
static ax_status progress(const struct ax_api* api, void* surface, const char* phase,
                          ax_u32 offset) {
  clear(api, surface);
  axui_section(&controls, 18, phase);
  number(api, surface, 43, label("Bytes", "字节"), offset);
  axui_row(&controls, 64, label("Cache", "缓存"), "8 KiB", 0);
  const char* const en[6] = {"", "", "", "", "", "Cancel"};
  const char* const zh[6] = {"", "", "", "", "", "取消"};
  keys(en, zh);
  ax_status status = present(api);
  if (status)
    return status;
  ax_u32 key = api->key_wait(0);
  return key == AX_KEY_F6 || key == AX_KEY_ON_C ? AX_E_CANCELLED : AX_OK;
}
static void allocate_trials(const struct ax_api* api, void* surface,
                            struct allocation_result* result) {
  static const ax_u32 sizes[] = {1024,  4096,  8192,  16384,  24576,  32768,
                                 49152, 65536, 98304, 131072, 196608, 262144};
  *result = (struct allocation_result){0};
  if (!api->mem_alloc || !api->mem_free) {
    result->status = AX_E_UNAVAILABLE;
    return;
  }
  for (ax_u32 n = 0; n < sizeof(sizes) / sizeof(sizes[0]); ++n) {
    result->status =
        progress(api, surface, label("Allocating one block", "分配单个内存块"), sizes[n]);
    if (result->status)
      return;
    void* owner = api->mem_alloc(api->context, sizes[n]);
    ++result->attempts;
    if (!owner) {
      result->first_failed = sizes[n];
      break;
    }
    volatile ax_u8* bytes = owner;
    /* Touch both ends of each 1 KiB span while the ordinary allocation lives. */
    for (ax_u32 i = 0; i < sizes[n]; i += 1024) {
      bytes[i] = (ax_u8)(i >> 10);
      bytes[i + 1023] = (ax_u8) ~(i >> 10);
    }
    for (ax_u32 i = 0; i < sizes[n]; i += 1024)
      if (bytes[i] != (ax_u8)(i >> 10) || bytes[i + 1023] != (ax_u8) ~(i >> 10))
        result->status = AX_E_TYPE;
    ax_status released = api->mem_free(api->context, owner);
    if (released)
      result->status = released;
    if (result->status)
      return;
    result->largest_tested = sizes[n];
  }
  void* recovery = api->mem_alloc(api->context, 1024);
  if (recovery) {
    result->status = api->mem_free(api->context, recovery);
    result->recovery = result->status == AX_OK;
  } else {
    result->status = AX_E_RESOURCE;
  }
}
static void show_allocations(const struct ax_api* api, void* surface,
                             const struct allocation_result* result) {
  clear(api, surface);
  axui_section(&controls, 15, label("Single blocks (bytes)", "单个内存块（字节）"));
  number(api, surface, 30, label("Largest tested", "已测最大值"), result->largest_tested);
  if (result->first_failed)
    number(api, surface, 46, label("First failed", "首次失败"), result->first_failed);
  else
    axui_row(&controls, 46, label("First failed", "首次失败"), "--", 0);
  number(api, surface, 62, label("Attempts", "测试次数"), result->attempts);
  axui_row(&controls, 78, label("1 KiB recovery", "1 KiB 恢复"),
           result->recovery ? label("Passed", "通过") : "--", 0);
  axui_row(&controls, 94, label("State", "状态"),
           result->status == AX_E_CANCELLED ? label("Cancelled", "已取消")
           : result->status                 ? label("Error", "错误")
                                            : label("Complete", "完成"),
           0);
  const char* const en[6] = {"", "", "", "Again", "Menu", "Exit"};
  const char* const zh[6] = {"", "", "", "重测", "菜单", "退出"};
  keys(en, zh);
}
static ax_status verify(const struct ax_api* api, void* surface, struct axp_store* store,
                        ax_u32 logical_bytes, struct run_result* result) {
  ax_u8 buffer[512];
  ax_u32 completed;
  for (ax_u32 offset = 0; offset < logical_bytes; offset += sizeof(buffer)) {
    if (!(offset % 32768u)) {
      ax_status status = progress(api, surface, label("Checking data", "检查数据"), offset);
      if (status)
        return status;
    }
    ax_status status = axp_read(store, offset, buffer, sizeof(buffer), &completed);
    if (status)
      return status;
    if (completed != sizeof(buffer))
      return AX_E_IO;
    for (ax_u32 i = 0; i < sizeof(buffer); ++i)
      if (buffer[i] != pattern(offset + i))
        return AX_E_TYPE;
    result->verified_bytes += completed;
  }
  /* Read across page boundaries after eviction; cache remains two pages. */
  ax_u32 random = 0x721a1359u;
  for (ax_u32 n = 0; n < 128; ++n) {
    if (!(n % 16u)) {
      ax_status status = progress(api, surface, label("Checking page boundaries", "检查跨页数据"),
                                  n * sizeof(buffer));
      if (status)
        return status;
    }
    random = random * 1664525u + 1013904223u;
    ax_u32 page = 1u + random % (logical_bytes / 4096u - 1u);
    ax_u32 offset = page * 4096u - 127u;
    ax_status status = axp_read(store, offset, buffer, sizeof(buffer), &completed);
    if (status)
      return status;
    if (completed != sizeof(buffer))
      return AX_E_IO;
    for (ax_u32 i = 0; i < sizeof(buffer); ++i)
      if (buffer[i] != pattern(offset + i))
        return AX_E_TYPE;
    result->verified_bytes += completed;
  }
  return AX_OK;
}
static ax_status exercise(const struct ax_api* api, void* surface, struct axp_store* store,
                          ax_u32 logical_bytes, struct run_result* result) {
  ax_u8 buffer[512];
  for (ax_u32 offset = 0; offset < logical_bytes; offset += sizeof(buffer)) {
    if (!(offset % 32768u)) {
      ax_status status = progress(api, surface, label("Writing data", "写入数据"), offset);
      if (status)
        return status;
    }
    for (ax_u32 i = 0; i < sizeof(buffer); ++i)
      buffer[i] = pattern(offset + i);
    ax_u32 completed;
    ax_status status = axp_write(store, offset, buffer, sizeof(buffer), &completed);
    if (status)
      return status;
    if (completed != sizeof(buffer))
      return AX_E_IO;
  }
  ax_status status = axp_flush(store);
  if (status)
    return status;
  status = verify(api, surface, store, logical_bytes, result);
  if (status)
    return status;
  struct axp_view a, b, third;
  status = axp_pin(store, 0, AXP_READ, &a);
  if (status)
    return status;
  status = axp_pin(store, 4096, AXP_READ, &b);
  if (status) {
    axp_unpin(store, &a);
    return status;
  }
  result->pin_guard = axp_pin(store, 8192, AXP_READ, &third) == AX_E_BUSY;
  axp_unpin(store, &a);
  axp_unpin(store, &b);
  if (!result->pin_guard)
    return AX_E_TYPE;
  struct axp_config limited = {sizeof(limited), logical_bytes, 4096, 2, 1};
  struct axp_store* rejected = 0;
  result->limit_guard = axp_create(api, &limited, &rejected) == AX_E_RESOURCE && !rejected;
  if (rejected)
    axp_destroy(&rejected);
  return result->limit_guard ? AX_OK : AX_E_TYPE;
}
static void run(const struct ax_api* api, void* surface, ax_u32 bytes, struct axp_store** owner,
                struct run_result* result) {
  *result = (struct run_result){.stats = {.size = sizeof(result->stats)}};
  struct axp_config config = {sizeof(config), bytes, 4096, 2, 16384};
  result->workload = axp_create(api, &config, owner);
  if (!result->workload) {
    result->workload = exercise(api, surface, *owner, bytes, result);
  }
  if (*owner) {
    axp_get_stats(*owner, &result->stats);
    result->cleanup = axp_destroy(owner);
  }
}
static void show_result(const struct ax_api* api, void* surface, const struct run_result* r,
                        ax_u32 detail, int owner) {
  clear(api, surface);
  const char* title = r->workload == AX_E_UNAVAILABLE ? label("Storage unavailable", "存储不可用")
                      : r->workload == AX_E_CANCELLED ? label("Cancelled", "已取消")
                      : r->cleanup                    ? label("Close failed", "关闭失败")
                      : r->workload                   ? label("Test failed", "测试失败")
                                                      : label("Passed", "通过");
  axui_section(&controls, 15, title);
  if (!detail) {
    number(api, surface, 30, label("Data bytes", "数据字节"), r->stats.logical_bytes);
    number(api, surface, 44, label("RAM bytes", "内存字节"), r->stats.allocated_ram_bytes);
    number(api, surface, 58, label("Cache bytes", "缓存字节"), r->stats.cache_bytes);
    number(api, surface, 72, label("Verified bytes", "已验证字节"), r->verified_bytes);
    number(api, surface, 86, label("Page reads", "读取页数"), r->stats.page_reads);
    number(api, surface, 100, label("Page writes", "写入页数"), r->stats.page_writes);
  } else {
    number(api, surface, 30, label("Cache hits", "缓存命中"), r->stats.hits);
    number(api, surface, 44, label("Cache misses", "缓存未命中"), r->stats.misses);
    number(api, surface, 58, label("Read bytes", "读取字节"), r->stats.read_bytes);
    number(api, surface, 72, label("Written bytes", "写入字节"), r->stats.write_bytes);
    number(api, surface, 86, label("Evicted pages", "换出页数"), r->stats.evictions);
    number(api, surface, 100, label("I/O errors", "读写错误"), r->stats.io_errors);
  }
  const char* const en[6] = {owner ? "" : "Again", detail ? "Back" : "Info",
                             owner ? "Close" : "", "",
                             owner ? "" : "Menu",  "Exit"};
  const char* const zh[6] = {owner ? "" : "重测", detail ? "返回" : "详情",
                             owner ? "关闭" : "", "",
                             owner ? "" : "菜单", "退出"};
  keys(en, zh);
}
int main(void) {
  const struct ax_api* api = aspex_api();
  if (!api || !api->managed_surface || !api->managed_redraw || !api->key_wait)
    return 1;
  void* surface = api->managed_surface(api->context);
  if (!surface || axui_init(&controls, api, surface))
    return 2;
  struct axp_store* owner = 0;
  struct run_result result = {0};
  struct allocation_result allocation = {0};
  ax_u32 logical = 256u * 1024u, has_result = 0, detail = 0, allocation_screen = 0;
  for (;;) {
    if (allocation_screen) {
      show_allocations(api, surface, &allocation);
    } else if (has_result) {
      show_result(api, surface, &result, detail, owner != 0);
    } else {
      clear(api, surface);
      axui_section(&controls, 15, label("Choose a test", "选择测试"));
      axui_row(&controls, 34, label("Data file", "数据文件"), "256 KiB / 1 MiB", 0);
      axui_row(&controls, 54, label("Cache", "缓存"), "8 KiB", 0);
      axui_text(&controls, 5, 78, 245,
                label("Temporary files are removed on exit.", "退出时删除临时测试文件。"),
                AX_LCD_DARK);
      const char* const en[6] = {"256K", "1M", "", "Blocks", "", "Exit"};
      const char* const zh[6] = {"256K", "1M", "", "内存块", "", "退出"};
      keys(en, zh);
    }
    if (present(api)) {
      if (owner)
        axp_destroy(&owner);
      api->managed_redraw(api->context);
      return 4;
    }
    for (;;) {
      ax_u32 key = api->key_wait(100);
      if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
        return api->managed_redraw(api->context) == AX_OK ? 0 : 3;
      if (key == AX_KEY_F5 && !owner) {
        has_result = allocation_screen = 0;
        break;
      }
      if (key == AX_KEY_F4 && !owner) {
        allocate_trials(api, surface, &allocation);
        allocation_screen = 1;
        break;
      }
      if (allocation_screen)
        continue;
      if (key == AX_KEY_F3 && owner) {
        result.cleanup = axp_destroy(&owner);
        break;
      }
      if (has_result && key == AX_KEY_F2) {
        detail = !detail;
        break;
      }
      if ((key == AX_KEY_F1 || (!has_result && key == AX_KEY_F2)) && !owner) {
        if (!has_result)
          logical = key == AX_KEY_F2 ? 1024u * 1024u : 256u * 1024u;
        run(api, surface, logical, &owner, &result);
        has_result = 1;
        detail = 0;
        break;
      }
    }
  }
}
