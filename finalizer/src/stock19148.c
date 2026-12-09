#include "ax_fence.h"
#include "glyphs.h"
#include <stddef.h>

/* Exact Rev19148 private adapter. The image builder pins the complete original
 * input. It is deliberately separate from the Runtime and application ABI. */
struct stock_context {
  uint32_t surface[12];
};
struct arena_prefix {
  struct stock_context stock;
  struct ax_fence_state state;
  struct ax_fence_inventory inventory;
  struct ax_fence_directory_entry entry;
  struct ax_fence_file_probe file;
  struct ax_fence_content content;
  uint8_t buffer[AX_FENCE_CONTENT_BYTES];
};

void* ax_fence_allocate(uint32_t incoming_sp) {
  void* owner = 0;
  int32_t status = ((int32_t (*)(void**, uint32_t, uint32_t, uint32_t))0xEF4C1u)(
      &owner, AX_FENCE_ARENA_BYTES, 1, 2);
  /* Failed allocation can leave a rollback value in owner; it is not ours. */
  if (status || !owner)
    return 0;
  uint32_t address = (uint32_t)owner;
  if ((address & 7u) || address > UINT32_MAX - AX_FENCE_ARENA_BYTES ||
      (address <= incoming_sp && incoming_sp - address < AX_FENCE_ARENA_BYTES) ||
      ((int32_t (*)(void*, uint32_t))0xEF3D1u)(owner, AX_FENCE_ARENA_BYTES)) {
    ((void (*)(void*))0xEF50Fu)(owner);
    return 0;
  }
  /* Only owned bytes are written. Keep a separate low-stack canary and leave
   * the first 4 KiB for persistent diagnostic state outside the call stack. */
  volatile uint32_t* words = owner;
  for (uint32_t i = 0; i < AX_FENCE_ARENA_BYTES / 4; ++i)
    words[i] = 0xa5a5a5a5u;
  words[AX_FENCE_ARENA_PREFIX / 4] = AX_FENCE_STACK_CANARY;
  return owner;
}

__attribute__((noinline)) void ax_fence_probe_record(const struct ax_fence_inventory* inventory,
                                                     const struct ax_fence_directory_entry* entry) {
  __asm__ volatile("" : : "r"(inventory), "r"(entry) : "memory");
}

__attribute__((noinline)) void ax_fence_file_record(const struct ax_fence_file_probe* file,
                                                    const struct ax_fence_directory_entry* entry) {
  __asm__ volatile("" : : "r"(file), "r"(entry) : "memory");
}

#ifndef ASPEX_FENCE_OPEN_EXISTING_UPDATE
__attribute__((noinline)) void ax_fence_content_record(const struct ax_fence_content* content,
                                                       const uint8_t* data) {
  __asm__ volatile("" : : "r"(content), "r"(data) : "memory");
}
#endif

__attribute__((noinline)) void ax_fence_pass_record(uint32_t pass) {
  __asm__ volatile("" : : "r"(pass) : "memory");
}

#ifndef ASPEX_FENCE_OPEN_EXISTING_UPDATE
static int32_t capture_file(int32_t handle, const struct ax_fence_directory_entry* entry) {
  struct arena_prefix* owned = (void*)((uint8_t*)entry - offsetof(struct arena_prefix, entry));
  owned->content.ordinal = owned->inventory.seen;
  const struct ax_fence_content_ops ops = {(int32_t (*)(int32_t, void*, uint32_t))0x29001u,
                                           ax_fence_content_record};
  return ax_fence_read_file(&owned->content, &ops, handle, entry->size, owned->buffer);
}
#endif

static void inspect_entry(const struct ax_fence_inventory* inventory,
                          const struct ax_fence_directory_entry* entry) {
  ax_fence_probe_record(inventory, entry);
  if (!entry)
    return;
  struct arena_prefix* owned =
      (void*)((uint8_t*)inventory - offsetof(struct arena_prefix, inventory));
  const struct ax_fence_file_ops ops = {(int32_t (*)(const uint16_t*, const char*))0x3B0945u,
                                        (int32_t (*)(int32_t))0x28F59u, ax_fence_file_record,
#ifdef ASPEX_FENCE_OPEN_EXISTING_UPDATE
                                        0};
#else
                                        capture_file};
