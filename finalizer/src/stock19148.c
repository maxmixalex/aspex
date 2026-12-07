#include "ax_fence.h"
#include "glyphs.h"

/* Exact Rev19148 private adapter. The image builder pins the complete original
 * input. It is deliberately separate from the Runtime and application ABI. */
struct stock_context {
  uint32_t surface[12];
};

static int32_t cwd(void* context) {
  (void)context;
  return ((int32_t (*)(const char*))0x3B0E89u)("A:/");
}

static int32_t surface(void* context) {
  struct stock_context* stock = context;
  /* Own a flat, parentless surface on the fenced primary-thread stack. The
   * original pixel path reads only this prefix and the fixed original buffer.
   * Never dereference the heap-owned G0 pointer at 0x91A8, invoke its complete
   * constructor, or copy a possibly damaged original object. */
  for (uint32_t i = 0; i < 12; ++i)
    stock->surface[i] = 0;
  stock->surface[2] = 256;
  stock->surface[3] = 127;
  stock->surface[4] = 0x1168C;
  stock->surface[9] = 86;
  return AX_FENCE_OK;
}

static int32_t display(void* context) {
  const struct stock_context* stock = context;
  ((void (*)(uint32_t, uint32_t))0x13A4B1u)(stock->surface[4], 100);
  /* Only the original request returned. This does not certify LCD or DMA. */
  return AX_FENCE_OK;
}

static int32_t keyboard(void* context, uint32_t* flags) {
  (void)context;
  volatile uint32_t* queue = (volatile uint32_t*)0xA38Cu;
  volatile uint32_t* timer = (volatile uint32_t*)0xA374u;
  *flags = 0;
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
  if (*queue != 0)
    return AX_FENCE_E_STATE;
  int32_t timer_status = ((int32_t (*)(volatile uint32_t*))0x2DCD7u)(timer);
  int32_t queue_status =
      ((int32_t (*)(volatile uint32_t*, const char*, uint32_t, void*, uint32_t))0xE83D5u)(
          queue, "Aspex F keys", 1, (void*)0xA37Cu, 16);
  // NOLINTBEGIN(clang-analyzer-core.FixedAddressDereference)
  if (queue_status != 0 || queue[0] != 0x51554555u || queue[2] != 1 || queue[3] != 4 ||
      queue[4] != 0 || queue[5] != 4 || queue[6] != 0xA37Cu || queue[7] != 0xA38Cu ||
      queue[8] != 0xA37Cu || queue[9] != 0xA37Cu)
    return queue_status ? queue_status : AX_FENCE_E_STATE;
  *flags = AX_FENCE_QUEUE_READY;
  if (timer_status != 0 || *timer >= 4)
    return timer_status ? timer_status : AX_FENCE_E_UNAVAILABLE;
  // NOLINTEND(clang-analyzer-core.FixedAddressDereference)
  *flags |= AX_FENCE_TIMER_READY;
  ((void (*)(uint32_t))0x2D8C9u)(0);
  *flags |= AX_FENCE_SCANNER_REQUESTED;
  return AX_FENCE_OK;
}

static int32_t reason(void* context, uint32_t* value) {
  (void)context;
  return ((int32_t (*)(uint32_t, uint32_t*))0x26CE7u)(45, value);
}

static uint32_t key_wait(void* context, uint32_t timeout) {
  (void)context;
  return ((uint32_t (*)(uint32_t))0x13A7BFu)(timeout);
}

static void text(struct stock_context* stock, uint32_t x, uint32_t y, const char* value) {
  for (; *value && x <= 250; ++value, x += 6) {
    uint32_t index;
    if (*value >= 'A' && *value <= 'Z')
      index = (uint32_t)(*value - 'A');
    else if (*value >= '0' && *value <= '9')
      index = 26u + (uint32_t)(*value - '0');
    else
      continue;
    for (uint32_t row = 0; row < 7; ++row)
      for (uint32_t column = 0; column < 5; ++column)
        if (ax_fence_glyphs[index][row] & (16u >> column))
          ((void (*)(void*, uint32_t, uint32_t, uint32_t))0x1A3B27u)(stock->surface, x + column,
                                                                     y + row, 7);
  }
}

static void number(struct stock_context* stock, uint32_t y, const char* label, uint32_t value) {
  static const char hex[] = "0123456789ABCDEF";
  char digits[9];
  for (uint32_t i = 0; i < 8; ++i)
    digits[i] = hex[(value >> (28u - i * 4u)) & 15u];
  digits[8] = 0;
  text(stock, 4, y, label);
  text(stock, 100, y, digits);
}

static void paint(void* context, const struct ax_fence_state* state) {
  struct stock_context* stock = context;
  /* Original 86-byte rows, 127 rows. No MMIO, display mode or interrupt change. */
  volatile uint8_t* pixels = (volatile uint8_t*)0x1168Cu;
  for (uint32_t i = 0; i < 86u * 127u; ++i)
    // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
    pixels[i] = 0;
  text(stock, 4, 3, "ASPEX RECOVERY DIAGNOSTICS");
  text(stock, 4, 15, "OBJECT RESTORE BLOCKED");
  number(stock, 29, "FS", (uint32_t)state->fs_status);
  number(stock, 40, "CWD", (uint32_t)state->cwd_status);
  number(stock, 51, "DISPLAY", (uint32_t)state->display_status);
  number(stock, 62, "KEYBOARD", (uint32_t)state->keyboard_status);
  number(stock, 73, "KEY FLAGS", state->keyboard_flags);
  number(stock, 84, "BOOT REASON", state->reason);
  number(stock, 95, "LAST KEY", state->last_key);
  number(stock, 106, "KEY COUNT", state->key_count);
  text(stock, 4, 118, "NO UNINSTALL ACTION AVAILABLE");
}

void ax_fence_run(int32_t fs_status, uint32_t incoming_sp, uint32_t incoming_lr) {
  struct stock_context stock;
  struct ax_fence_state state;
  const struct ax_fence_ops ops = {sizeof(struct ax_fence_ops),
                                   &stock,
                                   cwd,
                                   surface,
                                   display,
                                   keyboard,
                                   reason,
                                   key_wait,
                                   paint};
  if (ax_fence_prepare(&state, &ops, fs_status, incoming_sp, incoming_lr) != AX_FENCE_OK)
    return;
  while (ax_fence_poll(&state, &ops) == AX_FENCE_OK) {
  }
  /* The assembly caller parks permanently; never return to original restore. */
}

_Static_assert(sizeof(struct stock_context) == 48, "owned flat surface prefix");
_Static_assert(sizeof(struct ax_fence_ops) == 36, "ARM internal operation table");
