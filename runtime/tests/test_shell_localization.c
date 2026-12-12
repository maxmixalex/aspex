/* Reuse the real-file/faulting-service harness; all UI functions under test
 * are the production Shell. This text table is an independent variable-width
 * test double, not evidence that an original OS service has been enabled. */
#define main shell_regression_main
#include "test_shell.c"
#undef main

static ax_u32 raw_language = 2;
static ax_status language_result, font_result, draw_result;
static unsigned native_draws, native_measures, language_reads;
static ax_u32 published_language;
static unsigned language_publications;
static int text_cookie, language_cookie;
static char last_draw[AX_TEXT_MAX_BYTES + 1u];
static char capacity_summary[128], capacity_free[128], capacity_values[5][32];
static int saw_chinese, saw_cpu, saw_battery, saw_clock;
static int record_header;
static int record_migration;
static char migration_heading[64], migration_detail[64];
static unsigned header_labels;
static struct {
  char value[64];
  struct ax_text_rect rect;
} header_label[6];

static ax_status native_language(void* context, ax_u32* out) {
  assert(context == &language_cookie);
  ++language_reads;
  *out = raw_language;
  return language_result;
}
static ax_status publish_language(void* context, ax_u32 language) {
  assert(context == &language_cookie && (language == 1 || language == 2));
  published_language = language;
  ++language_publications;
  return AX_OK;
}
static ax_status native_font(void* context, ax_u32 font, struct ax_text_font_info* out) {
  assert(context == &text_cookie && font == 1 && out->size == sizeof(*out));
  if (font_result)
    return font_result;
  *out = (struct ax_text_font_info){sizeof(*out), font, 12, 10};
  return AX_OK;
}
static ax_status native_measure(void* context, const char* data, ax_u32 bytes,
                                const struct ax_text_style* style, ax_u32 width,
                                struct ax_text_metrics* out) {
  assert(context == &text_cookie && bytes <= AX_TEXT_MAX_BYTES);
  assert(style->size == sizeof(*style) && style->font == 1 && style->shade <= 7);
  assert(style->missing == AX_TEXT_MISSING_QUESTION && out->size == sizeof(*out));
  ++native_measures;
  struct ax_text_metrics result = {.size = sizeof(result)};
  mbstate_t state = {0};
  ax_u32 at = 0;
  while (at < bytes) {
    char32_t scalar;
    size_t used = mbrtoc32(&scalar, data + at, bytes - at, &state);
    assert(used > 0 && used <= 4 && scalar >= 32 && !(scalar >= 127 && scalar <= 159));
    ax_u32 advance = scalar >= 128 ? 12u : scalar == 'W' ? 9u : scalar == 'i' ? 2u : 6u;
    at += (ax_u32)used;
    result.advance += advance;
    ++result.scalar_count;
    result.utf16_units += scalar > 0xFFFFu ? 2u : 1u;
    if (result.advance <= width) {
      result.fit_bytes = at;
      result.fit_scalars = result.scalar_count;
      result.fit_advance = result.advance;
    }
  }
  assert(result.scalar_count <= AX_TEXT_MAX_SCALARS);
  result.draw_advance = result.fit_advance;
  result.ink_right = (ax_i32)result.advance;
  result.ink_bottom = 12;
  *out = result;
  return AX_OK;
}
static ax_status native_draw(void* context, const char* data, ax_u32 bytes,
                             const struct ax_text_style* style, const struct ax_text_rect* rect,
                             struct ax_text_metrics* out) {
  assert(rect->size == sizeof(*rect) && rect->x >= 0 && rect->x < 256 && rect->y >= 0 &&
         rect->y < 127 && rect->width && rect->height);
  assert(style->flags == AX_TEXT_ELLIPSIS);
  ++native_draws;
  if (draw_result)
    return draw_result;
  assert(native_measure(context, data, bytes, style, rect->width, out) == AX_OK);
  copy_bytes(last_draw, data, bytes);
  last_draw[bytes] = 0;
  if (record_migration && rect->y == 0)
    fixture_copy(migration_heading, sizeof(migration_heading), last_draw);
  if (record_migration && rect->y == 31)
    fixture_copy(migration_detail, sizeof(migration_detail), last_draw);
  if (record_header && rect->y == 0 && bytes) {
    assert(header_labels < sizeof(header_label) / sizeof(header_label[0]));
    fixture_copy(header_label[header_labels].value, sizeof(header_label[header_labels].value),
                 last_draw);
    header_label[header_labels++].rect = *rect;
  }
  if (rect->x == 5 && rect->y == 17)
    fixture_copy(capacity_summary, sizeof(capacity_summary), last_draw);
  if (rect->x == 5 && rect->y == 48)
    fixture_copy(capacity_free, sizeof(capacity_free), last_draw);
  for (unsigned i = 0; i < 5; ++i)
    if (rect->x > 170 && rect->y == 44 + (int)i * 14)
      fixture_copy(capacity_values[i], sizeof(capacity_values[i]), last_draw);
  if (strstr(last_draw, "设置"))
    saw_chinese = 1;
  if (!strcmp(last_draw, ax_shell_string(2, AXS_CPU_LOAD_UNAVAILABLE)))
    saw_cpu = 1;
  if (!strcmp(last_draw, ax_shell_string(2, AXS_BATTERY_UNAVAILABLE)))
    saw_battery = 1;
  if (!strcmp(last_draw, ax_shell_string(2, AXS_CLOCK_UNAVAILABLE)))
    saw_clock = 1;
  return AX_OK;
}
static const struct ax_text_service native_text = {
    sizeof(native_text), AX_TEXT_VERSION, native_font, native_measure, native_draw, 0};
