/* SPDX-License-Identifier: GPL-2.0-or-later
 * Actual ARM instructions and actual AXRT loader; OS files/allocator/cache
 * publication are modeled by this fixture and are not hardware acceptance. */
#include "supervisor.h"
#include "aspex_executable_memory_service.h"
#include "eigen_cas.h"
#include <string.h>
#include <stdint.h>
#include "fixture_resources.h"
static union {
  uint64_t align;
  unsigned char bytes[256 * 1024];
} arena;
struct block {
  struct block* next;
  ax_u32 bytes, available, padding;
};
static struct block* first;
static struct {
  ax_u32 index, position, used;
} files[4];
static ax_u32 current_key, unavailable, corrupt, close_failed;
ax_u32 fixture_live, fixture_peak, fixture_calls, fixture_cases, fixture_publish;
ax_u32 fixture_file_open, fixture_file_peak, fixture_reads, fixture_phase_peak;
ax_u32 fixture_arena_offset;
ax_u32 fixture_heap_budget;
struct record {
  ax_u32 api_peak, engine_peak, polls, publish, reads, status, allocations;
} fixture_records[32];
static void* allocate(void* context, ax_u32 bytes) {
  (void)context;
  if (bytes > UINT32_MAX - 15)
    return 0;
  bytes = (bytes + 15) & ~15u;
  for (struct block* p = first; p; p = p->next) {
    if (!p->available || p->bytes < bytes)
      continue;
    if (p->bytes > bytes + sizeof(*p) + 16) {
      struct block* next = (struct block*)((unsigned char*)(p + 1) + bytes);
      *next = (struct block){p->next, p->bytes - bytes - sizeof(*p), 1, 0};
      p->next = next;
      p->bytes = bytes;
    }
    p->available = 0;
    fixture_live += p->bytes;
    ++fixture_calls;
    if (fixture_live > fixture_peak)
      fixture_peak = fixture_live;
    if (fixture_live > fixture_phase_peak)
      fixture_phase_peak = fixture_live;
    memset(p + 1, 0, p->bytes);
    return p + 1;
  }
  return 0;
}
static ax_i32 release(void* context, void* value) {
  (void)context;
  if (!value)
    return 0;
  struct block* p = (struct block*)value - 1;
  if (p->available)
    return AX_E_ARGUMENT;
  fixture_live -= p->bytes;
  memset(value, 0xdd, p->bytes);
  p->available = 1;
  for (p = first; p && p->next;) {
    if (p->available && p->next->available) {
      p->bytes += sizeof(*p) + p->next->bytes;
      p->next = p->next->next;
    } else
      p = p->next;
  }
  return 0;
}
static ax_i32 open_path(void* context, const char* path, ax_u32 mode) {
  (void)context;
  if (mode != AX_PATH_READ)
    return AX_E_READ_ONLY;
  for (ax_u32 index = 0; index < FIXTURE_RESOURCE_COUNT; ++index) {
    if (strcmp(path, fixture_resources[index].path))
      continue;
    for (unsigned slot = 0; slot < 4; ++slot)
      if (!files[slot].used) {
        files[slot].used = 1;
        files[slot].index = index;
        files[slot].position = 0;
        if (++fixture_file_open > fixture_file_peak)
          fixture_file_peak = fixture_file_open;
        return slot;
      }
    return AX_E_RESOURCE;
  }
  return AX_E_NOT_FOUND;
}
static ax_i32 read_file(void* context, ax_i32 file, void* destination, ax_u32 bytes) {
  (void)context;
  if ((ax_u32)file >= 4 || !files[file].used)
    return AX_E_HANDLE;
  const struct fixture_resource* resource = &fixture_resources[files[file].index];
  ax_u32 left = resource->bytes - files[file].position;
  if (bytes > left)
    bytes = left;
  /* Exercise short reads during image, relocation, and rule loading. */
  if (bytes > 271)
    bytes = 271;
  memcpy(destination, resource->data + files[file].position, bytes);
  if (corrupt && files[file].position <= 100 && files[file].position + bytes > 100)
    ((unsigned char*)destination)[100 - files[file].position] ^= 1;
  files[file].position += bytes;
  ++fixture_reads;
  return bytes;
}
static ax_i32 size_file(void* context, ax_i32 file) {
  (void)context;
  return (ax_u32)file < 4 && files[file].used ? (ax_i32)fixture_resources[files[file].index].bytes
                                              : AX_E_HANDLE;
}
static ax_i32 seek_file(void* context, ax_i32 file, ax_i32 position, ax_u32 origin) {
  (void)context;
  if ((ax_u32)file >= 4 || !files[file].used || origin != AX_SEEK_SET || position < 0 ||
      (ax_u32)position > fixture_resources[files[file].index].bytes)
    return AX_E_RANGE;
  files[file].position = position;
  return position;
}
static ax_i32 close_file(void* context, ax_i32 file) {
  (void)context;
  if ((ax_u32)file >= 4 || !files[file].used)
    return AX_E_HANDLE;
  files[file].used = 0;
  --fixture_file_open;
  return close_failed ? AX_E_IO : AX_OK;
}
static ax_u32 key_wait(ax_u32 wait) {
  (void)wait;
  return current_key;
}
static ax_i32 publish(void* context, void* data, ax_u32 bytes) {
  (void)context;
  if (fixture_file_open)
    return AX_E_BUSY;
  for (struct block* p = first; p; p = p->next) {
    if (!p->available && (uintptr_t)data >= (uintptr_t)(p + 1) &&
        (uintptr_t)data - (uintptr_t)(p + 1) <= p->bytes &&
        bytes <= p->bytes - ((uintptr_t)data - (uintptr_t)(p + 1))) {
      ++fixture_publish;
      return AX_OK;
    }
  }
  return AX_E_ARGUMENT;
}
static const struct ax_executable_memory_api publication = {sizeof(publication), 1, publish};
static ax_i32 query(void* context, ax_u32 id, ax_u32 version, struct ax_service* output) {
  if (unavailable || id != AX_SERVICE_EXECUTABLE_MEMORY || version != 1)
    return AX_E_UNAVAILABLE;
  *output = (struct ax_service){sizeof(*output),     id,           version, 0,
                                sizeof(publication), &publication, context};
  return AX_OK;
}
static const struct ax_path_api paths = {.size = sizeof(paths), .open = open_path};
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .major = 1,
                                  .minor = 8,
                                  .size = sizeof(api),
                                  .firmware_revision = 19148,
                                  .capabilities = AX_CAP_SYSTEM_SERVICES,
                                  .context = (void*)1,
                                  .mem_alloc = allocate,
                                  .mem_free = release,
                                  .file_read = read_file,
                                  .file_size = size_file,
                                  .file_seek = seek_file,
                                  .file_close = close_file,
                                  .paths = &paths,
                                  .query_service = query,
                                  .key_wait = key_wait};
