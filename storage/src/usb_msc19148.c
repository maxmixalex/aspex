#include "ax_usb_msc.h"
#include "stock_memory.h"
#include "stock_profile.h"
#include "msc_stack.h"
#if defined(ASPEX_MAINTENANCE_MODULE)
#include "maintenance_imports.h"
#endif

#define USB_PLATFORM 0x0001abccu
#define USB_INITIALIZED 0x0001abd0u
#define USB_DISCONNECT 0x0001abc0u
#define USB_STOP_PENDING 0x0001abc1u
#define SCSI_TABLE 0x00005cf8u
#define MSC_STATE 0x00034250u
#define DEFAULT_PLATFORM 0x000044acu
#define MSC_INTERFACE 0x000044f0u
#define DEFAULT_CONFIG 0x0000438cu
#define USB_ENDPTSTAT 0x800801b8u
#define USB_VBUS_STATUS 0x800440b0u
#define USB_CONNECTION_MODE 0x00011488u
#define USB_MONITOR 0x0001150cu
#define TIMER_WHEEL_BEGIN 0x0001bd4cu
#define TIMER_WHEEL_END 0x0001bdccu
#define USB_COMPLETION_TABLE 0x0001fcd4u
#define USB_DMA_DESCRIPTORS 0x00030280u
#define USB_DMA_QUEUE_HEADS 0x000346a4u
#define USB_REQUEST_POOL 0x000346ccu
#define STACK_GUARD 0x41585553u

struct usb_session {
  struct ax_exchange* volume;
  ax_u32 platform[10];
  ax_u32 device[5];
  ax_u32 config[3];
  ax_u32 configs[2];
  ax_u32 config_set[2];
  ax_u32 interfaces[2];
  ax_u32 interface[5];
  ax_u32 luns[2];
  ax_u32 lun[4];
  ax_u32 sectors;
  ax_u32 initial_dirty;
  volatile ax_u32 active;
  volatile ax_u32 busy;
  volatile ax_u32 commands;
  volatile ax_u32 reads;
  volatile ax_u32 writes;
  volatile ax_u32 error;
  volatile ax_u32 ejected;
  ax_u8 prevent_removal;
  ax_u8 sense_key;
  ax_u8 sense_asc;
  ax_u8 sense_qualifier;
  void* dma_owner;
  ax_u8* dma_buffer;
  ax_u32 dma_physical;
  ax_u32 dma_bytes;
  volatile ax_u32 stopping;
  ax_u32 monitor_was_active;
  ax_u32 monitor_paused;
  ax_u32 worker_action;
  volatile ax_u32 worker_done;
  volatile ax_status worker_result;
  ax_u32 restart;
  void* scsi_stack_owner;
  ax_u32 dma_completion[4];
  ax_u32 dma_endpoint, dma_direction, dma_expected, dma_generation;
  ax_u32 dma_original_callback;
  volatile ax_u32 dma_done, dma_depth, dma_seen, dma_actual, dma_token, dma_request;
  volatile ax_u32 dma_armed, dma_hooked, dma_poisoned;
};
static struct usb_session usb;
/* Separate from usb: each MSC start resets its session while this lease must
 * survive capture -> host transfer -> receipt verification -> final release. */
static struct {
  ax_u32 owned, ready, monitor_was_active, monitor_paused;
  ax_u32 restore_hid, restore_started;
} quiet;
/* Extra source bytes are required by the stock LUN initializer's inquiry and
 * mode-data copy; the wire inquiry itself is the standard 28-byte text. */
static const char inquiry[48] = "Aspex   Exchange volume 2.2 ";
/* Assembly borrows this pointer only while the original SCSI callbacks are
 * installed. The foreground owns its allocation for one complete session. */
ax_u32* ax_usb_scsi_stack;
extern int ax_usb_scsi_entry(ax_u32, const ax_u8*);
extern void ax_usb_completion_entry(ax_u32, ax_u32, ax_u32, ax_u32, const ax_u32*);

static const ax_u32 expected_table[38] = AX_STOCK(USB_SCSI_BINDINGS);
static const ax_u8 handled_commands[] = {0x00, 0x03, 0x12, 0x1a, 0x1b, 0x1e, 0x23, 0x25, 0x28,
                                         0x2a, 0x2f, 0x35, 0x5a, 0xa8, 0xaa, 0xc0, 0xc1};
_Static_assert(sizeof handled_commands < 19, "original SCSI dispatch table capacity");

/* Exact firmware/MMIO bindings deliberately use fixed physical/virtual
 * addresses after the platform and complete callback-table identity gate. */
static ax_u32 read_word(ax_u32 address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile ax_u32*)address;
}
static void write_word(ax_u32 address, ax_u32 value) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  *(volatile ax_u32*)address = value;
}
static ax_u8 read_byte(ax_u32 address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile ax_u8*)address;
}
static void write_byte(ax_u32 address, ax_u8 value) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  *(volatile ax_u8*)address = value;
}
static int vbus_present(void) {
  /* The original OTG_DET and 0x270C4 use POWER_STS.VBUSVALID. PORTSC1.CCS
   * describes successful device attachment, not physical disconnection
   * (i.MX23 reference manual, table 8-64). */
  return (read_word(USB_VBUS_STATUS) & 2u) != 0;
}
static ax_u32 enter_critical(void) {
  ax_u32 saved = ((ax_u32 (*)(void))AX_STOCK(CRITICAL_ENTER))();
  __asm__ volatile("" ::: "memory");
  return saved;
}
static void leave_critical(ax_u32 saved) {
  __asm__ volatile("" ::: "memory");
  ((void (*)(ax_u32))AX_STOCK(CRITICAL_LEAVE))(saved);
}
static int monitor_valid(void) {
  return read_word(USB_MONITOR) == 0x4154494du && read_word(USB_MONITOR + 12) == 100 &&
         read_word(USB_MONITOR + 16) == AX_STOCK(USB_MONITOR_CALLBACK) &&
         read_word(USB_MONITOR + 8);
}
/* The original timer worker replaces +32 with a stack-list pointer before
 * calling OTG_DET with IRQs enabled. Only after the callback returns can it
 * put this periodic timer back in the wheel. Pausing an in-flight callback
 * merely clears its rearm marker; it does not wait for that callback. */
