/* SPDX-License-Identifier: MIT. Optional SDK drawing/editor demonstration. */
#include "aspex_display.h"
#include "aspex_graphics_service.h"
#include "aspex_sdk.h"
#include "aspex_text_service.h"
#include "aspex_unicode.h"
#include "ax_mathdoc.h"
#include "ax_mathui.h"
#include "ax_softgfx.h"
#include "ax_ui.h"
#include <string.h>

#define EDIT_NODES 16u
#define DOCUMENT_NODES 32u
static uint8_t pixels[32u * 127u], gradient[64u * 8u];
static struct axg_image canvas = {pixels, sizeof(pixels), 32, 256, 127, AXG_MONO1};
static struct axm_node nodes[EDIT_NODES];
/* Both views share one document painter and bounded layout workspace. */
static struct axd_box document_boxes[DOCUMENT_NODES];
static uint8_t document_workspace[DOCUMENT_NODES];
static char editor_source[128];
static struct axm_tree tree;
static struct axd_node document_nodes[DOCUMENT_NODES];
static struct axd_document document;
static uint16_t document_selection;
static unsigned page, document_page, document_mode, input_digit = 1;
static ax_u32 font_missing_count;
static const char* message = "";
static char selected_source[96];
static const char unicode_text[] = "Unicode: A\xe4\xb8\xad\xcf\x80";
static const char* const documents[] = {"((1/2,x^2),(sqrt(3),4))", "(x^2-1)/(x-1)",
                                        "sqrt((x+1)/(x+2))"};
static const char* const template_names[] = {"FRACTION", "POWER",    "ROOT",
                                             "MATRIX",   "INTEGRAL", "SUM"};
struct drawing {
  const struct ax_api* api;
  const struct ax_graphics_api* graphics;
  const struct ax_text_service* text;
  void *surface, *graphics_context, *text_context;
  struct axui controls;
};

static void label(int32_t x, int32_t y, const char* text) {
  (void)axg_text(&canvas, x, y, text, strlen(text), 255);
}
static void math_text(void* opaque, int32_t x, int32_t baseline, const char* text, size_t length) {
  (void)opaque;
  (void)axg_text(&canvas, x, baseline - 7, text, length, 255);
}
static void math_line(void* opaque, int32_t x, int32_t y, int32_t x2, int32_t y2) {
  (void)opaque;
  int32_t dx = x2 - x, dy = y2 - y;
  int32_t steps_x = dx < 0 ? -dx : dx, steps_y = dy < 0 ? -dy : dy;
  int32_t steps = steps_x > steps_y ? steps_x : steps_y;
  if (!steps) {
    (void)axg_pixel(&canvas, x, y, 255);
    return;
  }
  for (int32_t i = 0; i <= steps; ++i)
    (void)axg_pixel(&canvas, x + dx * i / steps, y + dy * i / steps, 255);
}
static int unicode_roundtrip(void) {
  ax_u16 units[32];
  char restored[sizeof(unicode_text)];
  ax_u32 count = 0, bytes = 0;
  return aspex_utf8_to_utf16(unicode_text, sizeof(unicode_text) - 1, units, 32, &count) == AX_OK &&
         aspex_utf16_to_utf8(units, count, restored, sizeof(restored), &bytes) == AX_OK &&
         bytes == sizeof(unicode_text) - 1 && !memcmp(unicode_text, restored, bytes);
}
static int set_template(void) {
  static const enum axm_kind kinds[] = {AXM_FRACTION, AXM_POWER,    AXM_ROOT,
                                        AXM_MATRIX2,  AXM_INTEGRAL, AXM_SUM};
  static const char* const fields[][4] = {{"1", "x+1", "", ""},   {"x", "2", "", ""},
                                          {"x+1", "", "", ""},    {"1", "2", "3", "4"},
                                          {"x^2", "0", "1", "x"}, {"n", "1", "9", "n"}};
  if (axm_init(&tree, nodes, EDIT_NODES) || axm_wrap(&tree, kinds[page]))
    return 0;
  for (unsigned i = 0; i < 4; ++i) {
    uint16_t child = nodes[tree.root].child[i];
    if (child == AXM_NONE)
      continue;
    if (axm_select(&tree, child, 0))
      return 0;
    for (const char* text = fields[page][i]; *text; ++text)
      if (axm_insert(&tree, *text))
        return 0;
  }
  return axm_select(&tree, nodes[tree.root].child[0], 0) == AXM_OK;
}
static int set_document(void) {
  const char* source = documents[document_page];
  if (axd_parse(&document, source, strlen(source), document_nodes, DOCUMENT_NODES))
    return 0;
  document_selection = document.root;
  return 1;
}
/* This small example's six templates are shallow. Retain their editable
 * fields, and describe them to the same source-span painter used by results.
 * No duplicate renderer or CAS exporter is linked into the demonstration. */