static struct cas_view view;
static char session[CAS_SESSION_BYTES];
static const struct {
  const char* expression;
  const char* answer;
} cases[] = {{"1/3+1/6", "1/2\n"},
             {"100!", "93326215443944152681699238856266700490715968264381621468592963895"
                      "21759999322991560894146397615651828625369792082722375825118521091"
                      "6864000000000000000000000000\n"},
             {"simplify(sin(x)^2+cos(x)^2)", "1\n"},
             {"expand((x+1)^4)", "x^4 + 4 x^3 + 6 x^2 + 4 x + 1\n"},
             {"factor(x^4-1)", "(x - 1) (x + 1) (x^2 + 1)\n"},
             {"factor(360)", "2^3 3^2 5\n"},
             {"d(sin(x)*x^2,x)", "2 x sin(x) + x^2 cos(x)\n"},
             {"integral(x^2,x)", "1/3 x^3\n"},
             {"integral(sin(x),x)", "-cos(x)\n"},
             {"defint(x^2,x,0,1)", "1/3\n"},
             {"roots(x^2-2,x)", "(-2^(1/2),2^(1/2))\n"},
             {"det(((1,2),(3,4)))", "-2\n"},
             {"inv(((1,2),(3,4)))", "((-2,1),(3/2,-1/2))\n"},
             {"inner(((1,2),(3,4)),((5,6),(7,8)))", "((19,22),(43,50))\n"},
             {"float(sqrt(2))", "1.414213562\n"},
             {"solve(x^2-2,x)", "(-2^(1/2),2^(1/2))\n"},
             {"a=7", ""},
             {"a+1", "8\n"},
             {"float(sin(1))", "0.8414709848\n"},
             {"integral(integral(x,x),x)", "1/6 x^3\n"},
             {"simplify(d(integral(x*sin(x),x),x)-x*sin(x))", "0\n"},
             {"f(x)=x^2+1\nb=quote(a)\ns=\"hello world\"\nq=float(1/7)\nm=((1/3,2),(3,4))", ""},
             {"a=9\nb\nf(a)\nq==float(1/7)\ns\nm[1,1]", "9\n82\n1\nhello world\n1/3\n"}};
