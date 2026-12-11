#include "stock_profile.h"
#include "ax_catalog.h"
#include "aspex_boot.h"

struct stock_event {
  void* widget;
  uint32_t type;
  uint8_t key;
};
#define STOCK_KEY_EVENT 1u
#define STOCK_APPS_KEY 12u
#define ASPEX_ALPHA_APPS_KEY 114u

/* These wrappers are installed in the original manager's event-dispatch
 * slots, not in the keyboard driver or KeyWait. The original preprocessor
 * retains first-refusal, Shift/Alpha-lock semantics and latch cleanup. */
int ax_platform_preprocess(struct stock_event* event) {
  const uint8_t* manager = ax_catalog_stock_manager();
  int shortcut = event && manager && event->type == STOCK_KEY_EVENT &&
                 event->key == STOCK_APPS_KEY && !manager[4] && (manager[5] || manager[6]);
  int consumed = ((int (*)(struct stock_event*))AX_STOCK(UI_PREPROCESS))(event);
  if (!consumed && event && event->type == STOCK_KEY_EVENT)
    ax_catalog_refresh_view();
  if (!consumed && shortcut)
    event->key = ASPEX_ALPHA_APPS_KEY;
  return consumed;
}
int ax_platform_event(struct stock_event* event) {
  if (!event || event->type != STOCK_KEY_EVENT || event->key != ASPEX_ALPHA_APPS_KEY)
    return ((int (*)(struct stock_event*))AX_STOCK(UI_EVENT))(event);
  ax_boot_open_shell();
  /* At this final-handler boundary zero consumes the event; nonzero asks
   * the original queue to redispatch it. Reusing the preprocessor's opposite
   * convention would reopen the environment indefinitely. */
  return 0;
}
