/* Transaction contracts with the production AXF loader and bank manager.
 * Original Catalog persistence is separately exercised by the ARM adapter
 * regression; no fixture in this file executes an application or original OS. */
#include "ax_catalog_runtime.h"
#include "private.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct file {
  uint32_t id, bytes;
  uint8_t* data;
  int present;
};
struct descriptor {
  struct file* file;
  uint32_t at;
  int writable;
};
struct allocation {
  void* pointer;
  uint32_t bytes;
};
static struct fixture {
  struct file files[24];
  struct descriptor descriptors[8];
  struct ax_stock_app app;
  struct allocation allocations[64];
  uint8_t* persisted_body;
  uint32_t persisted_bytes, body_bytes, live_bytes, peak_bytes, allocation_budget;
  unsigned live, writes, syncs, resolved, projections, created, attachments;
  unsigned maximum_allocation;
  unsigned fail_sync_at;
  uint32_t fail_file, allocation_limit, fail_allocation_size, publishes;
  int fail_resolve, fail_projection;
} state;

static struct file* file_at(uint32_t id, int create) {
  struct file* empty = NULL;
  for (unsigned i = 0; i < 24; ++i) {
    if (state.files[i].present && state.files[i].id == id)
      return &state.files[i];
    if (!state.files[i].present && !empty)
      empty = &state.files[i];
  }
  if (!create)
    return NULL;
  assert(empty);
  *empty = (struct file){.id = id, .present = 1};
  return empty;
}
static int32_t opened(void* context, uint32_t id, int write) {
  assert(context == &state);
  struct file* file = file_at(id, write);
  if (!file)
    return AXL_E_NOFILE;
  for (unsigned index = 1; index < 8; ++index) {
    if (state.descriptors[index].file)
      continue;
    state.descriptors[index] = (struct descriptor){file, 0, write};
    if (write) {
      ++state.writes;
      free(file->data);
      file->data = NULL;
      file->bytes = 0;
    }
    return (int32_t)index;
  }
  abort();
}
static int32_t reading(void* context, int32_t fd, void* data, uint32_t bytes) {
  assert(context == &state && fd > 0 && fd < 8);
  struct descriptor* descriptor = &state.descriptors[fd];
  assert(descriptor->file && !descriptor->writable);
  if (bytes > descriptor->file->bytes - descriptor->at)
    bytes = descriptor->file->bytes - descriptor->at;
  if (bytes)
    axl_copy(data, descriptor->file->data + descriptor->at, bytes);
  descriptor->at += bytes;
  return (int32_t)bytes;
}
static int32_t writing(void* context, int32_t fd, const void* data, uint32_t bytes) {
  assert(context == &state && fd > 0 && fd < 8);
  struct descriptor* descriptor = &state.descriptors[fd];
  assert(descriptor->file && descriptor->writable);
  struct file* file = descriptor->file;
  if (state.fail_file == file->id)
    return AXL_E_IO;
  assert(bytes <= UINT32_MAX - descriptor->at);
  uint32_t total = descriptor->at + bytes;
  if (total) {
    uint8_t* grown = realloc(file->data, total);
    assert(grown);
    file->data = grown;
  }
  if (bytes)
    axl_copy(file->data + descriptor->at, data, bytes);
  descriptor->at = file->bytes = total;
  return (int32_t)bytes;
}
static int32_t closed(void* context, int32_t fd) {
  assert(context == &state && fd > 0 && fd < 8 && state.descriptors[fd].file);
  state.descriptors[fd] = (struct descriptor){0};
  return 0;
}
static void* allocated(void* context, uint32_t bytes) {
  assert(context == &state);
  if (bytes > state.maximum_allocation)
    state.maximum_allocation = bytes;
  if (state.fail_allocation_size == bytes) {
    state.fail_allocation_size = 0;
    return NULL;
  }
  if (state.allocation_limit && bytes > state.allocation_limit)
    return NULL;
  uint32_t used = state.live_bytes + state.body_bytes;
  if (state.allocation_budget &&
      (used > state.allocation_budget || bytes > state.allocation_budget - used))
    return NULL;
  void* allocation = malloc(bytes);
  assert(allocation);
  unsigned slot = 0;
  while (slot < 64 && state.allocations[slot].pointer)
    ++slot;
  assert(slot < 64);
  state.allocations[slot] = (struct allocation){allocation, bytes};
  state.live_bytes += bytes;
  if (state.live_bytes + state.body_bytes > state.peak_bytes)
    state.peak_bytes = state.live_bytes + state.body_bytes;
  ++state.live;
  return allocation;
}
static void released(void* context, void* allocation) {
  assert(context == &state && allocation && state.live);
  unsigned slot = 0;
  while (slot < 64 && state.allocations[slot].pointer != allocation)
    ++slot;
  assert(slot < 64 && state.live_bytes >= state.allocations[slot].bytes);
  state.live_bytes -= state.allocations[slot].bytes;
  state.allocations[slot] = (struct allocation){0};
  --state.live;
  free(allocation);
}
static int32_t published(void* context, void* data, uint32_t bytes) {
  assert(context == &state && data && bytes);
  ++state.publishes;
  return 0;
}
static int32_t synced(void* context) {
  assert(context == &state);
  for (unsigned i = 1; i < 8; ++i)
    assert(!state.descriptors[i].file);
  ++state.syncs;
  return state.syncs == state.fail_sync_at ? AXL_E_IO : 0;
}
static const struct axl_io io = {&state,    opened,   reading,   writing, closed,
                                 allocated, released, published, synced};
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .major = AX_ABI_MAJOR,
                                  .minor = AX_ABI_MINOR,
                                  .size = sizeof(struct ax_api),
                                  .firmware_revision = AX_REV19148,
                                  .capabilities = AXL_CAPS};