#endif
  ax_fence_check_file(&owned->file, &ops, entry);
}

static int32_t cwd(void* context) {
  (void)context;
  return ((int32_t (*)(const char*))0x3B0E89u)("A:/");
}

static int32_t surface(void* context) {
  struct stock_context* stock = context;
  /* Own a flat, parentless surface in the guarded private arena. The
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

uint32_t ax_fence_run(int32_t fs_status, uint32_t incoming_sp, uint32_t incoming_lr, void* arena) {
  struct arena_prefix* owned = arena;
  struct stock_context* stock = &owned->stock;
  struct ax_fence_state* state = &owned->state;
  const struct ax_fence_ops ops = {
      sizeof(struct ax_fence_ops), stock, cwd, surface, display, keyboard, reason, key_wait, paint};
  volatile uint8_t* inventory_bytes = (volatile uint8_t*)&owned->inventory;
  for (uint32_t i = 0; i < sizeof(owned->inventory); ++i)
    inventory_bytes[i] = 0;
  owned->inventory.first_status = AX_FENCE_E_UNAVAILABLE;
  owned->inventory.close_status = AX_FENCE_E_UNAVAILABLE;
  owned->inventory.status = AX_FENCE_E_UNAVAILABLE;
  owned->inventory.handle = -1;
  volatile uint8_t* file_bytes = (volatile uint8_t*)&owned->file;
  for (uint32_t i = 0; i < sizeof(owned->file); ++i)
    file_bytes[i] = 0;
  owned->file.open_status = owned->file.close_status = AX_FENCE_E_UNAVAILABLE;
  owned->file.handle = -1;
  if (ax_fence_prepare(state, &ops, fs_status, incoming_sp, incoming_lr) != AX_FENCE_OK)
    return 1;
  if ((state->flags & (AX_FENCE_FS_READY | AX_FENCE_CWD_READY)) ==
      (AX_FENCE_FS_READY | AX_FENCE_CWD_READY)) {
    const struct ax_fence_inventory_ops io = {
        (int32_t (*)(struct ax_fence_directory_entry*, const char*))0x3B0D59u,
        (int32_t (*)(int32_t, struct ax_fence_directory_entry*))0x3B0BA9u,
        (int32_t (*)(int32_t))0x28F59u, inspect_entry};
    for (uint32_t pass = 1; pass <= 2; ++pass) {
      if (pass == 2) {
        for (uint32_t i = 0; i < sizeof(owned->file); ++i)
          file_bytes[i] = 0;
        owned->file.open_status = owned->file.close_status = AX_FENCE_E_UNAVAILABLE;
        owned->file.handle = -1;
      }
      owned->content.pass = pass;
      ax_fence_pass_record(pass);
      ax_fence_inventory(&owned->inventory, &io, &owned->entry);
      if (owned->inventory.status || owned->file.status || owned->inventory.owns_handle ||
          owned->file.owns_handle)
        break;
    }
  }
  while (ax_fence_poll(state, &ops) == AX_FENCE_OK)
    if (state->last_key == 5u && !owned->inventory.owns_handle && !owned->file.owns_handle)
      break; /* Ordinary F6 terminates only this diagnostic invocation. */
  /* Never free with an uncertain original handle or a damaged stack bound.
   * Both outcomes park permanently; neither resumes manager restoration. */
  return !owned->inventory.owns_handle && !owned->file.owns_handle &&
         ((volatile uint32_t*)arena)[AX_FENCE_ARENA_PREFIX / 4] == AX_FENCE_STACK_CANARY;
}

_Static_assert(sizeof(struct stock_context) == 48, "owned flat surface prefix");
_Static_assert(offsetof(struct arena_prefix, file) == 180, "observed synchronous file owner");
_Static_assert(offsetof(struct arena_prefix, content) == 212, "observed content state");
_Static_assert(offsetof(struct arena_prefix, buffer) == 244, "bounded content buffer");
_Static_assert(sizeof(struct ax_fence_ops) == 36, "ARM internal operation table");
_Static_assert(sizeof(struct arena_prefix) < AX_FENCE_ARENA_PREFIX,
               "arena state leaves owned stack");