static const struct ax_shell_ops native_ops = {.size = sizeof(native_ops),
                                               .context = &language_cookie,
                                               .launch = mock_launch,
                                               .preview = mock_preview,
                                               .text = &native_text,
                                               .text_context = &text_cookie,
                                               .stock_language = native_language,
                                               .set_ui_language = publish_language};

static void strings_and_language(void) {
  for (ax_u32 language = 1; language <= 2; ++language) {
    for (ax_u32 id = 0; id < AXS_COUNT; ++id) {
      const char* value = ax_shell_string(language, (enum ax_shell_string_id)id);
      assert(*value && strlen(value) <= AX_TEXT_MAX_BYTES);
      mbstate_t state = {0};
      unsigned scalars = 0;
      while (*value) {
        char32_t scalar;
        size_t used = mbrtoc32(&scalar, value, strlen(value), &state);
        assert(used > 0 && used <= 4 && scalar >= 32 && !(scalar >= 127 && scalar <= 159));
        value += used;
        ++scalars;
      }
      assert(scalars <= AX_TEXT_MAX_SCALARS);
    }
  }
  assert(!*ax_shell_string(1, AXS_COUNT));
  assert(!*ax_shell_string(1, (enum ax_shell_string_id) - 1));
  assert(!strcmp(ax_shell_string(19, AXS_SETTINGS), "Settings"));
  for (ax_u32 raw = 0; raw <= 9; ++raw) {
    assert(ax_shell_resolve_language(0, AX_OK, raw) == (raw == 2 ? 2u : 1u));
    assert(ax_shell_resolve_language(0, AX_E_UNAVAILABLE, raw) == 1);
    assert(ax_shell_resolve_language(1, AX_OK, raw) == 1);
    assert(ax_shell_resolve_language(2, AX_E_UNAVAILABLE, raw) == 2);
  }
  char shortened[16];
  for (ax_u32 limit = 0; limit <= 12; ++limit) {
    for (int tail = 0; tail <= 1; ++tail) {
      shorten(shortened, "中文ab中文", limit, tail);
      assert(strlen(shortened) <= limit);
      mbstate_t state = {0};
      const char* p = shortened;
      while (*p) {
        char32_t scalar;
        size_t used = mbrtoc32(&scalar, p, strlen(p), &state);
        assert(used > 0 && used <= 4);
        p += used;
      }
    }
  }
  char long_text[1025];
  for (unsigned i = 0; i < 256; ++i)
    copy_bytes(long_text + i * 4u, "\xF0\x9F\x98\x80", 4);
  long_text[1024] = 0;
  ax_u32 count;
  assert(display_bytes(long_text, &count) == 1020 && count == 255);
}

