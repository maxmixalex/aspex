/* Executed as a packaged ARM AXF against the explicit synchronous API fixture. */
#include "aspex_cpp.hpp"
#include <algorithm>
#include <array>
#include <cstdint>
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
struct Guard {
  FILE* trace;
  int& destroyed;
  std::unique_ptr<int> owned = std::make_unique<int>(71);
  ~Guard() {
    if (*owned == 71 && std::fputc('D', trace) != EOF)
      ++destroyed;
  }
};
struct alignas(64) Aligned {
  int value = 39;
};
} // namespace

int main() {
  ax_u32 mode = aspex_api()->key_wait(0);
  std::unique_ptr<FILE, CloseFile> trace(std::fopen("cpp-contract.txt", "w"));
  if (!trace || std::fputc('B', trace.get()) == EOF)
    return 10;
  int destroyed = 0;
  {
    Guard guard{trace.get(), destroyed};
    if (!mode) {
      std::array<int, 5> seed{9, 2, 7, 1, 5};
      std::vector<int> values(seed.begin(), seed.end());
      std::sort(values.begin(), values.end());
      if (values != std::vector<int>({1, 2, 5, 7, 9}))
        return 11;
      auto aligned = std::make_unique<Aligned>();
      if (reinterpret_cast<std::uintptr_t>(aligned.get()) % alignof(Aligned) ||
          aligned->value != 39)
        return 12;
      void* zero = ::operator new(0);
      void* another = ::operator new(0, std::nothrow);
      void* aligned_zero = ::operator new(0, std::align_val_t(64), std::nothrow);
      bool valid = zero && another && aligned_zero && zero != another &&
                   !(reinterpret_cast<std::uintptr_t>(aligned_zero) % 64);
      ::operator delete(zero);
      ::operator delete(another, std::nothrow);
      ::operator delete(aligned_zero, std::align_val_t(64), std::nothrow);
      if (!valid)
        return 13;
      volatile std::size_t zero_elements = 0;
      auto empty_array = std::unique_ptr<char[]>(new (std::nothrow) char[zero_elements]);
      if (!empty_array)
        return 14;
    } else {
      volatile std::size_t request = 1u << 20;
      if (mode == 1) {
        auto refused = std::unique_ptr<char[]>(new (std::nothrow) char[request]);
        if (refused || std::fputc('N', trace.get()) == EOF)
          return 15;
      } else {
        void* unreachable = ::operator new(request);
        static_cast<volatile char*>(unreachable)[0] = 'X';
        ::operator delete(unreachable);
        return 16; // Ordinary allocation failure must terminate through exit value 125.
      }
    }
  }
  if (destroyed != 1)
    return 17;
  return std::fclose(trace.release()) ? 18 : 0;
}