static ax_status monitor_head_status(ax_u32 head) {
  ax_u32 current = read_word(0x0001bd48u);
  /* The 32 four-byte wheel slots have offsets 0, 4, ... 124. This mask
   * checks their full unsigned range and alignment in one operation. */
  const ax_u32 slot_bits = 0x7cu;
  if (read_word(0x0001bd44u) != TIMER_WHEEL_BEGIN || read_word(0x0001bd20u) != TIMER_WHEEL_END ||
      ((current - TIMER_WHEEL_BEGIN) & ~slot_bits))
    return AX_E_FIRMWARE;
  return head && ((head - TIMER_WHEEL_BEGIN) & ~slot_bits) ? AX_EXCHANGE_E_BUSY : AX_OK;
}
/* The original timer APIs are nonblocking and nest their own IRQ guard.
 * Call with our short guard held; never mask IRQs across I/O or shutdown. */
static ax_status pause_monitor_lease(ax_u32* paused) {
  ax_u32 head = read_word(USB_MONITOR + 32);
  ax_status result = monitor_head_status(head);
  if (result != AX_OK)
    return result;
  if (!head && !*paused && !(paused == &usb.monitor_paused && quiet.owned && quiet.monitor_paused))
    return AX_EXCHANGE_E_BUSY; /* A foreign zero is not our pause receipt. */
  *paused = 1;
  if (head && ((int (*)(void*))AX_STOCK(TIMER_DEACTIVATE))((void*)USB_MONITOR) != 0)
    return AX_EXCHANGE_E_BUSY;
  return read_word(USB_MONITOR + 32) ? AX_EXCHANGE_E_BUSY : AX_OK;
}
static ax_status resume_monitor_lease(ax_u32* paused, ax_u32 was_active) {
  ax_status result = AX_OK;
  ax_u32 saved = enter_critical();
  if (*paused) {
    if (was_active) {
      result = monitor_valid() ? monitor_head_status(read_word(USB_MONITOR + 32)) : AX_E_FIRMWARE;
      if (result == AX_OK && !read_word(USB_MONITOR + 32)) {
        if (((int (*)(void*))AX_STOCK(TIMER_ACTIVATE))((void*)USB_MONITOR) != 0 ||
            !read_word(USB_MONITOR + 32))
          result = AX_E_FIRMWARE;
        else
          result = monitor_head_status(read_word(USB_MONITOR + 32));
      }
    }
    if (result == AX_OK)
      *paused = 0;
  }
  leave_critical(saved);
  return result;
}
static ax_status pause_monitor(void) {
  return pause_monitor_lease(&usb.monitor_paused);
}
static ax_status resume_monitor(void) {
  return resume_monitor_lease(&usb.monitor_paused, usb.monitor_was_active);
}
static ax_status stock_binding_status(void) {
  if (read_byte(USB_STOP_PENDING))
    return AX_EXCHANGE_E_BUSY;
  if (read_word(USB_PLATFORM) != DEFAULT_PLATFORM || !monitor_valid())
    return AX_E_FIRMWARE;
  for (ax_u32 i = 0; i < 38; ++i)
    if (read_word(SCSI_TABLE + i * 4) != expected_table[i])
      return AX_E_FIRMWARE;
  return AX_OK;
}
static ax_status quiet_binding_status(void) {
  ax_status result = stock_binding_status();
  ax_u32 workers = read_word(0x0001c3acu);
  ax_u32 mode = read_word(USB_CONNECTION_MODE);
  if (result == AX_OK &&
      (!workers || workers > 3 || !read_word(0x0001c3b0u) || (mode != 0 && mode != 2)))
    result = AX_E_FIRMWARE;
  return result;
}
static void* state(void) {
  return (void*)MSC_STATE;
}
static void* current_lun(void) {
  /* Only LUN 0 is declared. The original CBW validator rejects others. */
  return (ax_u8*)state() + 80;
}
static ax_u32 state_word(ax_u32 index) {
  return read_word(MSC_STATE + index * 4);
}
static void lun_word(ax_u32 index, ax_u32 value) {
  write_word(MSC_STATE + 80 + index * 4, value);
}
static void zero_transfer(ax_u32 bytes) {
  for (ax_u32 i = 0; i < bytes && i < usb.dma_bytes; ++i)
    usb.dma_buffer[i] = 0;
}
static ax_status acquire_dma(void** owner, ax_u8** buffer, ax_u32* physical) {
  /* The stock DMA pool uses this same allocator and validates alignment and
   * contiguity, but its flags-0 failure path invokes the UI error unwinder.
   * Keep the audited status-returning ownership/accounting wrapper instead.
   * Retain the whole allocation and select one aligned 4-KiB interior page. */
  *owner = ax_stock_allocate(8192);
  if (!*owner)
    return AX_E_RESOURCE;
  ax_u32 alignment_offset = (0u - (ax_u32)*owner) & 4095u;
  *buffer = (ax_u8*)*owner + alignment_offset;
  int (*translate)(const void*, ax_u32*) =
      (int (*)(const void*, ax_u32*))AX_STOCK(VIRTUAL_TO_PHYSICAL);
  int valid = !translate(*buffer, physical) && !(*physical & 4095u);
  /* ARM926 also supports 1-KiB tiny pages. Check each possible mapping
   * boundary, not merely the first and final bytes of the 4-KiB window. */
  for (ax_u32 offset = 1024; valid && offset <= 4096; offset += 1024) {
    ax_u32 actual = 0;
    ax_u32 position = offset == 4096 ? 4095 : offset;
    valid = !translate(*buffer + position, &actual) && actual == *physical + position;
  }
  if (!valid) {
    ax_stock_release(*owner);
    *owner = 0;
    *buffer = 0;
    return AX_E_FIRMWARE;
  }
  return AX_OK;
}
static ax_u32* acquire_scsi_stack(void** owner) {
  *owner = ax_stock_allocate(AX_USB_SCSI_STACK_WORDS * sizeof(ax_u32) +
                             AX_USB_SCSI_STACK_ALIGNMENT - 1u);
  if (!*owner)
    return 0;
  ax_u32 offset = (0u - (ax_u32)*owner) & (AX_USB_SCSI_STACK_ALIGNMENT - 1u);
  ax_u32* stack = (ax_u32*)((ax_u8*)*owner + offset);
  for (ax_u32 i = 0; i < AX_USB_SCSI_STACK_WORDS; ++i)
    stack[i] = STACK_GUARD;
  return stack;
}
static void release_scsi_stack(void) {
  /* Only foreground rollback before publication, or a completed worker
   * detach, reaches this point. No original callback can still use this SP. */
  void* owner = usb.scsi_stack_owner;
  ax_usb_scsi_stack = 0;
  usb.scsi_stack_owner = 0;
  ax_stock_release(owner);
}
static void dma_clean(ax_u32 bytes) {
  __asm__ volatile("" ::: "memory");
  ((void (*)(void*, ax_u32))AX_STOCK(DCACHE_CLEAN_DRAIN))(usb.dma_buffer, bytes);
  __asm__ volatile("" ::: "memory");
}
static void dma_clean_invalidate(ax_u32 bytes) {
  __asm__ volatile("" ::: "memory");
  ((void (*)(void*, ax_u32))AX_STOCK(DCACHE_CLEAN_INVALIDATE))(usb.dma_buffer, bytes);
  __asm__ volatile("" ::: "memory");
}
static ax_u32 big32(const ax_u8* bytes) {
  return ((ax_u32)bytes[0] << 24) | ((ax_u32)bytes[1] << 16) | ((ax_u32)bytes[2] << 8) | bytes[3];
}
static ax_u32 big16(const ax_u8* bytes) {
  return ((ax_u32)bytes[0] << 8) | bytes[1];
}
static void put_big32(ax_u8* bytes, ax_u32 value) {
  for (ax_u32 i = 0; i < 4; ++i)
    bytes[i] = (ax_u8)(value >> (24 - 8 * i));
}
static int failure(ax_u8 key, ax_u8 asc, ax_u8 qualifier) {
  usb.sense_key = key;
  usb.sense_asc = asc;
  usb.sense_qualifier = qualifier;
  lun_word(2, 1); /* Original CSW status. */
  return 0;
}
static ax_u32 dma_queue_address(void) {
  return USB_DMA_QUEUE_HEADS + (usb.dma_endpoint * 2u + usb.dma_direction) * 4u;
}
static ax_u32 dma_callback_address(void) {
  return USB_COMPLETION_TABLE + usb.dma_endpoint * 4u;
}
static void poison_dma(void) {
  usb.dma_poisoned = 1;
  usb.error = (ax_u32)AX_E_IO;
}
static int dma_request_pointer(ax_u32 request) {
  if (request < USB_REQUEST_POOL || request >= USB_REQUEST_POOL + 48u * 20u)
    return 0;
  /* These original request records are 20 bytes apart. The bounded search
   * avoids adding a compiler division helper to the resident callback. */
  for (ax_u32 slot = USB_REQUEST_POOL; slot < USB_REQUEST_POOL + 48u * 20u; slot += 20u)
    if (request == slot)
      return 1;
  return 0;
}
/* The original async callback sets its flag even for a short or failed DMA.
 * Capture the descriptor before that callback clears the error bits and
 * retires the request. This resident path performs no I/O or allocation. */