static void bridge_and_layout(const char* directory) {
  setup(directory, "localized-layout");
  for (unsigned i = 0; i < 12; ++i) {
    char path[64];
    fixture_format(path, sizeof(path), "/Apps/中文%02u.TXT", i);
    file_data(path, "abc", 3);
  }
  struct shell* s = shell_new();
  s->ops = &native_ops;
  presentation(s);
  assert(s->language == 2 && s->font_height == 12 && row_limit(s) == 5);
  assert(published_language == 2 && language_publications);
  assert(language_reads && !native_draws);
  refresh(s, 0, 0);
  assert(s->rows == 5 && s->count == 12);
  draw(s, 0);
  assert(native_draws && !s->text_status);
  page(s, 1, 0);
  assert(s->first == 5 && s->rows == 5);
  assert(text_width(s, "WWii中") == 34); /* Variable advances, not byte/cell counts. */
  text_tail(s, 0, 0, 30, "中文ab", 7);
  assert(!strcmp(last_draw, "..ab"));
  const char* const menu[] = {"0", "1", "2", "3", "4", "5", "6", "7", "8"};
  KEYS(AX_KEY_RIGHT, AX_KEY_F1);
  assert(choice(s, "Items", menu, 9) == 7);
  END_KEYS;
  font_result = AX_E_UNAVAILABLE;
  s->text_service = 0;
  presentation(s);
  assert(s->language == 1 && !s->text_service);
  assert(published_language == 1);
  font_result = AX_OK;
  presentation(s);
  language_result = AX_E_IO;
  original_language(s);
  assert(s->language == 1);
  s->preferences.language = 2;
  original_language(s);
  assert(s->language == 2);
  assert(published_language == 2);
  language_result = AX_OK;
  s->preferences.language = 0;
  raw_language = 9;
  original_language(s);
  assert(s->language == 1 && s->stock_language_status == AX_E_UNAVAILABLE);
  assert(published_language == 1);
  raw_language = 2;
  /* The optional locale tail is independent of the three drawing entries.
   * Allocate exactly the old text prefix so ASan checks the read boundary. */
  size_t text_prefix = offsetof(struct ax_text_service, current_language);
  struct ax_text_service* old_text = malloc(text_prefix);
  assert(old_text);
  copy_bytes(old_text, &native_text, (ax_u32)text_prefix);
  old_text->size = (ax_u32)text_prefix;
  struct ax_shell_ops prefix_ops = native_ops;
  prefix_ops.text = old_text;
  s->ops = &prefix_ops;
  presentation(s);
  assert(s->text_service == old_text && s->language == 2);
  old_text->size -= 1;
  presentation(s);
  assert(!s->text_service && s->language == 1);
  free(old_text);
  /* A complete preview prefix must keep working after appending text fields. */
  size_t prefix = offsetof(struct ax_shell_ops, text);
  struct ax_shell_ops* old = malloc(prefix);
  assert(old);
  copy_bytes(old, &native_ops, (ax_u32)prefix);
  ax_u32 prefix_bytes = (ax_u32)prefix;
  copy_bytes(old, &prefix_bytes, sizeof(prefix_bytes));
  s->ops = old;
  s->text_service = 0;
  presentation(s);
  assert(!s->text_service && s->language == 1);
  free(old);
  /* The immediately preceding complete ops table has no language-copy tail. */
  prefix = offsetof(struct ax_shell_ops, set_ui_language);
  old = malloc(prefix);
  assert(old);
  copy_bytes(old, &native_ops, (ax_u32)prefix);
  old->size = (ax_u32)prefix;
  unsigned previous_publications = language_publications;
  s->ops = old;
  presentation(s);
  assert(s->language == 2 && language_publications == previous_publications);
  free(old);
  s->ops = &native_ops;
  s->text_service = 0;
  /* ASCII fallback replaces a complete UTF-8 scalar once. */
  assert(clear(s));
  text(s, 0, 0, "中", 7);
  ax_u8 expected[7][18];
  for (unsigned y = 0; y < 7; ++y)
    copy_bytes(expected[y], screens[screen_index][y], 18);
  assert(clear(s));
  text(s, 0, 0, "?", 7);
  for (unsigned y = 0; y < 7; ++y)
    assert(!memcmp(expected[y], screens[screen_index][y], 18));
  shell_free(s);
  draw_result = AX_E_IO;
  key_sequence(0, 0);
  assert(ax_shell_run(&api, &native_ops) == AX_E_IO);
  assert(!key_index);
  draw_result = AX_OK;
  assert(!live_allocations && !live_handles);
  present_result = AX_E_IO;
  key_sequence(0, 0);
  assert(ax_shell_run(&api, &native_ops) == AX_E_IO);
  assert(!key_index && !live_allocations && !live_handles);
  present_result = AX_OK;
  KEYS(AX_KEY_F6, AX_KEY_F6, AX_KEY_F5, AX_KEY_F6, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &native_ops) == AX_OK);
  END_KEYS;
  KEYS(AX_KEY_F5, AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1);
  assert(ax_shell_run(&api, &native_ops) == AX_OK);
  END_KEYS;
  assert(!live_allocations && !live_handles);
}

