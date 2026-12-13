/* Public Shell paging only: synthetic entries, no firmware, storage or UI.
 * The same fixture can include a prior Shell source for instruction comparisons. */
#ifndef AX_SHELL_SOURCE
#define AX_SHELL_SOURCE "../src/shell.c"
#endif
#include AX_SHELL_SOURCE

struct paging_counts {
  ax_u32 opens, reads, closes, allocated, live, released;
  ax_u32 shell_bytes, entry_bytes, first, selected, rows, count, status;
};
struct paging_counts ax_paging_counts;
static struct shell view;
static ax_u32 arena[2048], cursor, entries, ordering, deny_allocation;
static const struct ax_text_service native_rows;

static void* paging_alloc(void* context, ax_u32 bytes) {
  (void)context;
  if (deny_allocation || bytes > sizeof(arena) || ax_paging_counts.live)
    return 0;
  ax_paging_counts.allocated += bytes;
  ax_paging_counts.live = bytes;
  return arena;
}
static ax_status paging_free(void* context, void* data) {
  (void)context;
  if (data != arena)
    return AX_E_ARGUMENT;
  ax_paging_counts.released += ax_paging_counts.live;
  ax_paging_counts.live = 0;
  return AX_OK;
}
static ax_i32 paging_open(void* context, const char* path) {
  (void)context;
  (void)path;
  ++ax_paging_counts.opens;
  cursor = 0;
  return 1;
}
static ax_i32 paging_read(void* context, ax_i32 fd, struct ax_directory_entry* out) {
  (void)context;
  (void)fd;
  ++ax_paging_counts.reads;
  if (cursor == entries)
    return 0;
  ax_u32 n = ordering == 2u ? entries - 1u - cursor : ordering ? cursor * 17u % entries : cursor;
  ++cursor;
  zero(out, sizeof(*out));
  out->name[0] = 'F';
  out->name[1] = (char)('0' + n / 10u);
  out->name[2] = (char)('0' + n % 10u);
  out->name[3] = '.';
  out->name[4] = 'T';
  out->name[5] = 'X';
  out->name[6] = 'T';
  out->info.bytes = n + 1u;
  return 1;
}
static ax_status paging_close(void* context, ax_i32 fd) {
  (void)context;
  (void)fd;
  ++ax_paging_counts.closes;
  return AX_OK;
}
static const struct ax_path_api paging_paths = {
    .dir_open = paging_open, .dir_read = paging_read, .dir_close = paging_close};
static const struct ax_api paging_api = {
    .mem_alloc = paging_alloc, .mem_free = paging_free, .paths = &paging_paths};

/* Flags: low two bits are enumeration order; bit 2 denies optional memory.
 * Exactly 44 entries and 41 Down presses match the observed navigation shape.
 * Rendering, preview I/O and backend allocation cost are deliberately excluded. */
ax_u32 ax_fixture_shell_paging(ax_u32 flags) {
  zero(&view, sizeof(view));
  zero(&ax_paging_counts, sizeof(ax_paging_counts));
  entries = 44;
  ordering = flags & 3u;
  deny_allocation = flags & 4u;
  view.api = &paging_api;
  view.path = "/synthetic";
  view.text_service = &native_rows;
  view.font_height = 12;
  view.directory_status = scan_page(&view, PAGE_FIRST, 0);
  for (ax_u32 i = 0; i < 41u; ++i)
    navigate(&view, AX_KEY_DOWN, 0);
  ax_paging_counts.shell_bytes = sizeof(view);
  ax_paging_counts.entry_bytes = sizeof(view.entries[0]);
  ax_paging_counts.first = view.first;
  ax_paging_counts.selected = view.selected;
  ax_paging_counts.rows = view.rows;
  ax_paging_counts.count = view.count;
  ax_paging_counts.status = (ax_u32)view.directory_status;
  ax_u32 selected = (ax_u32)(view.entries[view.selected].name[1] - '0') * 10u +
                    (ax_u32)(view.entries[view.selected].name[2] - '0');
  invalidate_capacity(&view);
  return selected;
}