int32_t axl_native_call(uintptr_t entry, const struct ax_api* services, const struct ax_call* call,
                        struct ax_result* result, uintptr_t stack, struct axl_trace* trace) {
  (void)entry;
  (void)services;
  (void)call;
  (void)result;
  (void)stack;
  (void)trace;
  abort();
}
/* Envelope and original-object ownership are covered by the production ARM
 * adapter regression. Keep this boundary stub bounded for malformed-input
 * checks while exercising the real loader and journal below. */
int32_t ax_catalog_parse_distribution(const void* source, uint32_t body_bytes,
                                      struct ax_catalog_body* body, const uint8_t** data,
                                      uint32_t* bytes) {
  *data = NULL;
  *bytes = 0;
  if (!source || body_bytes < sizeof(*body))
    return AX_CATALOG_STATE;
  axl_copy(body, source, sizeof(*body));
  if (!ax_catalog_body_valid(body, body_bytes))
    return AX_CATALOG_STATE;
  const uint8_t* metadata = (const uint8_t*)source + sizeof(*body);
  uint32_t at = 0;
  while (at < body->metadata_bytes) {
    if (body->metadata_bytes - at < 8u)
      return AX_CATALOG_STATE;
    uint32_t count = axl_u32(metadata + at + 4);
    if (count > body->metadata_bytes - at - 8u || count > UINT32_MAX - 3u ||
        ((count + 3u) & ~3u) > body->metadata_bytes - at - 8u)
      return AX_CATALOG_STATE;
    if (axl_u16(metadata + at) == AX_CATALOG_DISTRIBUTION_TLV) {
      *data = metadata + at + 8;
      *bytes = count;
      return 1;
    }
    at += 8u + ((count + 3u) & ~3u);
  }
  return 0;
}
int32_t ax_catalog_body_distribution(const struct ax_catalog_body* body, uint32_t body_bytes,
                                     const uint8_t** data, uint32_t* bytes) {
  struct ax_catalog_body header;
  return ax_catalog_parse_distribution(body, body_bytes, &header, data, bytes);
}
static void persist_body(const void* body, uint32_t bytes) {
  free(state.persisted_body);
  state.persisted_body = malloc(bytes);
  assert(state.persisted_body);
  axl_copy(state.persisted_body, body, bytes);
  state.persisted_bytes = bytes;
}
static void load_body(void) {
  if (state.app.meta.body)
    return;
  assert(state.persisted_body);
  assert(!state.allocation_budget ||
         state.live_bytes + state.persisted_bytes <= state.allocation_budget);
  state.app.meta.body = malloc(state.persisted_bytes);
  assert(state.app.meta.body);
  axl_copy(state.app.meta.body, state.persisted_body, state.persisted_bytes);
  state.body_bytes = state.persisted_bytes;
  if (state.live_bytes + state.body_bytes > state.peak_bytes)
    state.peak_bytes = state.live_bytes + state.body_bytes;
}
int32_t ax_catalog_distribution(struct ax_stock_app* app, const uint8_t** data, uint32_t* bytes) {
  assert(app == &state.app);
  load_body();
  return ax_catalog_body_distribution(app->meta.body, app->meta.body->bytes, data, bytes);
}
uint32_t ax_catalog_workspace_id(struct ax_stock_app* app) {
  if (app != &state.app)
    return 0;
  load_body();
  return app->meta.body->app_id;
}
uint32_t ax_catalog_stock_id(struct ax_stock_app* app) {
  return app == &state.app ? axl_u32(state.persisted_body + 12u) : 0;
}
int ax_catalog_name_valid(const uint16_t* name) {
  return name && *name && *name != '&';
}
struct ax_stock_app* ax_catalog_find_name(const uint16_t* name) {
  return state.persisted_body && !memcmp(name, state.app.name, sizeof(state.app.name)) ? &state.app
                                                                                       : NULL;
}
int32_t ax_catalog_create_distribution_bytes(const uint16_t* name, const void* body, uint32_t bytes,
                                             const struct ax_stock_app_meta* settings,
                                             const struct ax_catalog_info* info,
                                             const struct ax_catalog_parts* parts) {
  assert(!state.persisted_body && axl_u32((const uint8_t*)body + 12u) == info->app_id);
  state.app.meta = *settings;
  state.app.meta.type = AX_CATALOG_TYPE;
  persist_body(body, bytes);
  axl_copy(state.app.name, name, sizeof(state.app.name));
  ++state.created;
  if (parts) {
    assert(parts->note_bytes == 8u && parts->program_bytes == 14u);
    ++state.attachments;
  }
  return 0;
}
int32_t ax_catalog_distribution_resolved(struct ax_stock_app* app,
                                         const struct ax_catalog_info* info) {
  assert(app == &state.app && state.syncs >= 3 && state.projections);
  const uint8_t* payload;
  uint32_t bytes;
  if (!ax_catalog_distribution(app, &payload, &bytes))
    return 0;
  ++state.resolved;
  struct axl_record record;
  uint32_t file;
  assert(axl_find(&io, app->meta.body->app_id, &record, &file) == 0);
  if (state.fail_resolve)
    return AX_CATALOG_IO;
  struct ax_catalog_body* old = app->meta.body;
  struct ax_catalog_body* body = malloc(sizeof(*body) + info->metadata_bytes);
  assert(body);
  *body = *old;
  body->bytes = sizeof(*body) + info->metadata_bytes;
  body->metadata_bytes = info->metadata_bytes;
  body->app_version = info->version;
  body->state = info->state;
  axl_copy(body + 1, info->metadata, info->metadata_bytes);
  app->meta.body = body;
  state.body_bytes = body->bytes;
  persist_body(body, body->bytes);
  free(old);
  return 0;
}
int32_t ax_catalog_sync_one(const struct axl_io* source, const struct ax_api* services,
                            uint32_t id) {
  assert(source == &io && services == &api && id == 9);
  struct axl_record record;
  uint32_t file;
  assert(axl_find(source, id, &record, &file) == 0);
  ++state.projections;
  if (state.fail_projection)
    return AXL_E_IO;
  const uint8_t* payload;
  uint32_t bytes;
  if (!ax_catalog_distribution(&state.app, &payload, &bytes)) {
    state.app.meta.body->app_version = record.version;
    state.app.meta.body->state = record.state == AXL_RECORD_ACTIVE;
    persist_body(state.app.meta.body, state.app.meta.body->bytes);
  }
  return 0;
}
int32_t ax_catalog_transfer_parts(struct ax_stock_app* app, const uint8_t** note,
                                  uint32_t* note_bytes, const uint8_t** program,
                                  uint32_t* program_bytes) {
  static const uint16_t notes[] = {'N', 'o', 't', 'e'};
  static const uint16_t source[] = {'P', 'R', 'O', 'G', 'R', 'A', 'M'};
  assert(app == &state.app);
  *note = (const uint8_t*)notes;
  *note_bytes = sizeof(notes);
  *program = (const uint8_t*)source;
  *program_bytes = sizeof(source);
  return 0;
}
static struct ax_catalog_body* package_body(const uint8_t* package, uint32_t bytes) {
  assert(bytes >= AXL_HEADER_BYTES && bytes <= 65536u);
  uint32_t metadata = axl_u32(package + 120);
  assert(metadata <= bytes - AXL_HEADER_BYTES);
  uint32_t total = sizeof(struct ax_catalog_body) + metadata + 8u + ((bytes + 3u) & ~3u);
  assert(total >= sizeof(struct ax_catalog_body) && total <= 131112u);
  struct ax_catalog_body* body = calloc(1, total);
  assert(body);
  *body = (struct ax_catalog_body){AX_CATALOG_MAGIC,      1, total, 9,
                                   axl_u32(package + 32), 1, 1,     total - sizeof(*body)};
  uint8_t* fields = (uint8_t*)(body + 1);
  axl_copy(fields, package + 128, metadata);
  axl_w32(fields + metadata, AX_CATALOG_DISTRIBUTION_TLV);
  axl_w32(fields + metadata + 4, bytes);
  axl_copy(fields + metadata + 8, package, bytes);
  return body;
}
static void incoming(const uint8_t* package, uint32_t bytes) {
  free(state.app.meta.body);
  struct ax_catalog_body* body = package_body(package, bytes);
  state.app.meta.body = body;
  state.body_bytes = body->bytes;
  persist_body(body, body->bytes);
  state.app.meta.type = AX_CATALOG_TYPE;
  const uint16_t name[] = {'E', 'x', 'a', 'm', 'p', 'l', 'e', 0};
  axl_copy(state.app.name, name, sizeof(name));
}
static uint8_t* typed_package(const uint8_t* package, uint32_t package_bytes, uint32_t* bytes) {
  struct ax_catalog_body* body = package_body(package, package_bytes);
  *bytes = 28u + body->bytes;
  /* Force a deliberately unaligned input, as F7 can on ARM926. */
  uint8_t* allocation = malloc(*bytes + 1u);
  assert(allocation);
  uint8_t* typed = allocation + 1u;
  const uint32_t header[] = {AX_CATALOG_TYPE, AX_CATALOG_SCHEMA, 0, 0, 4, 0, body->bytes};
  axl_copy(typed, header, sizeof(header));
  axl_copy(typed + 28u, body, body->bytes);
  free(body);
  return typed;
}
static void reset(void) {
  assert(!state.live);
  free(state.app.meta.body);
  free(state.persisted_body);
  for (unsigned i = 0; i < 24; ++i)
    free(state.files[i].data);
  for (unsigned i = 1; i < 8; ++i)
    assert(!state.descriptors[i].file);
  state = (struct fixture){.fail_file = UINT32_MAX};
}
static uint8_t* read_fixture(const char* path, uint32_t* bytes) {
  FILE* input = fopen(path, "rb");
  assert(input && fseek(input, 0, SEEK_END) == 0);
  long length = ftell(input);
  assert(length > 128 && length < 65536 && fseek(input, 0, SEEK_SET) == 0);
  *bytes = (uint32_t)length;
  uint8_t* data = malloc(*bytes);
  assert(data && fread(data, 1, *bytes, input) == *bytes && fclose(input) == 0);
  return data;
}
static void assert_pending(int wanted) {
  const uint8_t* payload;
  uint32_t bytes;
  assert(ax_catalog_distribution(&state.app, &payload, &bytes) == wanted);
  assert(!state.live);
}
static void checksum(uint8_t* package, uint32_t bytes) {
  axl_w32(package + 84, 0);
  axl_w32(package + 84, ~axl_crc(~0u, package, bytes));
}
static void receive_validation(const uint8_t* package, uint32_t bytes) {
  assert(package && bytes >= 132u && bytes < 65536u);
  /* A legal declared execution stack does not have to fit while its complete
   * transport is retained. Only actual SEAL/START needs the image allocation. */
  uint8_t* large = malloc(bytes);
  assert(large);
  axl_copy(large, package, bytes);
  axl_w32(large + 68, 0x80000u);
  uint32_t image_bss = axl_u32(large + 40) + axl_u32(large + 56);
  axl_w32(large + 76, ((image_bss + 7u) & ~7u) + 0x80000u);
  checksum(large, bytes);
  uint32_t typed_bytes;
  uint8_t* typed = typed_package(large, bytes, &typed_bytes);
  reset();
  state.allocation_limit = 4096;
  assert(ax_catalog_receive_distribution(&io, &api, NULL, typed, typed_bytes) == 0);
  assert(!state.writes && !state.syncs && !state.publishes && !state.live);
  incoming(large, bytes);
  uint32_t body_bytes = state.app.meta.body->bytes;
  uint8_t* retained = malloc(body_bytes);
  assert(retained);
  axl_copy(retained, state.app.meta.body, body_bytes);
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == AXL_E_RESOURCE);
  assert(!state.resolved && !state.projections && !state.publishes);
  assert(state.app.meta.body && !memcmp(retained, state.app.meta.body, body_bytes));
  assert(!memcmp(retained, state.persisted_body, body_bytes));
  assert_pending(1);
  assert(!memcmp(retained, state.app.meta.body, body_bytes));
  struct axl_record record;
  uint32_t file;
  assert(axl_find(&io, 9, &record, &file) == AXL_E_NOTFOUND);
  state.allocation_limit = 0;
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  assert_pending(0);
  assert(state.resolved == 1 && state.publishes > 0);
  free(retained);
  free(typed - 1u);
  free(large);

  /* Recompute the CRC so malformed relocation structure cannot hide behind a
   * checksum failure. Read-only validation uses the loader's exact rules. */
  assert(axl_u32(package + 64) == 0 && axl_u32(package + 40) == 4);
  /* bytes is bounded above; fixed fixture capacity makes every injected site
   * visibly stay inside this allocation, including the added relocation. */
  uint8_t* reloc = malloc(65540u);
  assert(reloc);
  axl_copy(reloc, package, bytes);
  axl_w32(reloc + 64, 1);
  axl_w32(reloc + bytes - 4u, 0);
  axl_w32(reloc + bytes, 0);
  for (unsigned scenario = 0; scenario < 4; ++scenario) {
    reset();
    axl_w32(reloc + bytes, scenario == 1 ? 1u : scenario == 2 ? 4u : 0u);
    axl_w32(reloc + bytes - 4u, scenario == 3 ? 4u : 0u);
    checksum(reloc, bytes + 4u);
    typed = typed_package(reloc, bytes + 4u, &typed_bytes);
    assert(ax_catalog_receive_distribution(&io, &api, NULL, typed, typed_bytes) ==
           (scenario ? AXL_E_RELOC : AXL_OK));
    assert(!state.writes && !state.publishes && !state.live);
    if (!scenario) {
      typed[typed_bytes - 1u] ^= 1u;
      assert(ax_catalog_receive_distribution(&io, &api, NULL, typed, typed_bytes) == AXL_E_CRC);
      assert(!state.writes && !state.live);
    }
    free(typed - 1u);
  }
  free(reloc);
  reset();
}
static void bounded_container(const uint8_t* original, uint32_t original_bytes) {
  /* Either the complete Files transport or the actual execution image fits
   * this budget, but never both. Original START/F7 ownership is unchanged. */
  const uint32_t image_bytes = 54u * 1024u, budget = 60000u;
  uint32_t metadata_bytes = axl_u32(original + 120u);
  uint32_t bytes = AXL_HEADER_BYTES + metadata_bytes + image_bytes;
  assert(original_bytes == AXL_HEADER_BYTES + metadata_bytes + 4u);
  uint8_t* package = calloc(1, bytes);
  assert(package);
  axl_copy(package, original, original_bytes);
  axl_w32(package + 40u, image_bytes);
  axl_w32(package + 48u, image_bytes - 4u);
  axl_w32(package + 76u, image_bytes + 128u);
  checksum(package, bytes);
  uint8_t* wires[2];
  uint32_t wire_bytes[2];
  for (unsigned version = 0; version < 2; ++version) {
    reset();
    axl_w32(package + 32u, 0x10000u + version);
    checksum(package, bytes);
    incoming(package, bytes);
    void* exported;
    assert(ax_catalog_export_message(&io, &api, &state.app, &exported, &wire_bytes[version]) == 0);
    wires[version] = malloc(wire_bytes[version]);
    assert(wires[version]);
    axl_copy(wires[version], exported, wire_bytes[version]);
    released(&state, exported);
  }
  reset();
  axl_w32(package + 32u, 0x10000u);
  checksum(package, bytes);

  for (uint32_t offset = 0; offset < 4u; ++offset) {
    uint8_t* allocation = malloc(wire_bytes[0] + 3u);
    assert(allocation);
    uint8_t* shifted = allocation + offset;
    axl_copy(shifted, wires[0], wire_bytes[0]);
    state.allocation_limit = state.allocation_budget = 256u;
    struct ax_catalog_distribution_view view;
    assert(ax_catalog_inspect_distribution(&io, &api, shifted, wire_bytes[0], &view) == 0);
    assert(view.wire && view.package_bytes == bytes && !memcmp(view.package, package, bytes));
    assert(view.package >= shifted && view.package + bytes <= shifted + wire_bytes[0]);
    assert(ax_catalog_receive_distribution(&io, &api, NULL, view.typed, view.typed_bytes) == 0);
    uint32_t typed_at = (uint32_t)(view.typed - shifted);
    const uint32_t lengths[] = {typed_at + 24u, typed_at + 28u + 28u, typed_at + 28u + 32u + 4u};
    for (unsigned index = 0; index < sizeof(lengths) / sizeof(lengths[0]); ++index) {
      uint32_t saved = axl_u32(shifted + lengths[index]);
      axl_w32(shifted + lengths[index], UINT32_MAX);
      assert(ax_catalog_inspect_distribution(&io, &api, shifted, wire_bytes[0], &view) ==
             AXL_E_FORMAT);
      assert(!view.package && !state.writes && !state.live);
      axl_w32(shifted + lengths[index], saved);
    }
    assert(!memcmp(shifted, wires[0], wire_bytes[0]));
    assert(!state.writes && !state.publishes && !state.live && state.maximum_allocation <= 256u);
    free(allocation);
  }

  for (unsigned failure = 0; failure < 5; ++failure) {
    reset();
    state.allocation_budget = budget;
    void* owned = allocated(&state, wire_bytes[0]);
    assert(owned);
    axl_copy(owned, wires[0], wire_bytes[0]);
    state.fail_file = failure == 1 ? AXL_STAGE_FILE : UINT32_MAX;
    state.fail_allocation_size = failure == 2 ? image_bytes + 128u + 31u : 0;
    state.fail_projection = failure == 3;
    state.fail_resolve = failure == 4;
    int32_t status = ax_catalog_install_distribution(&io, &api, &owned, wire_bytes[0], NULL);
    assert(status == (!failure ? AXL_OK : failure == 2 ? AXL_E_RESOURCE : AXL_E_IO));
    assert(state.created == 1 && state.peak_bytes <= budget && !owned && !state.live);
    if (failure) {
      const uint8_t* retained;
      uint32_t retained_bytes;
      struct ax_catalog_body header;
      assert(ax_catalog_parse_distribution(state.persisted_body, state.persisted_bytes, &header,
                                           &retained, &retained_bytes) == 1);
      assert(retained_bytes == bytes && !memcmp(retained, package, bytes));
      /* Failed staging/SEAL returns a clean, originally lazy object; original
       * OFF does not invoke its dirty serializer. The durable marker remains. */
      if (failure <= 2)
        assert(!state.app.meta.body && !(state.app.flags & 1u));
      struct axl_record record;
      uint32_t file;
      assert(axl_find(&io, 9, &record, &file) == (failure <= 2 ? AXL_E_NOTFOUND : AXL_OK));
      state.fail_file = UINT32_MAX;
      state.fail_projection = state.fail_resolve = 0;
      /* Original START keeps its full body: its honest, higher memory
       * requirement is not changed by the Files-owned transport optimization. */
      state.allocation_budget = 0;
      unsigned writes = state.writes;
      assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
      if (failure >= 3)
        assert(state.writes == writes); /* Repair an existing commit; do not roll it back. */
      state.allocation_budget = budget;
    }
    assert_pending(0);
    assert(state.publishes);
    state.peak_bytes = state.live_bytes + state.body_bytes;

    /* Same-version and older owned imports retain the installed code; newer
     * updates also release transport before their real execution allocation. */
    for (unsigned step = 0; step < 3; ++step) {
      unsigned version = step == 1;
      unsigned writes = state.writes;
      owned = allocated(&state, wire_bytes[version]);
      assert(owned);
      axl_copy(owned, wires[version], wire_bytes[version]);
      assert(ax_catalog_install_distribution(&io, &api, &owned, wire_bytes[version], NULL) == 0);
      assert(!owned && !state.live && state.peak_bytes <= budget);
      if (step != 1)
        assert(state.writes == writes);
      assert_pending(0);
      if (!step) {
        struct axl_receipt receipt;
        assert(axl_control(&io, &api, AXL_DISABLE, 9, &receipt) == 0);
      } else
        assert(state.app.meta.body->app_version == 0x10001u && state.app.meta.body->state == 0);
    }
  }

  for (unsigned dirty = 0; dirty < 2; ++dirty) {
    reset();
    incoming(package, bytes);
    state.allocation_budget = budget;
    state.app.flags = dirty;
    state.app.meta.angle = 3u;
    struct ax_catalog_body* original_body = state.app.meta.body;
    assert(ax_catalog_prepare_launch(&io, &api, &state.app) == AXL_E_RESOURCE);
    assert(state.app.meta.body == original_body && state.app.flags == dirty &&
           state.app.meta.angle == 3u);
    assert(!state.publishes && !state.live);
    assert(!memcmp(state.persisted_body, original_body, state.persisted_bytes));
  }

  /* F7 remains a borrowed permanent-shim allocation. Existing-name updates
   * cannot free it: resource failure preserves installed code and workspace,
   * and leaves transport ownership with its caller. */
  reset();
  incoming(original, original_bytes);
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  struct ax_stock_app previous = state.app;
  uint8_t* previous_body = malloc(state.persisted_bytes);
  assert(previous_body);
  uint32_t previous_bytes = state.persisted_bytes;
  axl_copy(previous_body, state.persisted_body, previous_bytes);
  axl_w32(package + 32u, 0x10001u);
  checksum(package, bytes);
  uint32_t typed_bytes;
  uint8_t* typed = typed_package(package, bytes, &typed_bytes);
  state.allocation_budget = budget;
  void* borrowed_owner = allocated(&state, typed_bytes);
  assert(borrowed_owner);
  axl_copy(borrowed_owner, typed, typed_bytes);
  assert(ax_catalog_receive_distribution(&io, &api, &state.app, borrowed_owner, typed_bytes) ==
         AXL_E_RESOURCE);
  assert(state.live == 1 && !memcmp(borrowed_owner, typed, typed_bytes));
  assert(!memcmp(&state.app, &previous, sizeof(previous)) &&
         !memcmp(state.persisted_body, previous_body, previous_bytes));
  struct axl_record record;
  uint32_t file;
  assert(axl_find(&io, 9, &record, &file) == 0 && record.version == 0x10000u);
  released(&state, borrowed_owner);
  state.allocation_budget = 0;
  assert(ax_catalog_receive_distribution(&io, &api, &state.app, typed, typed_bytes) == 0);
  assert_pending(0);
  assert(axl_find(&io, 9, &record, &file) == 0 && record.version == 0x10001u);
  free(previous_body);
  free(typed - 1u);
  reset();
  free(wires[0]);
  free(wires[1]);
  free(package);
}
int main(int argc, char** argv) {
  assert(argc == 4);
  uint32_t first_bytes, update_bytes;
  uint8_t* first = read_fixture(argv[1], &first_bytes);
  uint8_t* update = read_fixture(argv[2], &update_bytes);
  receive_validation(first, first_bytes);
  bounded_container(first, first_bytes);
  reset();
  incoming(first, first_bytes);
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  assert_pending(0);
  assert(state.resolved == 1 && state.projections == 1 && state.syncs == 3);
  unsigned writes = state.writes;
  incoming(first, first_bytes);
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  assert_pending(0);
  assert(state.writes == writes);

  /* Prevalidation never writes staging for corrupt code or a false identity. */
  reset();
  incoming(first, first_bytes);
  ((uint8_t*)state.app.meta.body)[state.app.meta.body->bytes - 1] ^= 1u;
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == AXL_E_CRC);
  assert(!state.writes && !state.resolved);
  assert_pending(1);
  incoming(first, first_bytes);
  state.app.meta.body->app_version++;
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == AXL_E_CONFLICT);
  assert(!state.writes && !state.resolved);

  /* Staging, code bank and authoritative journal failures retain the capsule. */
  const uint32_t failing_files[] = {AXL_STAGE_FILE, 2, 4};
  for (unsigned i = 0; i < 3; ++i) {
    reset();
    incoming(first, first_bytes);
    state.fail_file = failing_files[i];
    assert(ax_catalog_prepare_launch(&io, &api, &state.app) == AXL_E_IO);
    assert(!state.resolved && !state.projections);
    assert_pending(1);
    struct axl_record record;
    uint32_t file;
    assert(axl_find(&io, 9, &record, &file) == AXL_E_NOTFOUND);
  }

  /* Code can commit before journal/cache, catalog or body persistence fails.
   * Every failure keeps the pending body, and retry never republishes code. */
  for (unsigned failure = 0; failure < 4; ++failure) {
    reset();
    incoming(first, first_bytes);
    state.fail_sync_at = failure == 0 ? 2 : failure == 2 ? 3 : 0;
    state.fail_projection = failure == 1;
    state.fail_resolve = failure == 3;
    int32_t status = ax_catalog_prepare_launch(&io, &api, &state.app);
    assert(status == AXL_E_IO);
    assert_pending(1);
    writes = state.writes;
    state.fail_sync_at = 0;
    state.fail_resolve = 0;
    state.fail_projection = 0;
    assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
    assert_pending(0);
    assert(state.writes == writes);
  }

  /* Updates preserve the shared disabled state; older imports never downgrade. */
  struct axl_receipt receipt;
  assert(axl_control(&io, &api, AXL_DISABLE, 9, &receipt) == 0);
  incoming(update, update_bytes);
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  assert_pending(0);
  assert(state.app.meta.body->state == 0 && state.app.meta.body->app_version == 0x10001u);
  writes = state.writes;
  incoming(first, first_bytes);
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  assert_pending(0);
  assert(state.writes == writes && state.app.meta.body->app_version == 0x10001u);

  /* SEND reconstructs code, Note and Program without rewriting any file. */
  void* message;
  uint32_t bytes;
  assert(ax_catalog_export_message(&io, &api, &state.app, &message, &bytes) == 0);
  assert(message && bytes > update_bytes && state.writes == writes);
  FILE* output = fopen(argv[3], "wb");
  assert(output && fwrite(message, 1, bytes, output) == bytes && fclose(output) == 0);
  released(&state, message);
  assert_pending(0);

  /* A damaged installed code bank cannot be exported as a working package. */
  struct axl_record record;
  uint32_t file;
  assert(axl_find(&io, 9, &record, &file) == 0);
  struct file* damaged = file_at(file, 0);
  assert(damaged && damaged->bytes);
  damaged->data[damaged->bytes - 1] ^= 1u;
  assert(ax_catalog_export_message(&io, &api, &state.app, &message, &bytes) == AXL_E_CRC);
  assert(!message && !bytes && state.writes == writes);
  assert_pending(0);

  reset();
  incoming(first, first_bytes);
  assert(ax_catalog_export_message(&io, &api, &state.app, &message, &bytes) == 0);
  assert(!state.writes && !state.syncs);
  released(&state, message);
  assert_pending(1);
  reset();

  /* RECEIVE validates a new name without publishing code or changing the
   * source. A same-ID update commits code and preserves the receiver. */
  uint32_t typed_bytes;
  uint8_t* typed = typed_package(update, update_bytes, &typed_bytes);
  assert(ax_catalog_receive_distribution(&io, &api, NULL, typed, typed_bytes) == 0);
  assert(!state.writes && !state.syncs && !state.live);
  incoming(first, first_bytes);
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  struct ax_stock_app previous = state.app;
  uint32_t previous_body_bytes = state.app.meta.body->bytes;
  uint8_t* previous_body = malloc(previous_body_bytes);
  assert(previous_body);
  axl_copy(previous_body, state.app.meta.body, previous_body_bytes);
  writes = state.writes;
  typed[typed_bytes - 1u] ^= 1u;
  assert(ax_catalog_receive_distribution(&io, &api, &state.app, typed, typed_bytes) == AXL_E_CRC);
  assert(state.writes == writes && !memcmp(&state.app, &previous, sizeof(previous)) &&
         !memcmp(state.app.meta.body, previous_body, previous_body_bytes));
  typed[typed_bytes - 1u] ^= 1u;
  assert(ax_catalog_receive_distribution(&io, &api, &state.app, typed, typed_bytes) == 0);
  assert(!memcmp(&state.app, &previous, sizeof(previous)));
  axl_w32(previous_body + 16u, 0x10001u);
  assert(!memcmp(state.app.meta.body, previous_body, previous_body_bytes));
  assert_pending(0);
  writes = state.writes;
  assert(ax_catalog_receive_distribution(&io, &api, &state.app, typed, typed_bytes) == 0);
  assert(state.writes == writes && !state.live);
  struct ax_stock_app unrelated = {0};
  assert(ax_catalog_receive_distribution(&io, &api, &unrelated, typed, typed_bytes) ==
         AXL_E_CONFLICT);
  assert(state.writes == writes && !state.live);
  /* Ordinary START repairs a same-name update whose code committed before
   * catalog publication. It also retries the final catalog storage barrier. */
  reset();
  incoming(first, first_bytes);
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  state.fail_projection = 1;
  assert(ax_catalog_receive_distribution(&io, &api, &state.app, typed, typed_bytes) == AXL_E_IO);
  assert(state.app.meta.body->app_version == 0x10000u);
  writes = state.writes;
  state.fail_projection = 0;
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  assert(state.app.meta.body->app_version == 0x10001u && state.writes == writes);

  /* Exchange import uses the same original typed body, leaves installation
   * pending for START, and accepts the complete F7 envelope without recoding. */
  reset();
  static const uint16_t imported_name[32] = {'E', 'x', 'a', 'm', 'p', 'l', 'e', 0};
  struct ax_catalog_distribution_view view;
  assert(ax_catalog_inspect_distribution(&io, &api, typed, typed_bytes, &view) == 0);
  assert(!view.wire && !view.name[0] && view.header.app_id == 9 &&
         view.package_bytes == update_bytes && !memcmp(view.package, update, update_bytes));
  assert(ax_catalog_import_typed(&io, &api, imported_name, typed, typed_bytes) == 0);
  assert(state.created == 1 && !state.writes && !state.attachments);
  assert_pending(1);
  assert(ax_catalog_export_message(&io, &api, &state.app, &message, &bytes) == 0);
  uint8_t* complete = malloc(bytes);
  assert(complete && message && bytes);
  /* Both spans have the exact validated export size, without a terminator. */
  axl_copy(complete, message, bytes);
  released(&state, message);
  reset();
  assert(ax_catalog_inspect_distribution(&io, &api, complete, bytes, &view) == 0);
  assert(view.wire && view.parts.note_bytes == 8 && view.parts.program_bytes == 14);
  for (uint32_t truncated = 0; truncated < bytes; ++truncated)
    assert(ax_catalog_import_message(&io, &api, complete, truncated) != 0);
  assert(!state.created && !state.writes);
  assert(ax_catalog_import_message(&io, &api, complete, bytes) == 0);
  assert(state.created == 1 && state.attachments == 1 && !state.writes);
  assert_pending(1);
  assert(ax_catalog_prepare_launch(&io, &api, &state.app) == 0);
  assert_pending(0);
  free(complete);
  free(previous_body);
  free(typed - 1u);
  reset();
  free(first);
  free(update);
  return 0;
}