static void persistent_page(const char* directory) {
  setup(directory, "settings-page");
  struct shell* s = shell_new();
  s->ops = &native_ops;
  presentation(s);
  KEYS(AX_KEY_DOWN, AX_KEY_F1, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_DOWN,
       AX_KEY_F1, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F5);
  settings_page(s);
  END_KEYS;
  assert(s->preferences.language == 0 && s->preferences.status == 3 && s->preferences.sort == 3);
  assert(s->settings.active_slot == 0 && s->settings.generation == 1 && s->sort == 3);
  assert(saw_chinese && !saw_cpu && !saw_battery && !saw_clock);
  assert(!strcmp(s->notice, ax_shell_string(2, AXS_SETTINGS_SAVED)));
  assert(exists("/System/Settings/shell.a") && !exists("/System/Settings/shell.b"));
  /* Cancelling previewed language changes restores the session preference. */
  KEYS(AX_KEY_F1, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F6);
  settings_page(s);
  END_KEYS;
  assert(s->language == 2 && !s->preferences.language && s->settings.generation == 1);
  write_budget = 0;
  KEYS(AX_KEY_DOWN, AX_KEY_F1, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1,
       AX_KEY_F5, AX_KEY_F6, AX_KEY_F6);
  settings_page(s);
  END_KEYS;
  assert(s->settings.generation == 1 && s->preferences.status == 3);
  assert(strcmp(s->notice, ax_shell_string(2, AXS_SETTINGS_SAVED)));
  assert(!strcmp(s->notice, ax_shell_string(2, AXS_SETTINGS_NOT_SAVED)));
  write_budget = -1;
  struct ax_shell_settings loaded;
  assert(ax_shell_settings_load(&api, &loaded) == AX_OK && loaded.generation == 1 &&
         loaded.values.status == 3);
  ax_u8 future[32];
  assert(ax_shell_settings_encode(&loaded.values, 2, future) == AX_OK);
  future[6] = 2;
  file_data("/System/Settings/shell.b", future, sizeof(future));
  KEYS(AX_KEY_F5, AX_KEY_F6, AX_KEY_F6);
  settings_page(s);
  END_KEYS;
  assert(s->settings.blocked == AX_E_ABI);
  ax_i32 fd = mock_open(0, "/System/Settings/shell.b", AX_PATH_READ);
  ax_u8 observed[32];
  assert(fd > 0 && mock_read(0, fd, observed, sizeof(observed)) == 32 && !mock_close(0, fd));
  assert(!memcmp(future, observed, sizeof(future)));
  shell_free(s);
  KEYS(AX_KEY_ON_C);
  assert(ax_shell_run(&api, &native_ops) == AX_OK);
  END_KEYS;
  assert(ax_shell_settings_load(&api, &loaded) == AX_E_ABI);
  assert(!live_handles && !live_allocations);
}

