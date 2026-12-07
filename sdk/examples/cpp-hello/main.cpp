/* Independent synchronous C++17 app; no exception or background task. */
#include "aspex_cpp.hpp"
#include "aspex_display.h"
#include "aspex_text.h"
#include <algorithm>
#include <array>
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
} // namespace

int main() {
  const ax_api* api = aspex_api();
  std::array<int, 5> seed{9, 2, 7, 1, 5};
  std::vector<int> values(seed.begin(), seed.end());
  std::sort(values.begin(), values.end());
  auto message = std::unique_ptr<char[]>(new (std::nothrow) char[64]);
  if (!message)
    return 1;
  std::snprintf(message.get(), 64, "C++17: %d %d %d %d %d", values[0], values[1], values[2],
                values[3], values[4]);
  {
    File file(std::fopen("cpp-hello.txt", "w"));
    if (!file || std::fprintf(file.get(), "%s\n", message.get()) < 0)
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
  aspex_draw_text(api, surface, 6, 12, "ASPEX C++ HELLO", 7);
  aspex_draw_text(api, surface, 6, 36, message.get(), 7);
  aspex_draw_text(api, surface, 6, 58, "Saved: cpp-hello.txt", 7);
  aspex_draw_text(api, surface, 6, 102, "F6 OR ON TO SHELL", 7);
  ax_status presented = aspex_display_present(api);
  if (presented != AX_OK && presented != AX_E_UNAVAILABLE) {
    (void)api->managed_redraw(api->context);
    return 6;
  }
  /* Older APIs and absent providers retain the original periodic refresh. */
  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return api->managed_redraw(api->context) == AX_OK ? 0 : 7;
  }
}
