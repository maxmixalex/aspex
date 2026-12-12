/* Independent synchronous C++17 app; no exception or background task. */
#include "aspex_cpp.hpp"
#include "aspex_display.h"
#include "aspex_text.h"
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdio>
#include <memory>
#include <new>
#include <vector>

namespace {
struct CloseFile {
  void operator()(FILE* file) const noexcept {
    if (file)
      std::fclose(file);
  }
};
using File = std::unique_ptr<FILE, CloseFile>;

/* Keep the optional example's '+' local; ordinary C apps retain their font. */
void draw_text(const ax_api* api, void* surface, ax_i32 x, ax_i32 y, const char* text) {
  for (; *text && x <= 250; ++text, x += 6) {
    if (*text == '+') {
      for (ax_i32 i = 0; i < 5; ++i) {
        api->pixel(surface, x + i, y + 3, 7);
        api->pixel(surface, x + 2, y + 1 + i, 7);
      }
    } else {
      const char glyph[] = {*text, 0};
      aspex_draw_text(api, surface, x, y, glyph, 7);
    }
  }
}
} // namespace

int main() {
  const ax_api* api = aspex_api();
  std::array<int, 5> seed{9, 2, 7, 1, 5};
  std::vector<int> values(seed.begin(), seed.end());
  std::sort(values.begin(), values.end());
  auto message = std::unique_ptr<char[]>(new (std::nothrow) char[64]);
  if (!message)
    return 1;
  const char prefix[] = "C++17:";
  char* end = std::copy(std::begin(prefix), std::end(prefix) - 1, message.get());
  for (int value : values) {
    if (end == message.get() + 63)
      return 8;
    *end++ = ' ';
    const auto converted = std::to_chars(end, message.get() + 63, value);
    if (converted.ec != std::errc{})
      return 8;
    end = converted.ptr;
  }
  *end = 0;
  const auto length = static_cast<std::size_t>(end - message.get());
  {
    File file(std::fopen("cpp-hello.txt", "w"));
    if (!file || std::fwrite(message.get(), 1, length, file.get()) != length ||
        std::fwrite("\n", 1, 1, file.get()) != 1)
      return 2;
    if (std::fflush(file.get()))
      return 3;
    if (std::fclose(file.release()))
      return 4;
  }
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 5;
  for (ax_i32 y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  draw_text(api, surface, 6, 12, "ASPEX C++ HELLO");
  draw_text(api, surface, 6, 36, message.get());
  draw_text(api, surface, 6, 58, "Saved: cpp-hello.txt");
  draw_text(api, surface, 6, 102, "F6 OR ON TO SHELL");
  ax_status presented = aspex_display_present(api);
  if (presented != AX_OK && presented != AX_E_UNAVAILABLE)
    return 6;
  /* Older APIs and absent providers retain the original periodic refresh. */
  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return 0;
  }
}