static void dual_volume_header(const char* directory) {
  setup(directory, "dual-volume-header");
  struct shell* s = shell_new();
  s->text_service = &native_text;
  s->text_context = &text_cookie;
  s->font_height = 12;
  s->preferences.status = AX_SHELL_STATUS_DUAL_BARS;
  s->capacity_cached = 3;
  s->disk.sectors = 4096;
  s->original_space.total_bytes = 4096;
  record_header = 1;
  for (ax_u32 language = 1; language <= 2; ++language) {
    s->language = language;
    s->disk_status = s->original_space_status = AX_OK;
    s->disk.free_sectors = 1024;
    s->original_space.free_bytes = 3072;
    header_labels = 0;
    draw(s, 0);
    /* Two volume identities, not an app title followed by its duplicate. */
    assert(header_labels == 2 && !strcmp(header_label[0].value, tr(s, AXS_ASPEX)) &&
           !strcmp(header_label[1].value, tr(s, AXS_OS)));
    assert(header_label[0].rect.x == 3 && header_label[1].rect.x == 131);
    for (unsigned i = 0; i < 2; ++i) {
      assert(text_width(s, header_label[i].value) <= header_label[i].rect.width);
      unsigned left = i ? 166 : 38, whites = 0;
      for (unsigned x = left; x < left + 88; ++x)
        assert(screens[screen_index][2][x] == 0); /* equal full-width outlines */
      for (unsigned x = left + 2; x < left + 86; ++x)
        whites += screens[screen_index][5][x] == 0;
      assert(whites == (i ? 63u : 21u)); /* independent 75% and 25% free */
    }
    s->disk.free_sectors = AX_STORAGE_UNKNOWN_FREE;
    s->original_space_status = AX_E_UNAVAILABLE;
    header_labels = 0;
    draw(s, 0);
    assert(header_labels == 4 && !strcmp(header_label[1].value, "?") &&
           !strcmp(header_label[3].value, "?"));
    assert(header_label[1].rect.x == 78 && header_label[3].rect.x == 206);
    /* Unknown values remain explicit, never rendered as a zero-capacity ratio. */
    s->disk.free_sectors = 1024;
    s->original_space_status = AX_OK;
    header_labels = 0;
    draw(s, 1);
    assert(header_labels == 3 && !strcmp(header_label[0].value, tr(s, AXS_TREE)) &&
           !strcmp(header_label[1].value, tr(s, AXS_ASPEX)) &&
           !strcmp(header_label[2].value, tr(s, AXS_OS)));
  }
  s->preferences.status = AX_SHELL_STATUS_HIDDEN;
  header_labels = 0;
  draw(s, 0);
  assert(header_labels == 1 && !strcmp(header_label[0].value, tr(s, AXS_APP_TITLE)));
  record_header = 0;
  shell_free(s);
}

static void capacity_cache(const char* directory) {
  setup(directory, "capacity-cache");
  struct shell* s = shell_new();
  assert(status_count == 1 && !space_count);
  draw(s, 0);
  draw(s, 0);
  refresh(s, 0, 0);
  assert(status_count == 1 && !space_count);
  s->preferences.status = AX_SHELL_STATUS_DUAL_BARS;
  draw(s, 0);
  draw(s, 0);
  assert(status_count == 1 && space_count == 1);
  assert(s->disk.sectors == 65536 && s->original_space.total_bytes == (128u << 20));
  invalidate_capacity(s);
  draw(s, 0);
  assert(status_count == 2 && space_count == 2);
  s->text_service = &native_text;
  s->text_context = &text_cookie;
  s->font_height = 12;
  s->disk.free_sectors = AX_STORAGE_UNKNOWN_FREE;
  s->preferences.status = AX_SHELL_STATUS_PERCENT;
  status_bar(s, 0);
  assert(!strcmp(last_draw, ax_shell_string(s->language, AXS_CAPACITY_UNAVAILABLE)));
  s->disk.sectors = s->disk.free_sectors = 0;
  s->preferences.status = AX_SHELL_STATUS_AVAILABLE_TOTAL;
  status_bar(s, 0);
  assert(!strcmp(last_draw, ax_shell_string(s->language, AXS_CAPACITY_UNAVAILABLE)));
  s->preferences.status = AX_SHELL_STATUS_HIDDEN;
  unsigned before = native_draws;
  status_bar(s, 0);
  assert(native_draws == before);
  for (ax_u32 mode = 0; mode <= AX_SHELL_STATUS_MAX; ++mode) {
    s->preferences.status = mode;
    draw(s, 0);
  }
  assert(status_count == 2 && space_count == 2);
  ax_u32 random = 123;
  for (unsigned i = 0; i < 1000; ++i) {
    random = random * 1664525u + 1013904223u;
    ax_u32 total = random | 1u;
    random = random * 1664525u + 1013904223u;
    ax_u32 available = random % total;
    assert(capacity_ratio(available, total, 100) == (uint64_t)available * 100u / total);
  }
  assert(capacity_ratio(0xFFFFFFFEu, 0xFFFFFFFFu, 100) == 99);
  assert(capacity_ratio(0xFFFFFFFFu, 0xFFFFFFFFu, 100) == 100);
  shell_free(s);
}

