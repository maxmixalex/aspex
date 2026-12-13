/* SPDX-License-Identifier: MIT. Borrowed C++ views of caller-owned ID6 objects. */
#ifndef ASPEX_SYNC_CPP_HPP
#define ASPEX_SYNC_CPP_HPP

#include "ax_sync.h"
#include <cstddef>
#include <cstdint>
#include <type_traits>

#if __cplusplus < 201703L
#error "Aspex synchronization views require C++17"
#endif

namespace aspex {
/* Views do not own native resources and their destructors do not destroy them.
 * The referenced C objects, queue storage and ax_sync must stay at fixed
 * addresses until every worker has joined and destroy() succeeds. In
 * particular, a BUSY return is not permission to discard the backing owner.
 * These operations use no C/C++ allocation, exception, TLS or std::thread. */
class semaphore {
  ax_sync_semaphore& state_;

public:
  explicit semaphore(ax_sync_semaphore& state) noexcept : state_(state) {}
  ax_status initialize(const ax_sync& sync, ax_u32 initial, ax_u32 limit) noexcept {
    return ax_sync_semaphore_init(&state_, &sync, initial, limit);
  }
  ax_status take(ax_u32 amount, ax_u32 ticks = 0) noexcept {
    return ax_sync_semaphore_take(&state_, amount, ticks);
  }
  ax_status give(ax_u32 amount, ax_u32 ticks = 0) noexcept {
    return ax_sync_semaphore_give(&state_, amount, ticks);
  }
  ax_status close(ax_u32 ticks = 0) noexcept {
    return ax_sync_semaphore_close(&state_, ticks);
  }
  ax_status destroy() noexcept {
    return ax_sync_semaphore_destroy(&state_);
  }
};

template <class Item> class queue {
  static constexpr std::size_t item_bytes = sizeof(Item);
  static_assert(std::is_trivially_copyable_v<Item>, "Queue items must permit byte copying");
  static_assert(item_bytes <= UINT32_MAX, "Queue item is too large");
  ax_sync_queue& state_;

public:
  explicit queue(ax_sync_queue& state) noexcept : state_(state) {}
  template <std::size_t Count>
  ax_status initialize(const ax_sync& sync, Item (&storage)[Count]) noexcept {
    static_assert(Count > 0 && Count <= UINT32_MAX / item_bytes, "Invalid queue capacity");
    return ax_sync_queue_init(&state_, &sync, storage, static_cast<ax_u32>(sizeof(storage)),
                              static_cast<ax_u32>(Count), static_cast<ax_u32>(item_bytes));
  }
  ax_status put(const Item& item, ax_u32 ticks = 0) noexcept {
    if (state_.item_bytes != item_bytes)
      return AX_E_ARGUMENT;
    return ax_sync_queue_put(&state_, &item, ticks);
  }
  ax_status get(Item& item, ax_u32 ticks = 0) noexcept {
    if (state_.item_bytes != item_bytes)
      return AX_E_ARGUMENT;
    return ax_sync_queue_get(&state_, &item, ticks);
  }
  ax_status close(ax_u32 ticks = 0) noexcept {
    return ax_sync_queue_close(&state_, ticks);
  }
  ax_status destroy() noexcept {
    return ax_sync_queue_destroy(&state_);
  }
};

class events {
  ax_sync_events& state_;

public:
  explicit events(ax_sync_events& state) noexcept : state_(state) {}
  ax_status initialize(const ax_sync& sync, ax_u32 bits = 0) noexcept {
    return ax_sync_events_init(&state_, &sync, bits);
  }
  ax_status set(ax_u32 bits, ax_u32 ticks = 0) noexcept {
    return ax_sync_events_set(&state_, bits, ticks);
  }
  ax_status clear(ax_u32 bits, ax_u32 ticks = 0) noexcept {
    return ax_sync_events_clear(&state_, bits, ticks);
  }
  ax_status wait(ax_u32 mask, bool all, bool consume, ax_u32 ticks, ax_u32& observed) noexcept {
    return ax_sync_events_wait(&state_, mask, all, consume, ticks, &observed);
  }
  ax_status close(ax_u32 ticks = 0) noexcept {
    return ax_sync_events_close(&state_, ticks);
  }
  ax_status destroy() noexcept {
    return ax_sync_events_destroy(&state_);
  }
  ax_sync_events* native() const noexcept {
    return &state_;
  }
};

class timer {
  ax_sync_timer& state_;

public:
  explicit timer(ax_sync_timer& state) noexcept : state_(state) {}
  ax_status initialize(const ax_sync& sync) noexcept {
    return ax_sync_timer_init(&state_, &sync);
  }
  ax_status start(events destination, ax_u32 bits, ax_u32 first_ticks, ax_u32 period_ticks,
                  ax_u32 stack_bytes) noexcept {
    return ax_sync_timer_start(&state_, destination.native(), bits, first_ticks, period_ticks,
                               stack_bytes);
  }
  ax_status stop(ax_u32 ticks = 0) noexcept {
    return ax_sync_timer_stop(&state_, ticks);
  }
  ax_status join(ax_u32 ticks, ax_i32& result) noexcept {
    return ax_sync_timer_join(&state_, ticks, &result);
  }
  ax_status destroy() noexcept {
    return ax_sync_timer_destroy(&state_);
  }
};
} // namespace aspex
#endif
