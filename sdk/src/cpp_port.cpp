/* Explicit, invocation-local C++17 allocation for the synchronous SDK profile.
 * No C++ exception, unwinder, thread, TLS or native OS service is introduced. */
#include "aspex_cpp.hpp"
#include <cstdlib>
#include <malloc.h>
#include <new>
#include <unistd.h>

namespace {
void* allocate(std::size_t size, std::size_t alignment, bool recoverable) noexcept {
  if (!size)
    size = 1;
  void* result = alignment ? memalign(alignment, size) : std::malloc(size);
  if (!result && !recoverable)
    _exit(aspex::allocation_failure_exit);
  return result;
}
} // namespace

/* The pinned nano library's exception-free diagnostic helpers call abort.
 * Signals/process death do not exist here; use the existing C entry's terminal
 * return path, then its stream cleanup and Runtime-owned allocation cleanup. */
extern "C" void abort(void) {
  _exit(aspex::contract_failure_exit);
}

namespace std {
const nothrow_t nothrow{};
} // namespace std

void* operator new(std::size_t size) {
  return allocate(size, 0, false);
}
void* operator new[](std::size_t size) {
  return allocate(size, 0, false);
}
void* operator new(std::size_t size, const std::nothrow_t&) noexcept {
  return allocate(size, 0, true);
}
void* operator new[](std::size_t size, const std::nothrow_t&) noexcept {
  return allocate(size, 0, true);
}
void* operator new(std::size_t size, std::align_val_t alignment) {
  return allocate(size, static_cast<std::size_t>(alignment), false);
}
void* operator new[](std::size_t size, std::align_val_t alignment) {
  return allocate(size, static_cast<std::size_t>(alignment), false);
}
void* operator new(std::size_t size, std::align_val_t alignment, const std::nothrow_t&) noexcept {
  return allocate(size, static_cast<std::size_t>(alignment), true);
}
void* operator new[](std::size_t size, std::align_val_t alignment, const std::nothrow_t&) noexcept {
  return allocate(size, static_cast<std::size_t>(alignment), true);
}
void operator delete(void* data) noexcept {
  std::free(data);
}
void operator delete[](void* data) noexcept {
  std::free(data);
}
void operator delete(void* data, std::size_t) noexcept {
  std::free(data);
}
void operator delete[](void* data, std::size_t) noexcept {
  std::free(data);
}
void operator delete(void* data, const std::nothrow_t&) noexcept {
  std::free(data);
}
void operator delete[](void* data, const std::nothrow_t&) noexcept {
  std::free(data);
}
void operator delete(void* data, std::align_val_t) noexcept {
  std::free(data);
}
void operator delete[](void* data, std::align_val_t) noexcept {
  std::free(data);
}
void operator delete(void* data, std::size_t, std::align_val_t) noexcept {
  std::free(data);
}
void operator delete[](void* data, std::size_t, std::align_val_t) noexcept {
  std::free(data);
}
void operator delete(void* data, std::align_val_t, const std::nothrow_t&) noexcept {
  std::free(data);
}
void operator delete[](void* data, std::align_val_t, const std::nothrow_t&) noexcept {
  std::free(data);
}