static void utf8_preview(const char* directory) {
  setup(directory, "utf8-preview");
  char data[2000];
  for (unsigned i = 0; i < 666; ++i)
    copy_bytes(data + i * 3u, &"中文"[(i % 2u) * 3u], 3);
  data[1998] = '\n';
  data[1999] = (char)0xFF;
  file_data("/Apps/UTF8.TXT", data, sizeof(data));
  struct shell* s = shell_new();
  s->ops = &native_ops;
  presentation(s);
  assert(clear(s));
  read_limit = 1; /* Split every multibyte sequence at the file transport boundary. */
  ax_i32 fd = mock_open(0, "/Apps/UTF8.TXT", AX_PATH_READ);
  assert(fd > 0);
  ax_u32 at = 0;
  while (at < sizeof(data)) {
    ax_i32 used = preview_page(s, fd, at, 1);
    assert(used > 0 && at + (ax_u32)used <= sizeof(data));
    at += (ax_u32)used;
    assert(at >= 1998u || at % 3u == 0);
    assert(!s->text_status);
  }
  assert(mock_close(0, fd) == AX_OK);
  assert(!strcmp(last_draw, "?"));
  shell_free(s);
}

static struct ax_shell_storage_usage usage_fixture;
static ax_status usage_result;
static ax_status test_usage(void* context, struct ax_shell_storage_usage* out) {
  assert(context == &language_cookie && out->size == sizeof(*out));
  *out = usage_fixture;
  return usage_result;
}
static void capacity_details(const char* directory) {
  setup(directory, "capacity-details");
  struct shell* s = shell_new();
  struct ax_shell_ops providers = native_ops;
  providers.storage_usage = test_usage;
  s->ops = &providers;
  s->preferences.language = AX_SHELL_LANGUAGE_ENGLISH;
  presentation(s);
  capacity(s, 1);
  disk_information_frame(s, 0);
  assert(!strcmp(capacity_summary, "Used 8.5M / 32.0M"));
  assert(!strcmp(capacity_free, "Free 23.4M"));
  usage_fixture = (struct ax_shell_storage_usage){
      sizeof(usage_fixture), 15u, 32u << 20, 16u << 20, 20u << 20, 4u << 20};
  read_storage_usage(s);
  assert(s->usage.known == 15u);
  disk_information_frame(s, 1);
  assert(!strcmp(capacity_summary, "Used 68.0M / 128.0M"));
  const char* expected[] = {"32.0M", "16.0M", "20.0M", "60.0M", "4.0M"};
  for (unsigned i = 0; i < 5; ++i)
    assert(!strcmp(capacity_values[i], expected[i]));
  assert(screens[screen_index][35][10] == 7);
  assert(screens[screen_index][35][75] == 4);
  assert(screens[screen_index][35][110] == 2);
  assert(screens[screen_index][35][200] == 0);
  assert(screens[screen_index][48][7] == 7 && screens[screen_index][62][7] == 4 &&
         screens[screen_index][76][7] == 2);
  /* Container usage is nested: original occupied categories total 68 MiB,
   * never 68 MiB plus the 8.5 MiB already counted inside the active file. */
  assert(s->usage.active_bytes + s->usage.backup_bytes + s->usage.other_bytes ==
         s->original_space.total_bytes - s->original_space.free_bytes);
  usage_fixture.known &= ~AX_SHELL_USAGE_BACKUPS;
  usage_fixture.backup_bytes = 0xFFFFFFFFu;
  read_storage_usage(s);
  disk_information_frame(s, 1);
  assert(!strcmp(capacity_values[1], "--") && !strcmp(capacity_values[0], "32.0M"));
  assert(screens[screen_index][35][75] == AX_LCD_DARK); /* No invented partial partition. */
  usage_fixture.known = 15u;
  read_storage_usage(s);
  assert(!(s->usage.known & 7u)); /* Inconsistent totals are not displayed. */
  usage_result = AX_E_IO;
  read_storage_usage(s);
  assert(!s->usage.known);
  usage_result = AX_OK;
  s->disk.free_sectors = AX_STORAGE_UNKNOWN_FREE;
  disk_information_frame(s, 0);
  assert(!strcmp(capacity_summary, "Used -- / 32.0M"));
  assert(!strcmp(capacity_free, "Free --"));
  s->disk_status = AX_E_RANGE;
  disk_information_frame(s, 0);
  assert(!strcmp(capacity_summary, "Used -- / --"));
  s->original_space_status = AX_E_UNAVAILABLE;
  disk_information_frame(s, 1);
  assert(!strcmp(capacity_summary, "Used -- / --"));
  assert(!strcmp(capacity_values[3], "--"));
  s->original_space_status = AX_OK;
  s->original_space.total_bytes = s->original_space.free_bytes = 0;
  disk_information_frame(s, 1);
  assert(!strcmp(capacity_summary, "Used -- / --"));
  KEYS(AX_KEY_F2, AX_KEY_F1, AX_KEY_F2, AX_KEY_F6);
  disk_information(s);
  END_KEYS;
  assert(!strcmp(capacity_summary, "Used 68.0M / 128.0M"));
  assert(status_count == 2 && space_count == 2);
  shell_free(s);
}
static struct ax_shell_telemetry telemetry_fixture;
static ax_status telemetry_result;
static unsigned telemetry_reads;
static unsigned hardware_reads, hardware_bad;
static ax_status hardware_snapshot_fixture(void* context, struct ax_hardware_snapshot* output) {
  assert(context == &surface_acquired && output->size == sizeof(*output));
  ++hardware_reads;
  *output = (struct ax_hardware_snapshot){.size = sizeof(*output),
                                          .version = AX_HARDWARE_VERSION,
                                          .valid = AX_HW_VALID_CPU | AX_HW_VALID_RTC_SECONDS,
                                          .cpu_hz = 24000000,
                                          .rtc_seconds = 13};
  return AX_OK;
}
static ax_status hardware_time_fixture(void* context, ax_u32* output) {
  (void)context;
  *output = 7;
  return AX_OK;
}
static const struct ax_hardware_api hardware_fixture = {
    sizeof(hardware_fixture), AX_HARDWARE_VERSION, hardware_snapshot_fixture,
    hardware_time_fixture};