void ax_usb_dma_complete(ax_u32 event, ax_u32 direction, ax_u32 physical, ax_u32 actual,
                         const ax_u32* completion) {
  ax_u32 saved = enter_critical();
  ++usb.dma_depth;
  ax_u32 original = usb.dma_original_callback;
  leave_critical(saved);
  ax_u32 request = read_word(dma_queue_address());
  ax_u32 dtd = USB_DMA_DESCRIPTORS + (usb.dma_endpoint * 2u + usb.dma_direction) * 32u;
  ax_u32 token = read_word(dtd + 4u);
  ax_u32 residual = (token >> 16) & 0x3fffu;
  int owned =
      completion == usb.dma_completion && completion[0] == (1u << 23) &&
      completion[1] == MSC_STATE && completion[2] == usb.dma_generation &&
      completion[3] == (ax_u32)&usb.dma_done &&
      (original == AX_STOCK(USB_MSC_COMPLETE_IN) || original == AX_STOCK(USB_MSC_COMPLETE_OUT));
  int valid = usb.dma_hooked && usb.dma_armed && !usb.dma_seen && !usb.dma_done && !event &&
              direction == usb.dma_direction && physical == usb.dma_physical && owned &&
              residual <= usb.dma_expected && actual == usb.dma_expected - residual &&
              dma_request_pointer(request) && read_word(request + 4u) == usb.dma_expected &&
              read_word(request + 8u) == (ax_u32)completion &&
              read_word(request + 12u) == physical && !read_word(request + 16u) &&
              read_byte(request + 1u) == ((token & 0x68u) ? 4u : 1u);
  usb.dma_actual = actual;
  usb.dma_token = token;
  usb.dma_request = request;
  ++usb.dma_seen;
  if (!valid || actual != usb.dma_expected || (token & 0xe8u))
    poison_dma();
  /* The entry shim preserves the fifth argument and aligns SP before C.
   * Forward only our validated record: a foreign completion must not make
   * the original callback dereference an unrelated flag or semaphore. */
  if (owned)
    // NOLINTNEXTLINE(performance-no-int-to-ptr) -- exact original callback identity checked above.
    ((void (*)(ax_u32, ax_u32, ax_u32, ax_u32, const ax_u32*))original)(event, direction, physical,
                                                                        actual, completion);
  else
    usb.dma_done = 1;
  saved = enter_critical();
  --usb.dma_depth;
  leave_critical(saved);
}
static int prepare_dma(ax_u32 bytes, ax_u32 direction) {
  ax_u32 endpoint = direction ? 3u : 4u;
  ax_u32 original = direction ? AX_STOCK(USB_MSC_COMPLETE_IN) : AX_STOCK(USB_MSC_COMPLETE_OUT);
  ax_u32 slot = USB_COMPLETION_TABLE + endpoint * 4u;
  ax_u32 head = USB_DMA_QUEUE_HEADS + (endpoint * 2u + direction) * 4u;
  ax_u32 saved = enter_critical();
  int valid = bytes && bytes <= usb.dma_bytes && !usb.dma_poisoned && !usb.dma_hooked &&
              !usb.dma_armed && !usb.dma_depth && usb.dma_generation != 0xffffffffu &&
              state_word(2) == 3u && state_word(3) == 4u && !read_word(head) &&
              read_word(slot) == original;
  if (valid) {
    usb.dma_endpoint = endpoint;
    usb.dma_direction = direction;
    usb.dma_expected = bytes;
    ++usb.dma_generation;
    usb.dma_original_callback = original;
    usb.dma_done = usb.dma_seen = usb.dma_actual = usb.dma_token = usb.dma_request = 0;
    usb.dma_completion[0] = 1u << 23;
    usb.dma_completion[1] = MSC_STATE;
    usb.dma_completion[2] = usb.dma_generation;
    usb.dma_completion[3] = (ax_u32)&usb.dma_done;
    usb.dma_armed = usb.dma_hooked = 1;
    write_word(slot, (ax_u32)ax_usb_completion_entry);
  } else {
    poison_dma();
  }
  leave_critical(saved);
  return valid ? 0 : -1;
}
/* Called only by worker 0 after the original shutdown has flushed endpoints
 * and deleted the MSC task. A foreign slot is never overwritten. */