static void attach(uint16_t parent, uint16_t child) {
  struct axd_node* p = &document_nodes[parent];
  if (p->first == AXD_NONE)
    p->first = child;
  else {
    uint16_t tail = p->first;
    while (document_nodes[tail].next != AXD_NONE)
      tail = document_nodes[tail].next;
    document_nodes[tail].next = child;
  }
  document_nodes[child].parent = parent;
  ++p->count;
}
static int editor_document(void) {
  if (tree.used > 5 || tree.root >= tree.used)
    return 0;
  unsigned length = 0;
  for (uint16_t i = 0; i < tree.used; ++i) {
    size_t bytes = strlen(nodes[i].text);
    if (i != tree.root && nodes[i].kind != AXM_TEXT)
      return 0;
    if (length + (bytes ? bytes : 1) > sizeof(editor_source))
      return 0;
    uint16_t begin = (uint16_t)length;
    if (bytes) {
      for (size_t j = 0; j < bytes; ++j)
        editor_source[length + j] = nodes[i].text[j];
      length += (unsigned)bytes;
    } else
      editor_source[length++] = '_';
    document_nodes[i] = (struct axd_node){.kind = AXD_TEXT,
                                          .parent = AXD_NONE,
                                          .first = AXD_NONE,
                                          .next = AXD_NONE,
                                          .begin = begin,
                                          .end = (uint16_t)length};
  }
  document = (struct axd_document){editor_source,  document_nodes, (uint16_t)length,
                                   DOCUMENT_NODES, tree.used,      tree.root};
  struct axd_node* root = &document_nodes[tree.root];
  enum axm_kind kind = nodes[tree.root].kind;
  if (kind == AXM_TEXT)
    return 1;
  if (kind != AXM_FRACTION && kind != AXM_POWER && kind != AXM_ROOT && kind != AXM_MATRIX2 &&
      kind != AXM_INTEGRAL && kind != AXM_SUM)
    return 0;
  root->begin = 0;
  root->end = (uint16_t)length;
  if (kind == AXM_MATRIX2) {
    root->kind = AXD_MATRIX;
    root->rows = root->columns = 2;
    for (unsigned row = 0; row < 2; ++row) {
      uint16_t id = document.used++;
      document_nodes[id] = (struct axd_node){.kind = AXD_MATRIX_ROW,
                                             .parent = AXD_NONE,
                                             .first = AXD_NONE,
                                             .next = AXD_NONE,
                                             .end = (uint16_t)length,
                                             .rows = 1,
                                             .columns = 2};
      attach(tree.root, id);
      attach(id, nodes[tree.root].child[row * 2]);
      attach(id, nodes[tree.root].child[row * 2 + 1]);
    }
  } else if (kind == AXM_SUM || kind == AXM_INTEGRAL) {
    root->kind = kind == AXM_SUM ? AXD_SUM : AXD_INTEGRAL;
    uint16_t name = document.used++;
    document_nodes[name] = document_nodes[nodes[tree.root].child[0]];
    attach(tree.root, name); /* Hidden function-name span required by AXD. */
    const unsigned order[] = {0, 3, 1, 2};
    for (unsigned i = 0; i < 4; ++i)
      attach(tree.root, nodes[tree.root].child[order[i]]);
  } else {
    root->kind = kind == AXM_FRACTION ? AXD_FRACTION : kind == AXM_POWER ? AXD_POWER : AXD_ROOT;
    for (unsigned i = 0; i < (kind == AXM_ROOT ? 1u : 2u); ++i)
      attach(tree.root, nodes[tree.root].child[i]);
  }
  return 1;
}
static int move_field(enum axm_direction direction) {
  size_t length = strlen(nodes[tree.selected].text);
  if (direction == AXM_LEFT && tree.cursor)
    return axm_select(&tree, tree.selected, tree.cursor - 1);
  if (direction == AXM_RIGHT && tree.cursor < length)
    return axm_select(&tree, tree.selected, tree.cursor + 1);
  uint16_t target = tree.selected;
  int32_t x, y, score = INT32_MAX;
  if (axd_position(&document, document_boxes, tree.selected, &x, &y))
    return AXM_INVALID;
  x += document_boxes[tree.selected].width / 2;
  for (unsigned i = 0; i < 4; ++i) {
    uint16_t child = nodes[tree.root].child[i];
    if (child == AXM_NONE)
      break;
    if (direction == AXM_LEFT || direction == AXM_RIGHT) {
      if (child == tree.selected) {
        unsigned next = direction == AXM_LEFT ? i ? i - 1 : i : i < 3 ? i + 1 : i;
        if (nodes[tree.root].child[next] != AXM_NONE)
          target = nodes[tree.root].child[next];
        break;
      }
    } else {
      int32_t xx, yy;
      if (axd_position(&document, document_boxes, child, &xx, &yy))
        return AXM_INVALID;
      int32_t dx = xx + document_boxes[child].width / 2 - x, dy = yy - y;
      if ((direction == AXM_UP && dy >= 0) || (direction == AXM_DOWN && dy <= 0))
        continue;
      int32_t distance = (dx < 0 ? -dx : dx) + 4 * (dy < 0 ? -dy : dy);
      if (distance < score) {
        score = distance;
        target = child;
      }
    }
  }
  if (target == tree.selected)
    return AXM_OK;
  length = strlen(nodes[target].text);
  size_t cursor = direction == AXM_LEFT ? length : direction == AXM_RIGHT ? 0 : tree.cursor;
  return axm_select(&tree, target, cursor > length ? length : cursor);
}
static ax_status service(const struct ax_api* api, ax_u32 id, ax_u32 bytes,
                         struct ax_service* result) {
  *result = (struct ax_service){.size = sizeof(*result)};
  ax_status status = aspex_query_service(api, id, 1, result);
  if (status)
    return status;
  if (result->size < sizeof(*result) || result->id != id || result->version != 1 ||
      !(result->flags & AX_SERVICE_UI_THREAD) ||
      (result->flags & ~(AX_SERVICE_UI_THREAD | AX_SERVICE_EXPERIMENTAL)) ||
      result->table_bytes < bytes || !result->table || !result->context)
    return AX_E_ABI;
  return AX_OK;
}
static ax_status setup_services(struct drawing* drawing) {
  struct ax_service found;
  ax_status status = service(drawing->api, AX_SERVICE_GRAPHICS, sizeof(*drawing->graphics), &found);
  if (status != AX_OK && status != AX_E_UNAVAILABLE)
    return status;
  if (!status) {
    drawing->graphics = found.table;
    drawing->graphics_context = found.context;
    const struct ax_graphics_api* graphics = drawing->graphics;
    if (graphics->size < sizeof(*graphics) || graphics->version != AX_GRAPHICS_VERSION ||
        !graphics->describe || !graphics->submit)
      return AX_E_ABI;
    struct ax_graphics_info info = {.size = sizeof(info)};
    status = graphics->describe(found.context, &info);
    if (status)
      return status;
    if (info.width != 256 || info.height != 127 ||
        (info.source_formats & (AX_GRAPHICS_FORMAT_MONO1 | AX_GRAPHICS_FORMAT_GRAY8)) !=
            (AX_GRAPHICS_FORMAT_MONO1 | AX_GRAPHICS_FORMAT_GRAY8))
      return AX_E_UNAVAILABLE;
  }
  status = service(drawing->api, AX_SERVICE_TEXT, sizeof(*drawing->text), &found);
  if (status != AX_OK && status != AX_E_UNAVAILABLE)
    return status;
  if (!status) {
    drawing->text = found.table;
    drawing->text_context = found.context;
    const struct ax_text_service* text = drawing->text;
    if (text->size < sizeof(*text) || text->version != AX_TEXT_VERSION || !text->font_info ||
        !text->draw)
      return AX_E_ABI;
    struct ax_text_font_info info = {.size = sizeof(info)};
    status = text->font_info(found.context, AX_TEXT_FONT_SMALL, &info);
    if (status)
      return status;
    if (!info.line_height || info.line_height > 16)
      return AX_E_UNAVAILABLE;
  }
  return AX_OK;
}
static ax_status submit(struct drawing* drawing) {
  const struct ax_api* api = drawing->api;
  if (drawing->graphics) {
    struct ax_graphics_blit request = {
        .size = sizeof(request),
        .image = {pixels, sizeof(pixels), 32, 256, 127, AX_GRAPHICS_MONO1_MSB},
        .source = {0, 0, 256, 127}};
    ax_status status = drawing->graphics->submit(drawing->graphics_context, &request);
    if (status)
      return status;
    request.image =
        (struct ax_graphics_image){gradient, sizeof(gradient), 64, 64, 8, AX_GRAPHICS_GRAY8};
    request.source = (struct ax_graphics_rectangle){0, 0, 64, 8};
    request.destination_x = 4;
    request.destination_y = 32;
    status = drawing->graphics->submit(drawing->graphics_context, &request);
    if (status)
      return status;
  } else {
    for (ax_i32 y = 0; y < 127; ++y)
      for (ax_i32 x = 0; x < 256;) {
        ax_i32 begin = x;
        ax_u32 shade = (pixels[y * 32 + x / 8] & (0x80u >> (x & 7))) ? 7 : 0;
        do {
          ++x;
        } while (x < 256 && ((pixels[y * 32 + x / 8] & (0x80u >> (x & 7))) ? 7u : 0u) == shade);
        api->line(drawing->surface, begin, y, x - 1, y, shade);
      }
  }
  if (drawing->text) {
    struct ax_text_style style = {sizeof(style), AX_TEXT_FONT_SMALL, 7, AX_TEXT_MISSING_QUESTION,
                                  0};
    struct ax_text_rect rect = {sizeof(rect), 4, 14, 248, 16};
    struct ax_text_metrics metrics = {.size = sizeof(metrics)};
    ax_status status = drawing->text->draw(drawing->text_context, unicode_text,
                                           sizeof(unicode_text) - 1, &style, &rect, &metrics);
    if (status)
      return status;
    font_missing_count = metrics.missing_count;
  }
  axui_header(&drawing->controls,
              axui_label(&drawing->controls, document_mode ? "Math results" : "Math editor",
                         document_mode ? "数学结果" : "数学编辑"));
  const char* keys[6];
  const char* const edit_en[6] = {"Next", "Result", "Digit", "Type", "Delete", "Exit"};
  const char* const edit_zh[6] = {"下项", "结果", "数字", "输入", "删除", "退出"};
  const char* const result_en[6] = {"Next", "Edit", "Reuse", "", "All", "Exit"};
  const char* const result_zh[6] = {"下项", "编辑", "复用", "", "整体", "退出"};
  for (unsigned i = 0; i < 6; ++i)
    keys[i] = axui_label(&drawing->controls, document_mode ? result_en[i] : edit_en[i],
                         document_mode ? result_zh[i] : edit_zh[i]);
  axui_softkeys(&drawing->controls, keys);
  if (drawing->controls.status)
    return drawing->controls.status;
  ax_status status = aspex_display_present(api);
  return status == AX_E_UNAVAILABLE ? AX_OK : status;
}
static ax_status draw(struct drawing* drawing) {
  (void)axg_fill(&canvas, (struct axg_rect){0, 0, 256, 127}, 0);
  if (!drawing->text)
    label(4, 17, "Unicode round trip OK; font unavailable");
  label(78, 32, document_mode ? "RESULT" : template_names[page]);
  if (font_missing_count)
    label(166, 32, "FONT SUB");
  selected_source[0] = 0;
  if (document_mode) {
    uint16_t retained = document_selection;
    if (!set_document())
      return AX_E_TYPE;
    document_selection = retained < document.used ? retained : document.root;
  } else if (!editor_document())
    return AX_E_TYPE;
  if (axd_layout(&document, document_boxes, DOCUMENT_NODES, document_workspace,
                 sizeof(document_workspace)))
    return AX_E_TYPE;
  const struct axd_box* box = &document_boxes[document.root];
  int32_t width = box->width, ascent = box->ascent, descent = box->descent;
  if (width <= 240 && ascent + descent <= 46) {
    int32_t x = (256 - width) / 2, baseline = 44 + (48 - ascent - descent) / 2 + ascent;
    const struct axd_painter painter = {drawing, math_text, math_line};
    if (axd_render_ex(&document, document_boxes, x, baseline, &painter, document_workspace,
                      sizeof(document_workspace)))
      return AX_E_TYPE;
    if (document_mode) {
      int32_t sx, sy;
      if (axd_position(&document, document_boxes, document_selection, &sx, &sy))
        return AX_E_TYPE;
      const struct axd_box* selected = &document_boxes[document_selection];
      math_line(NULL, x + sx, baseline + sy + selected->descent + 2, x + sx + selected->width,
                baseline + sy + selected->descent + 2);
      if (axd_extract(&document, document_selection, selected_source, sizeof(selected_source)))
        return AX_E_TYPE;
    } else {
      int32_t sx, sy;
      if (axd_position(&document, document_boxes, tree.selected, &sx, &sy))
        return AX_E_TYPE;
      sx += x + (int32_t)tree.cursor * 6;
      sy += baseline;
      math_line(NULL, sx, sy - 7, sx, sy + 2);
      /* This graphics demonstration reads the selected field; a CAS dialect
       * exporter is not part of its executable dependency closure. */
      if (tree.selected >= tree.used)
        return AX_E_TYPE;
      size_t bytes = strlen(nodes[tree.selected].text);
      if (bytes >= sizeof(selected_source))
        return AX_E_TYPE;
      for (size_t i = 0; i <= bytes; ++i)
        selected_source[i] = nodes[tree.selected].text[i];
    }
  } else {
    label(4, 63, "Layout exceeds view; F5 deletes");
  }
  label(4, 95, *message ? message : selected_source);
  label(4, 106,
        document_mode ? "ARROWS: PARENT CHILD PREVIOUS NEXT" : "ARROWS FIELD / F3 SELECT DIGIT:");
  if (!document_mode) {
    char digit = (char)('0' + input_digit);
    (void)axg_text(&canvas, 190, 106, &digit, 1, 255);
  }
  return submit(drawing);
}
static int action(ax_u32 key) {
  message = "";
  if (key == AX_KEY_F2) {
    document_mode = !document_mode;
  } else if (key == AX_KEY_F1) {
    if (document_mode) {
      document_page = (document_page + 1) % 3;
      return set_document();
    }
    page = (page + 1) % 6;
    return set_template();
  } else if (document_mode) {
    if (key == AX_KEY_F3) {
      if (axd_extract(&document, document_selection, selected_source, 32)) {
        message = "Select a shorter span for this field";
      } else {
        if (axm_init(&tree, nodes, EDIT_NODES))
          return 0;
        for (const char* text = selected_source; *text; ++text)
          if (axm_insert(&tree, *text))
            return 0;
        document_mode = 0;
      }
    } else if (key == AX_KEY_F5) {
      document_selection = document.root;
    } else if (key == AX_KEY_UP || key == AX_KEY_DOWN || key == AX_KEY_LEFT ||
               key == AX_KEY_RIGHT) {
      enum axd_move direction = key == AX_KEY_UP     ? AXD_PARENT
                                : key == AX_KEY_DOWN ? AXD_FIRST_CHILD
                                : key == AX_KEY_LEFT ? AXD_PREVIOUS
                                                     : AXD_NEXT;
      document_selection = axd_navigate(&document, document_selection, direction);
    }
  } else {
    int status = AXM_OK;
    if (key == AX_KEY_F3)
      input_digit = (input_digit + 1) % 10;
    else if (key == AX_KEY_F4)
      status = axm_insert(&tree, (char)('0' + input_digit));
    else if (key == AX_KEY_F5)
      status = axm_backspace(&tree);
    else if (key == AX_KEY_UP || key == AX_KEY_DOWN || key == AX_KEY_LEFT || key == AX_KEY_RIGHT) {
      enum axm_direction direction = key == AX_KEY_UP     ? AXM_UP
                                     : key == AX_KEY_DOWN ? AXM_DOWN
                                     : key == AX_KEY_LEFT ? AXM_LEFT
                                                          : AXM_RIGHT;
      status = move_field(direction);
    }
    if (status)
      message = "Editor capacity reached; F5 deletes";
  }
  return 1;
}
int main(void) {
  const struct ax_api* api = aspex_api();
  struct drawing drawing = {.api = api, .surface = api->managed_surface(api->context)};
  int result = 0;
  if (!drawing.surface || axui_init(&drawing.controls, api, drawing.surface))
    return 1;
  if (!unicode_roundtrip() || !set_template() || !set_document() || setup_services(&drawing)) {
    result = 2;
  } else {
    for (unsigned y = 0; y < 8; ++y)
      for (unsigned x = 0; x < 64; ++x)
        gradient[y * 64 + x] = (uint8_t)(x * 255u / 63u);
    for (;;) {
      if (draw(&drawing)) {
        result = 3;
        break;
      }
      ax_u32 key;
      do {
        key = api->key_wait(100);
      } while (key == AX_KEY_NONE || key == AX_KEY_INTERNAL);
      if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
        break;
      if (!action(key)) {
        result = 4;
        break;
      }
    }
  }
  if (api->managed_redraw(api->context) != AX_OK && !result)
    result = 5;
  return result;
}