static ax_status hardware_query_fixture(void* context, ax_u32 id, ax_u32 version,
                                        struct ax_service* output) {
  if (id != AX_SERVICE_HARDWARE)
    return mock_query(context, id, version, output);
  assert(output->size == sizeof(*output));
  *output = (struct ax_service){
      sizeof(*output),   id,     version, AX_SERVICE_UI_THREAD, sizeof(hardware_fixture),
      &hardware_fixture, context};
  if (hardware_bad)
    --output->table_bytes;
  return AX_OK;
}
static ax_status test_telemetry(void* context, struct ax_shell_telemetry* out) {
  assert(context == &language_cookie && out->size == sizeof(*out));
  ++telemetry_reads;
  *out = telemetry_fixture;
  return telemetry_result;
}
static void telemetry_headers(const char* directory) {
  setup(directory, "telemetry-headers");
  struct shell* s = shell_new();
  struct ax_shell_ops providers = native_ops;
  providers.telemetry = test_telemetry;
  s->ops = &providers;
  s->preferences.language = AX_SHELL_LANGUAGE_ENGLISH;
  presentation(s);
  telemetry_fixture = (struct ax_shell_telemetry){
      sizeof(telemetry_fixture),
      AX_SHELL_TELEMETRY_BATTERY_MV | AX_SHELL_TELEMETRY_CPU_HZ | AX_SHELL_TELEMETRY_CLOCK,
      0,
      0,
      13u * 3600u + 7u * 60u,
      2900u,
      66000000u};
  struct ax_shell_telemetry data;
  read_telemetry(s, &data);
  char line[64];
  s->preferences.status = AX_SHELL_STATUS_BATTERY;
  telemetry_text(s, line, &data);
  assert(!strcmp(line, "Battery 2.90V"));
  s->preferences.status = AX_SHELL_STATUS_CPU;
  telemetry_text(s, line, &data);
  assert(!strcmp(line, "CPU cfg 66MHz"));
  s->preferences.status = AX_SHELL_STATUS_CLOCK;
  telemetry_text(s, line, &data);
  assert(!strcmp(line, "Clock 13:07"));
  telemetry_fixture.known = 7u;
  telemetry_fixture.battery_percent = 84;
  telemetry_fixture.cpu_percent = 101;
  telemetry_fixture.clock_seconds = 86400;
  read_telemetry(s, &data);
  assert(data.known == AX_SHELL_TELEMETRY_BATTERY);
  s->preferences.status = AX_SHELL_STATUS_BATTERY;
  telemetry_text(s, line, &data);
  assert(!strcmp(line, "Battery 84%"));
  s->preferences.status = AX_SHELL_STATUS_CPU;
  telemetry_text(s, line, &data);
  assert(!strcmp(line, "CPU --"));
  telemetry_result = AX_E_UNAVAILABLE;
  read_telemetry(s, &data);
  assert(!data.known);
  telemetry_result = AX_OK;
  struct ax_api with_hardware = api;
  with_hardware.query_service = hardware_query_fixture;
  s->api = &with_hardware;
  telemetry_fixture.known = AX_SHELL_TELEMETRY_CPU;
  telemetry_fixture.cpu_percent = 65;
  read_telemetry(s, &data);
  assert(data.known == AX_SHELL_TELEMETRY_CPU_HZ && hardware_reads == 1);
  telemetry_text(s, line, &data);
  assert(!strcmp(line, "CPU cfg 24MHz"));
  s->preferences.status = AX_SHELL_STATUS_CLOCK;
  telemetry_text(s, line, &data);
  assert(!strcmp(line, "Clock --")); /* A raw RTC count has no wall-clock epoch. */
  hardware_bad = 1;
  read_telemetry(s, &data);
  assert(!data.known && hardware_reads == 1);
  hardware_bad = 0;
  providers.telemetry = NULL;
  read_telemetry(s, &data);
  assert(data.known == AX_SHELL_TELEMETRY_CPU_HZ && hardware_reads == 2);
  providers.telemetry = test_telemetry;
  s->api = &api;
  telemetry_reads = 0;
  s->preferences.status = AX_SHELL_STATUS_REMAINING;
  draw(s, 0);
  header_tick(s);
  assert(!telemetry_reads);
  s->preferences.status = AX_SHELL_STATUS_CLOCK;
  draw(s, 0);
  assert(telemetry_reads == 1);
  KEYS(AX_KEY_NONE, AX_KEY_NONE, AX_KEY_NONE, AX_KEY_NONE, AX_KEY_NONE, AX_KEY_NONE, AX_KEY_NONE,
       AX_KEY_NONE, AX_KEY_NONE, AX_KEY_NONE, AX_KEY_ON_C);
  assert(key(s) == AX_KEY_ON_C);
  END_KEYS;
  assert(telemetry_reads == 2);
  clear(s); /* A dialog does not receive file-browser header ticks. */
  header_tick(s);
  assert(telemetry_reads == 2);
  shell_free(s);
}