static ax_status detach_dma_callback(void) {
  if (usb.dma_depth)
    return AX_EXCHANGE_E_BUSY;
  if (usb.dma_hooked) {
    ax_u32 active_bit = 1u << (usb.dma_endpoint + (usb.dma_direction ? 16u : 0u));
    if (read_word(dma_queue_address()) || (read_word(USB_ENDPTSTAT) & active_bit))
      return AX_EXCHANGE_E_BUSY;
    ax_u32 slot = dma_callback_address();
    ax_u32 current = read_word(slot);
    if (current == (ax_u32)ax_usb_completion_entry)
      write_word(slot, usb.dma_original_callback);
    else if (current && current != usb.dma_original_callback)
      return AX_E_FIRMWARE;
    usb.dma_hooked = usb.dma_armed = 0;
  }
  return AX_OK;
}
static int wait_dma(void) {
  /* The stock returning cancellation check avoids its synchronous sender's
   * thread-termination path. Sleep one original tick while DMA is pending:
   * mere relinquish at MSC priority 11 would starve foreground priority 20,
   * preventing the user from requesting cancellation of a stalled host. */
  for (;;) {
    if (usb.dma_poisoned)
      return -1;
    if (usb.dma_done) {
      if (usb.dma_poisoned || usb.dma_seen != 1u) {
        poison_dma();
        return -1;
      }
      /* A callback can wake this task before the original completion tail
       * removes its request. Sleeping below lets that owner finish. */
      if (!usb.dma_depth && !read_word(dma_queue_address()))
        break;
      if (!usb.dma_depth && read_word(dma_queue_address()) != usb.dma_request) {
        poison_dma();
        return -1;
      }
    }
    int result = ((int (*)(void*))AX_STOCK(USB_MSC_CANCEL))(state());
    if (result) {
      poison_dma();
      return result;
    }
    if (!vbus_present()) {
      poison_dma();
      return 11;
    }
    result = ((int (*)(ax_u32))AX_STOCK(SLEEP_TICKS))(1);
    if (result) {
      poison_dma();
      return result;
    }
  }
  ax_u32 saved = enter_critical();
  int valid = !usb.dma_depth && usb.dma_seen == 1u && !usb.dma_poisoned &&
              usb.dma_actual == usb.dma_expected && !(usb.dma_token & 0xe8u) &&
              !read_word(dma_queue_address()) && usb.dma_completion[2] == usb.dma_generation &&
              read_word(dma_callback_address()) == (ax_u32)ax_usb_completion_entry;
  if (valid) {
    write_word(dma_callback_address(), usb.dma_original_callback);
    usb.dma_armed = usb.dma_hooked = 0;
  } else {
    poison_dma();
  }
  leave_critical(saved);
  return valid ? 0 : -1;
}
static int send_bytes(ax_u32 available, ax_u32 allocation) {
  if (!(state_word(11) & 0x80u) && state_word(10)) {
    lun_word(2, 2);
    return 0;
  }
  if (available > allocation)
    available = allocation;
  if (available > usb.dma_bytes)
    return -1;
  if (available > state_word(10))
    available = state_word(10);
  if (available) {
    if (prepare_dma(available, 1))
      return -1;
    dma_clean(available);
    /* The original controller queue takes a physical bus address, not a
     * CPU pointer. The CPU-visible allocation remains usb.dma_buffer. */
    int result = ((int (*)(ax_u32, ax_u32, ax_u32, void*, ax_u32))AX_STOCK(USB_SEND_ASYNC))(
        state_word(2), usb.dma_physical, available, usb.dma_completion, 0);
    if (result) {
      poison_dma();
      return result;
    }
    /* Stock asynchronous READ uses this same direction-independent flag.
     * Keep cancellation returning through our filesystem callback. */
    result = wait_dma();
    if (result)
      return result;
  }
  ((void (*)(void*))AX_STOCK(USB_LUN_ACCOUNT))(current_lun());
  lun_word(0, available);
  lun_word(1, 0);
  return 0;
}
static int receive_bytes(ax_u32 length) {
  if (length > usb.dma_bytes)
    return -1;
  if (prepare_dma(length, 0))
    return -1;
  dma_clean_invalidate(length);
  int result = ((int (*)(ax_u32, ax_u32, ax_u32, void*, ax_u32))AX_STOCK(USB_RECEIVE_ASYNC))(
      state_word(3), usb.dma_physical, length, usb.dma_completion, 0);
  if (result) {
    poison_dma();
    return result;
  }
  result = wait_dma();
  /* No CPU access occurs while DMA is pending, so these cache lines cannot
   * become dirty. Invalidate again before FatFs reads the received bytes. */
  dma_clean_invalidate(length);
  return result;
}
static int test_ready(void) {
  return usb.ejected ? failure(2, 0x3a, 0) : 0;
}
static int inquiry_command(const ax_u8* cdb) {
  ax_u32 limit = big16(cdb + 3);
  zero_transfer(36);
  if (cdb[1] & 1u) {
    if (cdb[2] != 0)
      return failure(5, 0x24, 0);
    /* No optional identity pages are claimed. USB retains the stock serial. */
    return send_bytes(4, limit);
  }
  if (cdb[1] & 2u || cdb[2])
    return failure(5, 0x24, 0);
  usb.dma_buffer[1] = 0x80;
  usb.dma_buffer[2] = 4;
  usb.dma_buffer[3] = 2;
  usb.dma_buffer[4] = 31;
  for (ax_u32 i = 0; i < 28; ++i)
    usb.dma_buffer[8 + i] = (ax_u8)inquiry[i];
  return send_bytes(36, limit);
}
static int mode_sense(const ax_u8* cdb) {
  ax_u32 header = cdb[0] == 0x1a ? 4 : 8;
  ax_u32 limit = cdb[0] == 0x1a ? cdb[4] : big16(cdb + 7);
  ax_u32 page = cdb[2] & 0x3fu;
  if (page != 0 && page != 8 && page != 0x3f)
    return failure(5, 0x24, 0);
  zero_transfer(28);
  ax_u32 length = header;
  if (page) {
    usb.dma_buffer[header] = 8;
    usb.dma_buffer[header + 1] = 18;
    /* WCE=0: WRITE commands flush the original filesystem and mapper before
     * their successful CSW. This does not promise power-loss atomicity. */
    length += 20;
  }
  if (header == 4)
    usb.dma_buffer[0] = (ax_u8)(length - 1);
  else
    usb.dma_buffer[1] = (ax_u8)(length - 2);
  return send_bytes(length, limit);
}
static int transfer_command(const ax_u8* cdb) {
  if (usb.ejected)
    return failure(2, 0x3a, 0);
  int writing = cdb[0] == 0x2a || cdb[0] == 0xaa;
  ax_u32 lba = big32(cdb + 2);
  ax_u32 count = cdb[0] == 0xa8 || cdb[0] == 0xaa ? big32(cdb + 6) : big16(cdb + 7);
  if (lba > usb.sectors || count > usb.sectors - lba)
    return failure(5, 0x21, 0);
  if (state_word(10) != count * 512u || (!!(state_word(11) & 0x80u) == writing)) {
    lun_word(2, 2);
    return 0;
  }
  ax_u32 completed = 0;
  while (completed < count) {
    ax_u32 chunk = count - completed;
    if (chunk > usb.dma_bytes / 512)
      chunk = usb.dma_bytes / 512;
    ax_status result;
    if (writing) {
      if (receive_bytes(chunk * 512u))
        return failure(3, 0x0c, 0);
      result = ax_exchange_host_write(usb.volume, lba + completed, usb.dma_buffer, chunk);
      if (result == AX_OK)
        usb.writes += chunk;
    } else {
      result = ax_exchange_host_read(usb.volume, lba + completed, usb.dma_buffer, chunk);
      if (result == AX_OK && send_bytes(chunk * 512u, chunk * 512u))
        result = AX_E_IO;
      if (result == AX_OK)
        usb.reads += chunk;
    }
    if (result != AX_OK) {
      usb.error = (ax_u32)result;
      return failure(3, writing ? 0x0c : 0x11, 0);
    }
    completed += chunk;
  }
  lun_word(0, completed * 512u);
  lun_word(1, 0);
  if (writing) {
    ax_status result = ax_exchange_sync(usb.volume);
    if (result != AX_OK) {
      usb.error = (ax_u32)result;
      return failure(3, 0x0c, 0);
    }
  }
  return 0;
}
static int dispatch_command(const ax_u8* cdb) {
  /* A failed queue/cancellation can still own the physical DMA page. Do not
   * even fill a reply or issue a host-read into it before worker shutdown. */
  if (usb.dma_poisoned)
    return failure(4, 0x44, 0);
  switch (cdb[0]) {
  case 0:
    return test_ready();
  case 3:
    zero_transfer(18);
    usb.dma_buffer[0] = 0x70;
    usb.dma_buffer[2] = usb.sense_key;
    usb.dma_buffer[7] = 10;
    usb.dma_buffer[12] = usb.sense_asc;
    usb.dma_buffer[13] = usb.sense_qualifier;
    usb.sense_key = usb.sense_asc = usb.sense_qualifier = 0;
    return send_bytes(18, cdb[4]);
  case 0x12:
    return inquiry_command(cdb);
  case 0x1a:
  case 0x5a:
    return mode_sense(cdb);
  case 0x25:
    if (usb.ejected)
      return failure(2, 0x3a, 0);
    put_big32(usb.dma_buffer, usb.sectors - 1);
    put_big32(usb.dma_buffer + 4, 512);
    return send_bytes(8, 8);
  case 0x23:
    zero_transfer(12);
    usb.dma_buffer[3] = 8;
    put_big32(usb.dma_buffer + 4, usb.sectors);
    usb.dma_buffer[8] = 2;
    usb.dma_buffer[10] = 2;
    return send_bytes(12, big16(cdb + 7));
  case 0x28:
  case 0x2a:
  case 0xa8:
  case 0xaa:
    return transfer_command(cdb);
  case 0x1e:
    usb.prevent_removal = cdb[4] & 1u;
    return 0;
  case 0x1b:
    if ((cdb[4] & 3u) == 2) {
      if (usb.prevent_removal)
        return failure(5, 0x53, 2);
      ax_status result = ax_exchange_host_eject(usb.volume);
      if (result != AX_OK) {
        usb.error = (ax_u32)result;
        return failure(3, 0x0c, 0);
      }
      usb.ejected = 1;
    }
    return 0;
  case 0x35: {
    ax_status result = ax_exchange_sync(usb.volume);
    if (result != AX_OK) {
      usb.error = (ax_u32)result;
      return failure(3, 0x0c, 0);
    }
    return 0;
  }
  case 0x2f:
    return (cdb[1] & 2u) ? failure(5, 0x24, 0) : test_ready();
  default:
    /* C0/C1 are deliberately present in our table. Otherwise the original
     * fallback dispatches vendor NAND read/write/erase/updater commands. */
    return failure(5, 0x20, 0);
  }
}
int ax_usb_scsi_dispatch(ax_u32 interface_number, const ax_u8* cdb) {
  if (interface_number || !usb.active || usb.stopping || !ax_usb_scsi_stack || !cdb ||
      state_word(12) != 0)
    return -1;
  usb.busy = 1;
  usb.commands++;
  lun_word(0, 0);
  lun_word(1, 0);
  lun_word(2, 0);
  ax_u32 command_buffer = state_word(5);
  ax_u32 command_length = command_buffer ? read_byte(command_buffer + 14) & 31u : 0;
  ax_u32 required = (cdb[0] == 0xa8 || cdb[0] == 0xaa)   ? 12u
                    : (cdb[0] >= 0x20 && cdb[0] <= 0x5a) ? 10u
                                                         : 6u;
  int result = command_length >= required && command_length <= 16 ? dispatch_command(cdb)
                                                                  : failure(5, 0x24, 0);
  if (ax_usb_scsi_stack[0] != STACK_GUARD ||
      ax_usb_scsi_stack[AX_USB_SCSI_STACK_WORDS - 1] != STACK_GUARD) {
    usb.error = (ax_u32)AX_E_RESOURCE;
    result = failure(4, 0x44, 0);
  }
  usb.busy = 0;
  return result;
}
static int media_init(void) {
  return 0;
}
static int task_init(ax_u32 interface_number) {
  (void)interface_number;
  /* Cold initialization belongs to OTG_DET. Once the original MSC task is
   * configured, take its timer lease before the first BOT command. This
   * prevents physical unplug from terminating an in-flight filesystem call. */
  ax_u32 saved = enter_critical();
  if (!monitor_valid() || usb.stopping) {
    usb.stopping = 1;
    usb.error = (ax_u32)AX_E_FIRMWARE;
    leave_critical(saved);
    return -1;
  }
  ax_status paused = pause_monitor();
  if (paused != AX_OK) {
    usb.stopping = 1;
    usb.error = (ax_u32)paused;
    leave_critical(saved);
    return -1;
  }
  leave_critical(saved);
  lun_word(12, 2); /* Present/ready: bypass original raw-drive capacity probing. */
  lun_word(15, usb.sectors);
  lun_word(16, 0);
  lun_word(17, 512);
  return 0;
}
static int device_initialized(void) {
  /* Mode 2 alone precedes the original low-level reset. Once initialized
   * is published, a hot handoff must pair shutdown with initialization even
   * if the cable just fell: OTG_DET may still cache the previous high level.
   * Truly uninitialized controllers remain owned by its VBUS transition. */
  return read_byte(USB_INITIALIZED) && read_word(USB_CONNECTION_MODE) == 2;
}
static void clear_lifecycle_flags(void) {
  write_byte(USB_INITIALIZED, 0);
  write_byte(USB_DISCONNECT, 0);
  write_byte(USB_STOP_PENDING, 0);
}
static ax_status quiet_handoff(int taking) {
  ax_u32 saved = enter_critical();
  ax_status result = quiet_binding_status();
  if (result == AX_OK && (!quiet.owned || usb.active || read_word(USB_MONITOR + 32)))
    result = AX_EXCHANGE_E_BUSY;
  int initialized = read_byte(USB_INITIALIZED);
  int device_mode = read_word(USB_CONNECTION_MODE) == 2;
  int restart = !taking && quiet.restore_hid && device_mode && !initialized;
  if (result == AX_OK && restart && quiet.restore_started)
    result = AX_EXCHANGE_E_BUSY; /* Do not nest an uncertain partial initialization. */
  if (result == AX_OK && taking && initialized && device_mode)
    quiet.restore_hid = 1;
  if (result == AX_OK && restart)
    quiet.restore_started = 1;
  leave_critical(saved);
  if (result != AX_OK)
    return result;
  if (taking && initialized)
    ((int (*)(void))AX_STOCK(USB_SHUTDOWN))();
  else if (restart)
    ((void (*)(void))AX_STOCK(USB_INITIALIZE))();
  saved = enter_critical();
  if (taking && read_word(USB_PLATFORM) == DEFAULT_PLATFORM)
    write_byte(USB_INITIALIZED, 0);
  result = quiet_binding_status();
  if (result == AX_OK && read_word(USB_MONITOR + 32))
    result = AX_EXCHANGE_E_BUSY;
  if (result == AX_OK && !taking && quiet.restore_hid && device_mode && !read_byte(USB_INITIALIZED))
    result = AX_EXCHANGE_E_BUSY;
  if (result == AX_OK)
    quiet.ready = (ax_u32)taking;
  leave_critical(saved);
  return result;
}
/* The original queued shutdown runs on worker 0. Perform our shutdown and
 * pointer publication on that same worker while OTG_DET is leased, so neither
 * owner can nest a second task deletion inside this one. No filesystem or
 * allocation service is called here. Foreground retains all callback memory. */
