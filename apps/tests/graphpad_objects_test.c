#include "../src/graphpad.c"
#include <assert.h>
#include <string.h>

static ax_u32 length = 3, calls, pass, observed[WIDTH];
static ax_status query_error, inspect_error;
static ax_u32 lazy, complex_value, fail_at, huge_exponents, zero_values;
static struct ax_decimal values[3] = {{.sign = -1, .exponent = 0, .digits = {1}},
                                      {.sign = -1, .exponent = -1, .digits = {5}},
                                      {.sign = 0, .exponent = 0, .digits = {0}}};
static ax_status inspect_list(void* context, const struct ax_object_path* path,
                              struct ax_object_info* output) {
  assert(context == values && path->root == AX_OBJECT_ROOT_LIST + 1 && !path->depth);
  *output = (struct ax_object_info){
      sizeof(*output), AX_OBJECT_LIST, lazy ? AX_OBJECT_LAZY : AX_OBJECT_READY, length, 0, 0};
  return inspect_error;
}
static ax_status read_number(void* context, const struct ax_object_path* path,
                             struct ax_object_number* output) {
  assert(context == values && path->root == AX_OBJECT_ROOT_LIST + 1 && path->depth == 1 &&
         path->indices);
  ax_u32 index = *path->indices;
  assert(index < length);
  if (++calls == fail_at)
    return AX_E_IO;
  ax_u32 count = length < WIDTH ? length : WIDTH;
  if (calls == count + 1)
    pass = 1;
  ax_u32 at = (calls - 1) % count;
  if (!pass)
    observed[at] = index;
  else
    assert(observed[at] == index);
  *output = (struct ax_object_number){.size = sizeof(*output), .kind = AX_VALUE_REAL};
  if (zero_values)
    return AX_OK;
  output->real = values[index % 3];
  if (huge_exponents && output->real.sign)
    output->real.exponent += 499;
  if (complex_value)
    output->imaginary.sign = 1;
  return AX_OK;
}
static const struct ax_objects_api table = {
    .size = sizeof(table), .inspect = inspect_list, .number = read_number};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* output) {
  assert(!context && id == AX_SERVICE_ORIGINAL_OBJECTS && version == AX_OBJECTS_VERSION);
  if (query_error)
    return query_error;
  *output = (struct ax_service){sizeof(*output), id,     version, AX_SERVICE_UI_THREAD,
                                sizeof(table),   &table, values};
  return AX_OK;
}
static void reset(struct state* state) {
  *state = (struct state){0};
  state->page.bits[10] = 0x5a;
  state->page.x = 11;
  state->page.y = 12;
  state->mode = 1;
  calls = pass = fail_at = query_error = inspect_error = lazy = complex_value = huge_exponents =
      zero_values = 0;
  length = 3;
}
int main(void) {
  const struct ax_api api = {.size = sizeof(api), .minor = 8, .query_service = query};
  struct state state, before;
  reset(&state);
  before = state;
  assert(plot_original_list(&api, &state) == AX_OK && state.notice == 1 && state.dirty &&
         state.can_undo && !state.mode);
  assert(!memcmp(state.undo, before.page.bits, PIXELS));
  assert(pixel(&state.page, 0, 47) && pixel(&state.page, 59, 24) && pixel(&state.page, 119, 0));
  assert(state.page.x == 11 && state.page.y == 12 && calls == 6);
  reset(&state);
  huge_exponents = 1;
  assert(plot_original_list(&api, &state) == AX_OK);
  assert(pixel(&state.page, 0, 47) && pixel(&state.page, 59, 24) && pixel(&state.page, 119, 0));
  reset(&state);
  zero_values = 1;
  assert(plot_original_list(&api, &state) == AX_OK);
  for (ax_u32 x = 0; x < WIDTH; ++x)
    assert(pixel(&state.page, x, 24));
  reset(&state);
  length = 1;
  assert(plot_original_list(&api, &state) == AX_OK && pixel(&state.page, 60, 24) && calls == 2);
  reset(&state);
  length = 999;
  assert(plot_original_list(&api, &state) == AX_OK && calls == 2 * WIDTH);
  assert(observed[0] == 0 && observed[WIDTH - 1] == 998);
  reset(&state);
  before = state;
  lazy = 1;
  inspect_error = AX_E_UNAVAILABLE;
  assert(plot_original_list(&api, &state) == AX_E_UNAVAILABLE && state.notice == 3 && !calls);
  assert(!memcmp(&state.page, &before.page, sizeof(state.page)) && !state.dirty && !state.can_undo);
  reset(&state);
  before = state;
  query_error = AX_E_UNAVAILABLE;
  assert(plot_original_list(&api, &state) == AX_E_UNAVAILABLE && state.notice == 2 && !calls);
  assert(!memcmp(&state.page, &before.page, sizeof(state.page)));
  reset(&state);
  before = state;
  complex_value = 1;
  assert(plot_original_list(&api, &state) == AX_E_TYPE && state.notice == 5);
  assert(!memcmp(&state.page, &before.page, sizeof(state.page)));
  reset(&state);
  before = state;
  fail_at = 5;
  assert(plot_original_list(&api, &state) == AX_E_IO && state.notice == 6);
  assert(!memcmp(&state.page, &before.page, sizeof(state.page)) && !state.can_undo);
  reset(&state);
  before = state;
  length = 0;
  assert(plot_original_list(&api, &state) == AX_E_RANGE && state.notice == 4);
  assert(!memcmp(&state.page, &before.page, sizeof(state.page)));
  struct ax_api older = api;
  older.minor = 7;
  assert(plot_original_list(&older, &state) == AX_E_UNAVAILABLE && state.notice == 2);
  return 0;
}