static void migration_recovery_message(const char* directory) {
  setup(directory, "migration-recovery-message");
  struct shell* s = shell_new();
  struct ax_shell_ops providers = native_ops;
  providers.migrate = mock_migrate;
  s->ops = &providers;
  const char* repair[] = {"Disk needs repair", "磁盘需要修复"};
  record_migration = 1;
  for (ax_u32 language = 1; language <= 2; ++language) {
    s->preferences.language = language;
    presentation(s);
    migration_result = AX_E_DIRTY;
    KEYS(AX_KEY_F6);
    migrate_data(s, 0);
    END_KEYS;
    assert(s->migration_status == AX_E_DIRTY && !create_count && !launch_count);
    assert(!strcmp(migration_heading, repair[language - 1u]));
    assert(!strcmp(migration_detail, ax_shell_string(language, AXS_ORIGINAL_FILES_RETAINED)));
    migration_result = AX_E_IO;
    KEYS(AX_KEY_F6);
    migrate_data(s, 0);
    END_KEYS;
    assert(s->migration_status == AX_E_IO);
    assert(!strcmp(migration_heading, ax_shell_string(language, AXS_DATA_MIGRATION_INCOMPLETE)));
  }
  record_migration = 0;
  shell_free(s);
}

int main(int argc, char** argv) {
  assert(argc == 2 && setlocale(LC_CTYPE, "C.UTF-8"));
  strings_and_language();
  bridge_and_layout(argv[1]);
  persistent_page(argv[1]);
  dual_volume_header(argv[1]);
  capacity_cache(argv[1]);
  capacity_details(argv[1]);
  telemetry_headers(argv[1]);
  utf8_preview(argv[1]);
  migration_recovery_message(argv[1]);
  assert(opened == closed && !live_handles && !live_allocations);
  puts("Shell localization, UTF-8 layout, settings failures and cached capacity: PASS");
  return 0;
}
