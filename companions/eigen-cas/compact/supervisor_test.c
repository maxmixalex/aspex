/* SPDX-License-Identifier: GPL-2.0-or-later
 * Real supervisor policy with synthetic synchronous phase and save providers. */
#define main application_main
#include "supervisor.c"
#undef main
#include <assert.h>
#include <stdlib.h>

static struct ax_api test_api;
static unsigned scenario, steps, saves, module_live, loaded, unloaded, redrawn;
static const char* home_text;
static int token;
static unsigned checkpoint_live, checkpoint_allocations, checkpoint_releases;
static void* checkpoint_retained;
static void* checkpoint_allocate(void* context, ax_u32 bytes) {
  assert(context == &token && module_live != 1);
  ++checkpoint_allocations;
  if (scenario == 5 || (scenario == 6 && bytes == CAS_MATH_CHECKPOINT_BYTES && steps == 1))
    return NULL;
  void* result = malloc(bytes);
  assert(result);
  ++checkpoint_live;
  return result;
}
static ax_status checkpoint_release(void* context, void* data) {
  assert(context == &token && !module_live && data && checkpoint_live);
  ++checkpoint_releases;
  if (scenario == 7 && checkpoint_releases == 1) {
    checkpoint_retained = data;
    return AX_E_IO;
  }
  free(data);
  --checkpoint_live;
  return AX_OK;
}

