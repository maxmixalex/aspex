/* SPDX-License-Identifier: GPL-2.0-or-later
 * The real component allocator, with a bounded/faulting public API provider.
 * Host allocation is only backing storage; this is not an original-OS model. */
#include "aspex_sdk.h"
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <unwind.h>
#define CAS_COMPONENT
#define malloc component_malloc
#define calloc component_calloc
#define realloc component_realloc
#define free component_free
#include "runtime.c"
#undef malloc
#undef calloc
#undef realloc
#undef free

static struct backing {
  void* raw;
  ax_u32 bytes;
} blocks[128];
static size_t live, peak, limit = 65536;
static unsigned calls, frees, failures, refuse_release;
static void* allocate(void* context, ax_u32 bytes) {
  assert(context == blocks);
  ++calls;
  if (failures) {
    --failures;
    return NULL;
  }
  if (bytes > limit - live)
    return NULL;
  for (unsigned i = 0; i < sizeof(blocks) / sizeof(blocks[0]); ++i)
    if (!blocks[i].raw) {
      unsigned char* raw = malloc((size_t)bytes + 1);
      assert(raw);
      blocks[i] = (struct backing){raw, bytes};
      live += bytes;
      if (live > peak)
        peak = live;
      /* The public API promises no malloc alignment. Exercise its worst pad. */
      return raw + 1;
    }
  assert(0);
  return NULL;
}
static ax_status release(void* context, void* pointer) {
  assert(context == blocks);
  if (refuse_release)
    return AX_E_RESOURCE;
  for (unsigned i = 0; i < sizeof(blocks) / sizeof(blocks[0]); ++i)
    if (blocks[i].raw && (unsigned char*)blocks[i].raw + 1 == pointer) {
      live -= blocks[i].bytes;
      free(blocks[i].raw);
      blocks[i] = (struct backing){NULL, 0};
      ++frees;
      return AX_OK;
    }
  assert(0);
  return AX_E_ARGUMENT;
}
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .major = 1,
                                  .minor = 4,
                                  .size = sizeof(api),
                                  .context = blocks,
                                  .mem_alloc = allocate,
                                  .mem_free = release};