static void worker_handoff(ax_u32 argument) {
  (void)argument;
  if (usb.worker_action == 3 || usb.worker_action == 4) {
    usb.worker_result = quiet_handoff(usb.worker_action == 3);
    usb.worker_done = 1;
    return;
  }
  int starting = usb.worker_action == 1;
  ax_u32 expected = starting ? DEFAULT_PLATFORM : (ax_u32)usb.platform;
  ax_u32 saved = enter_critical();
  ax_status result = starting                              ? stock_binding_status()
                     : read_byte(USB_STOP_PENDING)         ? AX_EXCHANGE_E_BUSY
                     : read_word(USB_PLATFORM) != expected ? AX_E_FIRMWARE
                                                           : AX_OK;
  if (result == AX_OK && (!monitor_valid() || read_word(USB_MONITOR + 32)))
    result = AX_EXCHANGE_E_BUSY;
  /* Preserve a completed controller initialization across either direction
   * of the handoff. A low physical VBUS is not proof that OTG_DET consumed
   * the falling edge, so waiting for another rise can strand the new binding.
   * The lease keeps original mode/cache untouched until the backend is ready. */
  /* A failed stop can already have shut down the controller. Retain its
   * restart obligation across retries until all callback leases retire. */
  usb.restart = (ax_u32)device_initialized() || (!starting && usb.restart);
  if (starting && quiet.owned && quiet.restore_hid && read_word(USB_CONNECTION_MODE) == 2)
    usb.restart = 1; /* Quiet already shut down a completely initialized HID. */
  int initialized = read_byte(USB_INITIALIZED);
  leave_critical(saved);
  if (result == AX_OK && initialized)
    ((int (*)(void))AX_STOCK(USB_SHUTDOWN))();
  if (result == AX_OK) {
    saved = enter_critical();
    if (read_word(USB_PLATFORM) == expected)
      write_byte(USB_INITIALIZED, 0);
    if (read_byte(USB_STOP_PENDING))
      result = AX_EXCHANGE_E_BUSY;
    else if (!monitor_valid() || read_word(USB_MONITOR + 32))
      result = AX_EXCHANGE_E_BUSY;
    else if (read_word(USB_PLATFORM) != expected)
      result = AX_E_FIRMWARE;
    else if (!starting && (result = detach_dma_callback()) != AX_OK) {
      /* Keep the published module until every borrowed callback is gone. */
    } else if (starting) {
      for (ax_u32 i = 0; i < sizeof handled_commands; ++i) {
        write_word(SCSI_TABLE + i * 8, handled_commands[i]);
        write_word(SCSI_TABLE + i * 8 + 4, (ax_u32)ax_usb_scsi_entry);
      }
      write_word(SCSI_TABLE + sizeof handled_commands * 8, 0xffffff);
      write_word(SCSI_TABLE + sizeof handled_commands * 8 + 4, 0);
      write_word(USB_PLATFORM, (ax_u32)usb.platform);
      clear_lifecycle_flags();
      usb.active = 1;
      if (quiet.owned)
        quiet.ready = 0;
    } else {
      /* Admission verified the complete original platform/table identity.
       * Restore that same immutable image; no per-session copy is needed. */
      write_word(USB_PLATFORM, DEFAULT_PLATFORM);
      for (ax_u32 i = 0; i < 38; ++i)
        write_word(SCSI_TABLE + i * 4, expected_table[i]);
      clear_lifecycle_flags();
      usb.active = 0;
      if (quiet.owned) {
        quiet.restore_hid |= usb.restart;
        quiet.monitor_paused = 1;
        quiet.ready = 1;
        usb.restart = 0; /* Receipt checking remains quiet until final release. */
      }
    }
    leave_critical(saved);
  }
  if (result == AX_OK && usb.restart)
    ((void (*)(void))AX_STOCK(USB_INITIALIZE))();
  if (result == AX_OK && starting && !usb.restart) {
    ax_status resumed = resume_monitor();
    if (resumed != AX_OK)
      usb.error = (ax_u32)resumed;
  }
  /* UI priority 20 cannot resume until this priority-15 callback returns. */
  usb.worker_result = result;
  usb.worker_done = 1;
}
static ax_status run_on_worker(ax_u32 action) {
  usb.worker_action = action;
  usb.worker_done = 0;
  /* Zero wait: a full original queue cannot block inside a critical section.
   * The call itself is outside our guard, and failure queued no callback. */
  if (((int (*)(ax_u32, void (*)(ax_u32), ax_u32, ax_u32))AX_STOCK(DPC_POST))(0, worker_handoff, 0,
                                                                              0) != 0)
    return AX_EXCHANGE_E_BUSY;
  while (!usb.worker_done)
    ((void (*)(void))AX_STOCK(TASK_RELINQUISH))();
  return usb.worker_result;
}
ax_status ax_usb_msc_quiet_begin(void) {
  ax_u32 saved = enter_critical();
  ax_status result = quiet_binding_status();
  if (usb.active)
    result = AX_EXCHANGE_E_BUSY;
  if (quiet.owned) {
    result = result == AX_OK && quiet.ready && !read_byte(USB_INITIALIZED) &&
                     !read_word(USB_MONITOR + 32)
                 ? AX_OK
                 : AX_EXCHANGE_E_BUSY;
    leave_critical(saved);
    return result;
  }
  /* Do not borrow a foreign inactive monitor or an unfinished device reset. */
  if (result == AX_OK && (!read_word(USB_MONITOR + 32) ||
                          (read_byte(USB_INITIALIZED) && read_word(USB_CONNECTION_MODE) != 2)))
    result = AX_EXCHANGE_E_BUSY;
  if (result != AX_OK) {
    leave_critical(saved);
    return result;
  }
  result = pause_monitor_lease(&quiet.monitor_paused);
  if (quiet.monitor_paused) {
    /* A pause call may have changed the timer even when it reports failure.
     * Keep the restore obligation until quiet_end completes it. */
    quiet.owned = 1;
    quiet.monitor_was_active = 1;
    quiet.restore_hid = (ax_u32)device_initialized();
  }
  leave_critical(saved);
  return result == AX_OK ? run_on_worker(3) : result;
}
ax_status ax_usb_msc_quiet_end(void) {
  ax_u32 saved = enter_critical();
  if (!quiet.owned) {
    leave_critical(saved);
    return AX_OK;
  }
  if (usb.active || quiet_binding_status() != AX_OK) {
    leave_critical(saved);
    return AX_EXCHANGE_E_BUSY;
  }
  ax_status paused = pause_monitor_lease(&quiet.monitor_paused);
  leave_critical(saved);
  if (paused != AX_OK || run_on_worker(4) != AX_OK ||
      resume_monitor_lease(&quiet.monitor_paused, quiet.monitor_was_active) != AX_OK)
    return AX_EXCHANGE_E_BUSY;
  if (!read_word(USB_MONITOR + 32))
    return AX_EXCHANGE_E_BUSY;
  /* The worker has restored the original binding, no MSC callback remains,
   * and the monitor is active again. Foreground may now release Runtime. */
  quiet.owned = quiet.ready = quiet.monitor_was_active = quiet.monitor_paused = 0;
  quiet.restore_hid = quiet.restore_started = 0;
  return AX_OK;
}
ax_status ax_usb_msc_start(struct ax_exchange* volume) {
  if (usb.active || usb.scsi_stack_owner || ax_usb_scsi_stack)
    return AX_EXCHANGE_E_BUSY;
  if (quiet.owned && (!quiet.ready || read_byte(USB_INITIALIZED) || read_word(USB_MONITOR + 32)))
    return AX_EXCHANGE_E_BUSY;
  ax_status result = stock_binding_status();
  if (result != AX_OK)
    return result;
  /* A previous failed start/stop can still owe the original timer a resume.
   * Discharge it before a fresh session can overwrite the owner. A valid
   * quiet lease already owns the paused timer across successive sessions. */
  if (usb.monitor_paused && !quiet.owned && resume_monitor() != AX_OK)
    return AX_EXCHANGE_E_BUSY;
  struct ax_exchange_status status;
  result = ax_exchange_get_status(volume, &status);
  if (result != AX_OK)
    return result;
  void* owner = 0;
  ax_u8* buffer = 0;
  ax_u32 physical = 0;
  result = acquire_dma(&owner, &buffer, &physical);
  if (result != AX_OK)
    return result;
  void* stack_owner = 0;
  ax_u32* stack = acquire_scsi_stack(&stack_owner);
  if (!stack) {
    ax_stock_release(owner);
    return AX_E_RESOURCE;
  }
  result = ax_exchange_host_begin(volume);
  if (result != AX_OK) {
    ax_stock_release(stack_owner);
    ax_stock_release(owner);
    return result;
  }
  usb = (struct usb_session){0};
  usb.scsi_stack_owner = stack_owner;
  ax_usb_scsi_stack = stack;
  usb.dma_owner = owner;
  usb.dma_buffer = buffer;
  usb.dma_physical = physical;
  usb.dma_bytes = 4096;
  usb.volume = volume;
  usb.sectors = status.sector_count;
  usb.initial_dirty = status.dirty;
  for (ax_u32 i = 0; i < 10; ++i)
    usb.platform[i] = read_word(DEFAULT_PLATFORM + i * 4);
  for (ax_u32 i = 0; i < 5; ++i)
    usb.device[i] = read_word(usb.platform[7] + i * 4);
  for (ax_u32 i = 0; i < 3; ++i)
    usb.config[i] = read_word(DEFAULT_CONFIG + i * 4);
  for (ax_u32 i = 0; i < 5; ++i)
    usb.interface[i] = read_word(MSC_INTERFACE + i * 4);
  usb.interface[0] &= 0xffff0000u; /* Single interface numbered zero. */
  usb.interface[4] = 0;
  usb.interfaces[0] = (ax_u32)usb.interface;
  usb.config[1] = (ax_u32)usb.interfaces;
  usb.configs[0] = (ax_u32)usb.config;
  /* The stock device does not point directly to a configuration list.
   * Each speed selects a two-word set whose second word points to that
   * NULL-terminated list (stock 0x4384 -> 0x437c -> 0x438c). */
  usb.config_set[1] = (ax_u32)usb.configs;
  usb.device[3] = usb.device[4] = (ax_u32)usb.config_set;
  usb.lun[3] = (ax_u32)inquiry;
  usb.luns[0] = 1;
  usb.luns[1] = (ax_u32)usb.lun;
  usb.platform[0] = (ax_u32)task_init;
  usb.platform[2] = (ax_u32)media_init;
  usb.platform[7] = (ax_u32)usb.device;
  usb.platform[9] = (ax_u32)usb.luns;
  /* Allocation and host-begin can yield. Recheck the complete original
   * binding at the publication boundary, then lease the independent OTG
   * monitor so it cannot reset/kill the controller during the handoff. */
  ax_u32 saved = enter_critical();
  result = stock_binding_status();
  if (result != AX_OK) {
    leave_critical(saved);
    goto failed;
  }
  usb.monitor_was_active =
      quiet.owned ? quiet.monitor_was_active : (ax_u32)(read_word(USB_MONITOR + 32) != 0);
  result = pause_monitor();
  if (result != AX_OK) {
    leave_critical(saved);
    goto failed;
  }
  leave_critical(saved);
  result = run_on_worker(1);
  if (result != AX_OK)
    goto failed;
  /* Once callbacks are published, success means the session is retained.
   * A timer failure is reported through status and must drain via stop. */
  return AX_OK;
failed:
  /* The custom backend was never published, so no host changed its FAT.
   * Undo a completed hot shutdown if no original transition took over. */
  if (!quiet.owned && usb.restart && read_word(USB_PLATFORM) == DEFAULT_PLATFORM &&
      !read_byte(USB_STOP_PENDING) && !read_byte(USB_INITIALIZED))
    ((void (*)(void))AX_STOCK(USB_INITIALIZE))();
  if (!quiet.owned)
    (void)resume_monitor();
  if (!usb.initial_dirty)
    (void)ax_exchange_host_eject(volume);
  (void)ax_exchange_host_end(volume);
  release_scsi_stack();
  ax_stock_release(owner);
  usb.dma_owner = 0;
  usb.dma_buffer = 0;
  usb.volume = 0;
  return result;
}
void ax_usb_msc_status(struct ax_usb_msc_status* output) {
  if (!output)
    return;
  output->active = usb.active;
  output->connected = usb.active && vbus_present();
  output->busy = usb.busy;
  output->ejected = usb.ejected;
  output->commands = usb.commands;
  output->read_sectors = usb.reads;
  output->written_sectors = usb.writes;
  output->last_error = usb.error;
}
ax_status ax_usb_msc_stop(ax_u32 force) {
  if (!usb.active)
    return AX_E_HANDLE;
  ax_u32 saved = enter_critical();
  /* The original BOT worker owns phase byte 30 through synchronous CSW.
   * Force uses its existing wait cancellation, but cannot kill our callback. */
  if (usb.busy || usb.dma_depth || (!force && read_byte(MSC_STATE + 30))) {
    if (force)
      write_byte(MSC_STATE + 28, 1);
    leave_critical(saved);
    return AX_EXCHANGE_E_BUSY;
  }
  if (read_byte(USB_STOP_PENDING)) {
    leave_critical(saved);
    return AX_EXCHANGE_E_BUSY;
  }
  int connected = vbus_present();
  if (!force && !usb.ejected && (connected || usb.commands)) {
    leave_critical(saved);
    return AX_EXCHANGE_E_BUSY;
  }
  if (!force && connected &&
      ((read_word(USB_ENDPTSTAT) & (1u << 19)) || !(read_word(USB_ENDPTSTAT) & (1u << 4)))) {
    leave_critical(saved);
    return AX_EXCHANGE_E_BUSY;
  }
  if (!monitor_valid() || read_word(USB_PLATFORM) != (ax_u32)usb.platform) {
    usb.error = (ax_u32)AX_E_FIRMWARE;
    leave_critical(saved);
    return AX_EXCHANGE_E_BUSY; /* Retain callbacks and ownership on an unknown binding. */
  }
  if (pause_monitor() != AX_OK) {
    leave_critical(saved);
    return AX_EXCHANGE_E_BUSY;
  }
  /* No new callback may begin I/O after the final busy check. The original
   * shutdown flushes endpoints and deletes its worker before DMA release. */
  usb.stopping = 1;
  write_byte(MSC_STATE + 28, 1);
  leave_critical(saved);
  ax_status handoff = run_on_worker(2);
  if (handoff != AX_OK) {
    usb.error = (ax_u32)handoff;
    return AX_EXCHANGE_E_BUSY; /* Keep module, volume, stack and DMA until detached. */
  }
  ax_status result = AX_OK;
  /* An unused cold session did not change FAT. Do this only after callbacks
   * are quiescent, because this filesystem operation can yield. */
  if (!force && !usb.ejected && !usb.initial_dirty)
    result = ax_exchange_host_eject(usb.volume);
  ax_status ended = ax_exchange_host_end(usb.volume);
  usb.volume = 0;
  release_scsi_stack();
  ax_stock_release(usb.dma_owner);
  usb.dma_owner = 0;
  usb.dma_buffer = 0;
  ax_status resumed = quiet.owned ? AX_OK : resume_monitor();
  return result != AX_OK ? result : ended != AX_OK ? ended : resumed;
}
#if defined(ASPEX_MAINTENANCE_MODULE)
int ax_usb_msc_unload_ready(void) {
  /* The caller is the foreground after a synchronous API return. Every
   * successfully queued worker handoff waits for its original worker to
   * finish; a failed enqueue published no callback. Never infer retirement
   * from a timeout or from the original not-locked physical-page count. */
  if (usb.active || usb.busy || usb.dma_depth || usb.dma_hooked || usb.dma_armed ||
      usb.scsi_stack_owner || ax_usb_scsi_stack || usb.dma_owner || quiet.owned)
    return 0;
  /* A failed start/stop may have detached callbacks but still own a paused
   * original monitor. Retry its existing idempotent restoration, retaining
   * this module and the caller's scope until it succeeds. Quiet end may have
   * restored the same timer already; resume_monitor then only clears our flag. */
  return !usb.monitor_paused || resume_monitor() == AX_OK;
}
#endif