static int evaluate(const char* expression, unsigned budget, unsigned expected) {
  strcpy(view.expression, expression);
  fixture_phase_peak = 0;
  struct cas_evaluation request = {CAS_PHASE_VERSION,
                                   sizeof(request),
                                   &view,
                                   session,
                                   sizeof(session),
                                   budget,
                                   1000000,
                                   0,
                                   0,
                                   0,
                                   0,
                                   0};
  ax_u32 published = fixture_publish, reads = fixture_reads, allocations = fixture_calls;
  ax_i32 status = cas_evaluate_phase(&api, &request);
  if (fixture_cases < 32)
    fixture_records[fixture_cases] =
        (struct record){fixture_phase_peak,          request.peak_bytes,    request.polls,
                        fixture_publish - published, fixture_reads - reads, request.status,
                        fixture_calls - allocations};
  if (status || request.live_bytes || fixture_live || fixture_file_open)
    return 1;
  if ((unsigned)request.status != expected)
    return 2;
  return 0;
}
int cas_contract_entry(void) {
  fixture_heap_budget = CAS_ENGINE_HEAP_BUDGET;
  if (fixture_arena_offset > 4096 || (fixture_arena_offset & 15))
    return 99;
  first = (struct block*)(arena.bytes + fixture_arena_offset);
  *first = (struct block){0, sizeof(arena.bytes) - fixture_arena_offset - sizeof(*first), 1, 0};
  current_key = AX_KEY_NONE;
  view.magic = CAS_PHASE_MAGIC;
  view.version = CAS_PHASE_VERSION;
  view.bytes = sizeof(view);
  for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
    int error = evaluate(cases[i].expression, CAS_ENGINE_HEAP_BUDGET, EIGEN_OK);
    if (error || strcmp(view.answer, cases[i].answer))
      return 100 + i;
    ++fixture_cases;
  }
  if (evaluate("a=99\n1/0", CAS_ENGINE_HEAP_BUDGET, EIGEN_ERROR) || !strstr(session, "a=quote(9)"))
    return 200;
  ++fixture_cases;
  current_key = AX_KEY_ON_C;
  if (evaluate("expand((x+1)^9)", CAS_ENGINE_HEAP_BUDGET, EIGEN_CANCELLED))
    return 201;
  current_key = AX_KEY_NONE;
  ++fixture_cases;
  if (evaluate("expand((x+1)^9)", 256, EIGEN_OOM))
    return 202;
  ++fixture_cases;
  if (evaluate("a+1", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK) || strcmp(view.answer, "10\n"))
    return 203;
  ++fixture_cases;
  char deep[160];
  memset(deep, '(', 70);
  deep[70] = '1';
  memset(deep + 71, ')', 70);
  deep[141] = 0;
  if (evaluate(deep, CAS_ENGINE_HEAP_BUDGET, EIGEN_LIMIT))
    return 207;
  ++fixture_cases;
  unsigned before = fixture_publish;
  unavailable = 1;
  if (!evaluate("1+1", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK) || fixture_live || fixture_file_open ||
      fixture_publish != before)
    return 204;
  unavailable = 0;
  corrupt = 1;
  if (!evaluate("1+1", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK) || fixture_live || fixture_file_open ||
      fixture_publish != before)
    return 205;
  corrupt = 0;
  close_failed = 1;
  if (!evaluate("1+1", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK) || fixture_live || fixture_file_open ||
      fixture_publish != before)
    return 206;
  close_failed = 0;
  return 0;
}