static unsigned sleep_calls, query_calls, service_fault, sleep_fault, allocating;
static void* pressure_allocate(void* context, ax_u32 bytes) {
  assert(!allocating);
  allocating = 1;
  void* result = allocate(context, bytes);
  allocating = 0;
  return result;
}
static ax_status sleep_tick(void* context, ax_u32 ticks) {
  assert(context == blocks && ticks == 1 && !allocating && current);
  ++sleep_calls;
  return sleep_fault && sleep_calls == sleep_fault ? AX_E_IO : AX_OK;
}
static ax_status query_service(void* context, ax_u32 id, ax_u32 version,
                               struct ax_service* service) {
  assert(context == blocks && id == AX_SERVICE_THREADS && version == AX_THREADS_VERSION);
  ++query_calls;
  if (service_fault == 1)
    return AX_E_UNAVAILABLE;
  if (service_fault == 6)
    return AX_E_IO;
  static struct ax_threads_api threads;
  threads = (struct ax_threads_api){.size = sizeof(threads), .sleep = sleep_tick};
  *service = (struct ax_service){sizeof(*service),
                                 AX_SERVICE_THREADS,
                                 AX_THREADS_VERSION,
                                 AX_SERVICE_EXPERIMENTAL,
                                 sizeof(threads),
                                 &threads,
                                 context};
  if (service_fault == 2)
    --service->table_bytes;
  if (service_fault == 3)
    ++service->version;
  if (service_fault == 4)
    service->context = NULL;
  if (service_fault == 5)
    threads.sleep = NULL;
  return AX_OK;
}
static void verify(const unsigned char* p, size_t n, unsigned char value) {
  assert(p && (uintptr_t)p % _Alignof(max_align_t) == 0);
  for (size_t i = 0; i < n; ++i)
    assert(p[i] == value);
}
static void fill(unsigned char* p, size_t n, unsigned char value) {
  for (size_t i = 0; i < n; ++i)
    p[i] = value;
}
static uint32_t random_value = 0x91827465u;
static uint32_t random_next(void) {
  random_value ^= random_value << 13;
  random_value ^= random_value >> 17;
  random_value ^= random_value << 5;
  return random_value;
}
static void pressure_tests(void) {
  struct ax_api provider = api;
  provider.minor = 8;
  provider.capabilities = AX_CAP_SYSTEM_SERVICES;
  provider.query_service = query_service;
  provider.mem_alloc = pressure_allocate;
  for (service_fault = 0; service_fault != 7; ++service_fault) {
    query_calls = sleep_calls = sleep_fault = failures = 0;
    int status = cas_runtime_begin_engine(&provider);
    assert(query_calls == 1);
    if (service_fault >= 2) {
      assert(status == (service_fault == 6 ? AX_E_IO : AX_E_ABI));
      assert(!current && !retry_sleep && !retry_context && !retry_ticks);
      continue;
    }
    assert(status == AX_OK && cas_runtime_begin_engine(&provider) == AX_E_ABI);
    assert(query_calls == 1);
    unsigned char* kept = component_malloc(32);
    assert(kept && !sleep_calls);
    fill(kept, 32, 0x7a);
    failures = 3;
    unsigned before = calls;
    unsigned char* grown = component_realloc(kept, 8000);
    if (service_fault == 1) {
      assert(!grown && !sleep_calls && calls == before + 1);
      verify(kept, 32, 0x7a);
      failures = 0;
      component_free(kept);
    } else {
      assert(grown && sleep_calls == 3 && calls == before + 4 && query_calls == 1);
      verify(grown, 32, 0x7a);
      failures = 2;
      void* second = component_malloc(9000);
      assert(second && sleep_calls == 5 && retry_ticks == 27);
      component_free(second);
      component_free(grown);
    }
    assert(!live && !cas_runtime_end() && !retry_sleep && !retry_context && !retry_ticks);
  }
  service_fault = 0;
  for (sleep_fault = 0; sleep_fault < 3; sleep_fault += 2) {
    query_calls = sleep_calls = 0;
    assert(cas_runtime_begin_engine(&provider) == AX_OK);
    unsigned char* kept = component_malloc(32);
    fill(kept, 32, 0x35);
    failures = 100;
    unsigned before = calls;
    assert(!component_realloc(kept, 8000));
    assert(sleep_calls == (sleep_fault ? 2u : 32u));
    assert(calls == before + (sleep_fault ? 2u : 33u));
    assert(!retry_ticks && query_calls == 1);
    verify(kept, 32, 0x35);
    assert(!component_malloc(9000) && sleep_calls == (sleep_fault ? 2u : 32u));
    failures = 0;
    component_free(kept);
    assert(!cas_runtime_end() && !live && !retry_sleep && !retry_context);
  }
  sleep_fault = sleep_calls = 0;
  assert(cas_runtime_begin_engine(&provider) == AX_OK);
  void* shared = component_malloc(32);
  assert(shared && !sleep_calls);
  /* A completed failed leaf load consumes this same engine budget. Seven
   * leaf recovery ticks leave only twenty-five for later arena pressure. */
  for (unsigned i = 0; i != 7; ++i)
    assert(cas_runtime_pressure_tick());
  assert(sleep_calls == 7 && retry_ticks == 25);
  failures = 100;
  unsigned before = calls;
  assert(!component_malloc(9000));
  assert(sleep_calls == 32 && calls == before + 26 && !retry_ticks);
  assert(!cas_runtime_pressure_tick() && sleep_calls == 32);
  failures = 0;
  component_free(shared);
  assert(!cas_runtime_end() && !cas_runtime_pressure_tick() && sleep_calls == 32);
  sleep_calls = 0;
  assert(cas_runtime_begin_engine(&provider) == AX_OK);
  void* retained = component_malloc(32);
  assert(retained && !sleep_calls);
  refuse_release = 1;
  component_free(retained);
  assert(cas_runtime_end() == 1 && current && !retry_sleep && !retry_context && !retry_ticks);
  refuse_release = 0;
  assert(!cas_runtime_end() && !current && !live);
}
int main(void) {
  assert(!component_malloc(1));
  assert(cas_runtime_begin(NULL) == AX_E_ABI);
  assert(cas_runtime_begin(&api) == AX_OK);
  assert(cas_runtime_begin(&api) == AX_E_ABI);
  unsigned before = calls;
  assert(!component_malloc(SIZE_MAX));
  assert(!component_calloc(SIZE_MAX, 2));
  assert(!component_malloc(UINT32_MAX));
  assert(calls == before);
  unsigned char* zero = component_calloc(0, 0);
  assert(zero);
  component_free(zero);
  zero = component_calloc(101, 3);
  verify(zero, 303, 0);
  component_free(zero);
  assert(live == 0);

  /* The numeric working set must share one public allocation even when
   * earlier UI owners have left holes in separate original small pools. */
  before = calls;
  unsigned char* first = component_malloc(1536);
  unsigned char* second = component_malloc(1536);
  assert(first && second && calls == before + 1 && live == 4000);
  fill(first, 1536, 0x46);
  fill(second, 1536, 0x97);
  component_free(first);
  verify(second, 1536, 0x97);
  assert(live == 4000);
  component_free(second);
  assert(live == 0);

  /* Adjacent holes coalesce and realloc grows into a free neighbour without
   * asking the original allocator for another overlapping allocation. */
  unsigned char* a = component_malloc(96);
  unsigned char* b = component_malloc(192);
  unsigned char* c = component_malloc(192);
  unsigned char* d = component_malloc(96);
  assert(a && b && c && d);
  fill(a, 96, 0x37);
  before = calls;
  component_free(b);
  component_free(c);
  assert(component_realloc(a, 400) == a);
  verify(a, 96, 0x37);
  assert(calls == before);
  fill(a, 400, 0x56);
  assert(component_realloc(a, 32) == a);
  verify(a, 32, 0x56);
  b = component_malloc(320);
  assert(b && calls == before);
  failures = 1;
  assert(!component_realloc(a, 8000));
  verify(a, 32, 0x56);
  assert(component_realloc(d, 0) == NULL);
  component_free(a);
  component_free(b);
  assert(live == 0);

  /* Repeat the small-object shape without accumulating original allocations.
   * The limit and call count are fixture bounds, not physical-page claims. */
  unsigned total_calls = 0;
  for (unsigned cycle = 0; cycle < 200; ++cycle) {
    unsigned char* objects[112];
    before = calls;
    for (unsigned i = 0; i < 112; ++i) {
      size_t bytes = 20 + i % 19;
      objects[i] = component_malloc(bytes);
      assert(objects[i]);
      fill(objects[i], bytes, (unsigned char)i);
    }
    assert(calls - before <= 4);
    total_calls += calls - before;
    for (unsigned i = 0; i < 112; ++i) {
      unsigned index = (i * 37) % 112;
      verify(objects[index], 20 + index % 19, (unsigned char)index);
      component_free(objects[index]);
    }
    assert(live == 0 && cas_runtime_end() == 0);
    assert(cas_runtime_begin(&api) == AX_OK);
  }

  struct sample {
    unsigned char* pointer;
    size_t bytes;
    unsigned char value;
  } samples[64] = {{0}};
  unsigned allocation_failures = 0;
  for (unsigned step = 0; step < 50000; ++step) {
    unsigned index = random_next() % 64;
    struct sample* item = &samples[index];
    if (item->pointer)
      verify(item->pointer, item->bytes, item->value);
    unsigned operation = random_next() % 4;
    if (item->pointer && operation == 0) {
      component_free(item->pointer);
      item->pointer = NULL;
    } else {
      size_t bytes = 1 + random_next() % 4096;
      unsigned char* replacement = component_realloc(item->pointer, bytes);
      if (replacement) {
        if (item->pointer)
          verify(replacement, bytes < item->bytes ? bytes : item->bytes, item->value);
        item->pointer = replacement;
        item->bytes = bytes;
        item->value = (unsigned char)step;
        fill(item->pointer, item->bytes, item->value);
      } else {
        ++allocation_failures;
        if (item->pointer)
          verify(item->pointer, item->bytes, item->value);
      }
    }
    assert(live <= limit);
  }
  for (unsigned i = 0; i < 64; ++i)
    component_free(samples[i].pointer);
  assert(allocation_failures && live == 0);

  assert(component_malloc(12) && component_malloc(9000));
  assert(cas_runtime_end() == 2 && live == 0);
  assert(cas_runtime_begin(&api) == AX_OK);
  a = component_malloc(12);
  assert(a);
  refuse_release = 1;
  component_free(a);
  assert(live && cas_runtime_end() == 1);
  assert(cas_runtime_begin(&api) == AX_E_ABI);
  refuse_release = 0;
  assert(cas_runtime_end() == 0 && live == 0);
  assert(!component_malloc(12) && cas_runtime_end() == 0);
  pressure_tests();
  printf("component arenas: 200 lifecycles, 50000 randomized operations, "
         "112 small allocations in %u API calls per lifecycle; peak=%zu; frees=%u\n",
         total_calls / 200, peak, frees);
  return 0;
}
