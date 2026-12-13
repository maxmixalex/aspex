#include "ax_finalizer_output.h"
#include "ax_stock_producer_fence.h"
#include "stock_boot_quiet_native.h"
#include <stddef.h>

/* A separate permanently retained allocation region, never a recycled FS
 * buffer. The original resident allocator guarantees only eight-byte virtual
 * alignment, so align the actual relocated address rather than its symbol. */
static uint8_t dma_storage[8191];
static struct ax_finalizer_output output;
static struct anr_io io;
static struct anr_usb* usb;
static uint32_t dma_virtual, dma_physical, io_failed, hardware_owned;
/* Passive diagnostic only; no host-provided value grants controller access. */
volatile uint32_t ax_finalizer_output_state;
volatile uint32_t ax_finalizer_output_admitted;

static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)(uintptr_t)address;
}
static void put(uint32_t address, uint32_t value) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  *(volatile uint32_t*)(uintptr_t)address = value;
}
void ax_finalizer_output_barrier(void) {
  uint32_t zero = 0;
  __asm__ volatile("mcr p15, 0, %0, c7, c10, 4" : : "r"(zero) : "memory");
}
static int usb_register(uint32_t address) {
  switch (address) {
  case 0x80080140u:
  case 0x80080144u:
  case 0x80080148u:
  case 0x80080154u:
  case 0x80080158u:
  case 0x80080184u:
  case 0x800801a4u:
  case 0x800801a8u:
  case 0x800801acu:
  case 0x800801b0u:
  case 0x800801b4u:
  case 0x800801b8u:
  case 0x800801bcu:
  case 0x800801c0u:
  case 0x800801c4u:
  case 0x800801c8u:
  case 0x800801ccu:
  case 0x800801d0u:
    return 1;
  default:
    return 0;
  }
}
static uint32_t read_register(void* context, uint32_t address) {
  (void)context;
  if (usb_register(address) || address == ANR_TIMER)
    return word(address);
  io_failed = 1;
  return UINT32_MAX;
}
static void write_register(void* context, uint32_t address, uint32_t value) {
  (void)context;
  uint32_t allowed = usb_register(address);
  if (address == 0x80040004u)
    allowed = value == (1u << 18);
  else if (address == 0x8001c008u)
    allowed = value == (1u << 2);
  else if (address == 0x8007c038u)
    allowed = value == (3u << 30);
  else if (address == 0x8007c008u)
    allowed = value == UINT32_MAX;
  else if (address == 0x80080148u)
    allowed = value == 0; /* hardware USB IRQs remain disabled */
  else if (address == 0x80080158u)
    allowed = value == 0 || value == dma_physical;
  else if (address == 0x800801b0u || address == 0x800801b4u || address == 0x800801bcu)
    allowed = !(value & ~0x10001u);
  else if (address == 0x800801b8u)
    allowed = 0; /* endpoint ownership is observational */
  if (!allowed || !hardware_owned) {
    io_failed = 1;
    return;
  }
  put(address, value);
}
static int page_region(const void* memory, uint32_t bytes) {
  uintptr_t address = (uintptr_t)memory;
  return bytes && address >= dma_virtual && address - dma_virtual < 4096u &&
         bytes <= 4096u - (address - dma_virtual);
}
static uint32_t physical(void* context, const void* memory, uint32_t bytes) {
  (void)context;
  if (!page_region(memory, bytes)) {
    io_failed = 1;
    return 0;
  }
  return dma_physical + (uint32_t)((uintptr_t)memory - dma_virtual);
}
static int cache(void* context, void* memory, uint32_t bytes, uint32_t operation) {
  (void)context;
  uintptr_t address = (uintptr_t)memory;
  if (!page_region(memory, bytes) || (address & 31u) || (bytes & 31u) ||
      (operation != ANR_CACHE_CLEAN && operation != ANR_CACHE_INVALIDATE)) {
    io_failed = 1;
    return -1;
  }
  /* Once LIST is installed, QH0's second line is exclusively DMA-owned.
   * Even a USB reset cannot authorize a CPU clean of its SETUP bytes. */
  if (hardware_owned && operation == ANR_CACHE_CLEAN && address < dma_virtual + 64u &&
      address + bytes > dma_virtual + 32u) {
    io_failed = 1;
    return -1;
  }
  for (uint32_t offset = 0; offset < bytes; offset += 32u) {
    uint32_t line = (uint32_t)address + offset;
    if (operation == ANR_CACHE_CLEAN)
      __asm__ volatile("mcr p15, 0, %0, c7, c10, 1" : : "r"(line) : "memory");
    else
      __asm__ volatile("mcr p15, 0, %0, c7, c6, 1" : : "r"(line) : "memory");
  }
  ax_finalizer_output_barrier();
  return 0;
}
static int overlaps(const void* a, uint32_t bytes) {
  uintptr_t address = (uintptr_t)a;
  return address > UINT32_MAX - bytes ||
         (address < dma_virtual + 4096u && dma_virtual < address + bytes);
}
static int prepare_page(const struct ax_finalizer_admission* admission,
                        const struct ax_stock_producer_fence* producer) {
  uintptr_t start = (uintptr_t)dma_storage;
  dma_virtual = (uint32_t)((start + 4095u) & ~(uintptr_t)4095u);
  uintptr_t live = (uintptr_t)admission->live_image;
  if (dma_virtual < live + admission->image_bytes || dma_virtual < start ||
      dma_virtual + 4096u > start + sizeof dma_storage ||
      dma_virtual + 4096u > live + admission->live_bytes)
    return -1;
  /* The bounds above prove this complete page belongs to dma_storage. */
  uint8_t* page = dma_storage + (dma_virtual - start);
  if (ax_finalizer_admission_overlap(admission, page, 4096) ||
      overlaps(producer, sizeof *producer) ||
      overlaps(producer->worker, sizeof *producer->worker) || overlaps(&output, sizeof output) ||
      overlaps(&io, sizeof io) || overlaps(output.report, 1024) || overlaps(output.proof, 1024))
    return -1;
  int (*translate)(const void*, uint32_t*) = (int (*)(const void*, uint32_t*))0x29f9bu;
  if (translate(page, &dma_physical) || (dma_physical & 4095u) || dma_physical < 0x35000u ||
      dma_physical > 0x7f000u)
    return -1;
  /* No assumption that a 4-KiB virtual window uses one coarse/small PTE. */
  for (uint32_t offset = 1024; offset <= 4096; offset += 1024) {
    uint32_t actual = 0, position = offset == 4096 ? 4095 : offset;
    if (translate(page + position, &actual) || actual != dma_physical + position)
      return -1;
  }
  usb = (struct anr_usb*)page;
  for (uint32_t i = 0; i < 4096; ++i)
    ((uint8_t*)usb)[i] = 0;
  return cache(0, usb, 4096, ANR_CACHE_CLEAN);
}
static int controller(void) {
  if (io_failed || word(0x80080148u) || word(0x80080158u) != dma_physical ||
      word(0x800801a8u) != 2 || (word(0x800801b0u) & ~0x10001u) || (word(0x800801b8u) & ~0x10001u))
    return -1;
  return 0;
}
void ax_finalizer_output_native(const struct ax_finalizer_admission* admission,
                                struct ax_stock_producer_fence* producer,
                                const struct ax_finalizer_terminal_report* report,
                                const uint8_t* proof) {
  if (ax_finalizer_output_state || hardware_owned)
    return;
  ax_finalizer_output_state = 1;
  /* Last deletion-role check: stopped, unbound stock controller, no VBUS.
   * From this point no call can resume original FS work or release any owner. */
  if (ax_stock_producer_check(producer) ||
      ax_finalizer_output_init(&output, admission, report, proof)) {
    ax_finalizer_output_state = 0x80000001u;
    return;
  }
  /* Only a healthy, fully admitted terminal can subsequently yield in its
   * permanent park. Earlier purge/unknown-FS failures never receive this. */
  ax_finalizer_output_admitted = 1;
  if (prepare_page(admission, producer)) {
    ax_finalizer_output_state = 0x80000001u;
    return;
  }
  io = (struct anr_io){0, read_register, write_register, physical, cache};
  hardware_owned = 1;
  ax_finalizer_output_state = 2;
  int status = anr_usb_init(usb, &io, &output.reader);
  uint32_t start = word(ANR_TIMER), yielded = start;
  if (!status) {
    ax_finalizer_output_state = 3;
    for (uint32_t count = 0; count < 20000000u; ++count) {
      if (controller() || ax_stock_producer_output_check(producer) || anr_usb_poll(usb))
        break;
      if (output.reader.stopped && usb->response_delivered) {
        if (ax_finalizer_output_stop_complete(&output, usb))
          ax_finalizer_output_state = 4;
        break;
      }
      uint32_t now = word(ANR_TIMER);
      if (now - start >= 120000000u)
        break;
      if (now - yielded >= 1000u) {
        /* Ordinary service outside every IRQ critical scope. PMI and the
         * essential tick/FIQ retain their original execution opportunity. */
        if (ax_sbq_wait_one_tick())
          break;
        yielded = word(ANR_TIMER);
      }
    }
  }
  uint32_t completed = ax_finalizer_output_state == 4 && !io_failed;
  status = anr_usb_stop(usb);
  if (!status)
    status = ax_stock_producer_output_check(producer);
  ax_finalizer_output_state = completed && !status && !io_failed ? 5 : 0x80000002u;
  /* Always retain the complete resident allocation, including unknown DMA.
   * There is no original manager return and no subsequent filesystem call. */
}
