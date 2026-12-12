/* Synthetic synchronous transfer provider; draw runs in the actual ARM helper. */
#include "ax_archive_usb_ui.h"
#include "ax_diagnostic.h"
#include "ax_storage_view.h"

#include <stddef.h>

_Static_assert(sizeof(struct ax_diagnostic_context) == 44, "diagnostic context ABI");
_Static_assert(offsetof(struct ax_diagnostic_context, transfer_view) == 40, "prefix ABI");
_Static_assert(sizeof(struct ax_storage_presenter) == 12, "presenter ABI");
_Static_assert(sizeof(struct ax_storage_view) == 20, "view ABI");

__attribute__((noinline)) void fixture_mark(unsigned value) {
  __asm__ volatile("" : : "r"(value) : "memory");
}

ax_status fixture_transfer(void* context, const struct ax_storage_presenter* presenter) {
  if (!context || !presenter || presenter->size != sizeof(*presenter) || !presenter->context ||
      !presenter->draw)
    return AX_E_ARGUMENT;
  fixture_mark(10);
  struct ax_storage_view view = {sizeof(view), 0, 0, 0x7fffffffu, 0xffffffffu};
  for (unsigned phase = 0; phase < 3; ++phase) {
    view.phase = phase;
    view.flags =
        AX_STORAGE_VIEW_FULL |
        (phase == 0   ? AX_STORAGE_VIEW_CONNECTED | AX_STORAGE_VIEW_READ | AX_STORAGE_VIEW_WRITTEN
         : phase == 1 ? AX_STORAGE_VIEW_DISCONNECTED
                      : 0);
    presenter->draw(presenter->context, &view);
    fixture_mark(phase);
  }
  fixture_mark(11);
  return AX_OK;
}