static int32_t test_ui(const struct ax_api* api, struct cas_view* state, char* input_definitions) {
  assert(api == &test_api && state == &view && module_live == 1);
  assert(state->expression == expression.data && expression.capacity == CAS_EXPRESSION_BYTES);
  assert(input_definitions == definitions.data &&
         state->expression_capacity == CAS_EXPRESSION_BYTES);
  assert(state->math_checkpoint == checkpoint.data &&
         checkpoint.capacity == CAS_MATH_CHECKPOINT_BYTES);
  ++steps;
  if (steps == 1) {
    memset(state->math_checkpoint, 'A', 48);
    state->math_checkpoint[48] = 0;
    state->math_checkpoint_bytes = 48;
    return CAS_UI_EVALUATE;
  }
  assert(state->math_checkpoint_bytes == 48 && strlen(state->math_checkpoint) == 48);
  for (unsigned i = 0; i < 48; ++i)
    assert(state->math_checkpoint[i] == 'A');
  if (steps == 2) {
    assert(!strcmp(input_definitions, scenario == 1 ? "" : "a=7\n"));
    assert(state->result_valid == (scenario != 1));
    if (scenario == 3)
      strcpy(state->answer, "a\nb");
    return CAS_UI_SEND_HOME;
  }
  assert(steps == 3 && !home_text && !strcmp(input_definitions, scenario == 1 ? "" : "a=7\n"));
  if (!scenario) {
    assert(saves == 1 && state->save_failed && state->result_valid &&
           !strcmp(state->answer, "1/2\n"));
    return CAS_UI_SEND_HOME; /* A failed save stays in UI; an explicit retry succeeds. */
  }
  assert(!saves && strstr(state->message, "cannot be sent"));
  return CAS_UI_EXIT_UNSAVED;
}
static int32_t test_engine(const struct ax_api* api, const struct cas_host* host,
                           struct cas_evaluation* evaluation) {
  assert(api == &test_api && host->bytes == sizeof(*host) && module_live == 2);
  assert(evaluation->view == &view && !view.math_checkpoint && checkpoint.capacity == 49);
  assert(evaluation->session == definitions.data &&
         evaluation->session_capacity == definitions.capacity);
  assert(expression.capacity == strlen(view.expression) + 1u && definitions.capacity == 1);
  if (scenario != 1) {
    evaluation->session_replacement = checkpoint_allocate(&token, sizeof("a=7\n"));
    evaluation->session_replacement_bytes = sizeof("a=7\n");
    strcpy(evaluation->session_replacement, "a=7\n");
  }
  strcpy(view.answer, "1/2\n");
  evaluation->status = scenario == 1 ? 2 : 0;
  return scenario == 4 ? AX_E_RESOURCE : AX_OK;
}
ax_status ax_overlay_load(const struct ax_api* api, const char* path,
                          const struct ax_overlay_identity* identity, struct ax_overlay* out) {
  assert(api == &test_api && identity && out && !module_live);
  ++loaded;
  if (!strcmp(path, cas_ui_asset.path)) {
    module_live = 1;
    out->entry = (uintptr_t)test_ui;
  } else if (!strcmp(path, cas_persistence_asset.path)) {
    module_live = 3;
    out->entry = (uintptr_t)cas_persistence_entry;
  } else {
    assert(!strcmp(path, cas_engine_asset.path));
    module_live = 2;
    out->entry = (uintptr_t)test_engine;
  }
  return AX_OK;
}
ax_status ax_overlay_unload(const struct ax_api* api, struct ax_overlay* module) {
  assert(api == &test_api && module && module_live);
  ++unloaded;
  unsigned retiring = module_live;
  module_live = 0;
  module->entry = 0;
  if ((scenario == 8 && retiring == 3) || (scenario == 9 && retiring == 1)) {
    module->allocation = &token; /* Core cleanup retains bytes, never executable callbacks. */
    return scenario == 9 ? AX_OK : AX_E_RESOURCE;
  }
  return AX_OK;
}
ax_status ax_overlay_load_detailed(const struct ax_api* api, const char* path,
                                   const struct ax_overlay_identity* identity,
                                   struct ax_overlay* module, ax_u32* allocation_failed) {
  assert(allocation_failed);
  *allocation_failed = 0;
  return ax_overlay_load(api, path, identity, module);
}
int __wrap_session_load(char* data, size_t bytes, uint32_t* saved_generation) {
  assert(data == definitions.data && bytes == CAS_SESSION_BYTES &&
         saved_generation == &persistence_state.generation);
  return 0;
}
int __wrap_session_save(const char* data, uint32_t* saved_generation) {
  assert(module_live == 3 && data == definitions.data &&
         saved_generation == &persistence_state.generation);
  assert(strstr(data, "a=7\n") && strstr(data, "#W:32768\n") && !home_text);
  ++saves;
  if (saves == 1)
    return -1;
  ++*saved_generation;
  return 0;
}
int __wrap_cas_draft_stage(const struct cas_view* state, uint32_t target) {
  assert(state == &view && target == persistence_state.generation + 1u && module_live == 3);
  return 0;
}
int __wrap_cas_draft_load(struct cas_view* state, uint32_t target) {
  (void)state;
  (void)target;
  assert(0); /* This fixture has no committed prior definitions.data. */
  return -1;
}
const struct ax_api* aspex_api(void) {
  return &test_api;
}
int cas_runtime_begin(const struct ax_api* api) {
  assert(api == &test_api && module_live == 3);
  return 0;
}
unsigned cas_runtime_end(void) {
  assert(module_live == 3);
  return 0;
}
void cas_runtime_result_home(const char* text) {
  assert(!module_live && loaded == unloaded && saves == 2 && text == view.answer);
  assert(!strcmp(text, "1/2"));
  home_text = text;
}
static void* surface(void* context) {
  assert(context == &token);
  return &token;
}
static ax_status redraw(void* context) {
  assert(context == &token && !module_live && loaded == unloaded);
  ++redrawn;
  return AX_OK;
}
static ax_u32 wait_key(ax_u32 timeout) {
  (void)timeout;
  assert(0);
  return AX_KEY_NONE;
}
int main(void) {
  for (scenario = 0; scenario != 10; ++scenario) {
    view = (struct cas_view){0};
    assert(!definitions.data);
    persistence_state.generation = steps = saves = module_live = loaded = unloaded = redrawn = 0;
    home_text = NULL;
    checkpoint_allocations = checkpoint_releases = 0;
    checkpoint_retained = NULL;
    test_api = (struct ax_api){.context = &token,
                               .mem_alloc = checkpoint_allocate,
                               .mem_free = checkpoint_release,
                               .capabilities = scenario == 2 ? 0 : AX_CAP_HOME_INPUT,
                               .managed_surface = surface,
                               .managed_redraw = redraw,
                               .key_wait = wait_key};
    int result = application_main();
    assert(!checkpoint.data && !view.math_checkpoint && !expression.data && !definitions.data &&
           !view.expression && !definitions.data);
    if (scenario == 8 || scenario == 9) {
      assert(result == AX_E_RESOURCE && steps == (scenario == 9 ? 1u : 0u) &&
             loaded == (scenario == 9 ? 2u : 1u) && unloaded == loaded &&
             redrawn == (scenario == 9 ? 1u : 0u) && !home_text && !saves && !checkpoint_live);
      continue;
    }
    if (scenario == 7) {
      assert(checkpoint_retained && checkpoint_live == 1);
      free(checkpoint_retained); /* Core's final scope cleanup, never the supervisor retry. */
      --checkpoint_live;
      assert(result == AX_E_RESOURCE && steps == 1 && loaded == 2 && unloaded == 2 &&
             redrawn == 1 && !home_text && !saves && checkpoint_releases == 4);
      continue;
    }
    assert(!checkpoint_live);
    if (scenario == 5) {
      assert(result == AX_E_RESOURCE && !steps && !loaded && !unloaded && !redrawn && !home_text &&
             !saves && checkpoint_allocations == 1);
      continue;
    }
    if (scenario == 6) {
      assert(result == AX_E_RESOURCE && steps == 1 && loaded == 3 && unloaded == 3 &&
             redrawn == 1 && !home_text && !saves && checkpoint_allocations == 10);
      continue;
    }
    if (scenario == 4) {
      assert(result == AX_E_RESOURCE && steps == 1 && loaded == 3 && unloaded == loaded &&
             redrawn == 1 && !home_text && !saves);
      continue; /* No UI phase, save or Home callback follows retained Core ownership. */
    }
    assert(result == 0);
    assert(steps == 3 && loaded == (scenario ? 5u : 7u) && unloaded == loaded && redrawn == 1);
    assert(scenario ? !home_text : home_text == view.answer);
    assert(saves == (scenario ? 0u : 2u));
  }
  return 0;
}
