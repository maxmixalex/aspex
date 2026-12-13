/* SPDX-License-Identifier: GPL-2.0-or-later
 * Eigenmath-derived companion, not the Prizm port by gbl08ma.
 * Uses only public Aspex API; software1-bit buffer is owned by this app. */
#include "phase.h"
#include "format.h"
#include "home.h"
#ifdef AX_API_V1_8_BYTES
#include "aspex_display.h"
#endif
#include "ax_mathui.h"
#include "ax_mathdoc.h"
#include "ax_mathedit.h"
#include "history.h"
#include "ax_softgfx.h"
#include "ax_ui.h"
#include "objects.h"
#include "notebook.h"
#include <string.h>

/* Verified Rev19148 physical events; ALPHA translation takes precedence. */
#define KEY_DELETE 20u
#define KEY_SQUARE 26u
#define KEY_ALPHA 36u
#define KEY_SHIFT 41u
#define KEY_ENTER 50u
#define KEY_NEGATIVE 49u
#define INPUT_ALPHA 1u
#define INPUT_LOCK 2u
#define INPUT_UPPER 4u

static unsigned char pixels[32u * 127u];
static unsigned char previous_pixels[32u * 127u];
static int previous_valid;
static int previous_input_height;
static struct axg_image canvas = {pixels, sizeof(pixels), 32, 256, 127, AXG_MONO1};
static const char characters[] = "0123456789+-*/^(),.=<>![] "
                                 "xyzabcdefghijklmnopqrstuvwABCDEFGHIJKLMNOPQRSTUVWXYZ";
static const char* functions[] = {
    "factor(",    "expand(", "simplify(", "d(",       "integral(", "defint(",  "roots(",
    "nroots(",    "inv(",    "det(",      "inner(",   "float(",    "sin(",     "cos(",
    "sqrt(",      "sum(",    "clear",     "tan(",     "log(",      "log10(",   "exp(",
    "arcsin(",    "arccos(", "arctan(",   "product(", "limit(",    "solve(",   "nsolve(",
    "transpose(", "abs(",    "conj(",     "real(",    "imag(",     "length(",  "item(",
    "append(",    "concat(", "dsolve(",   "invg(",    "eigenval(", "eigenvec("};
static const unsigned char function_arguments[] = {1, 1, 1, 2, 2, 4, 2, 2, 1, 1, 2, 1, 1, 1,
                                                   1, 4, 0, 1, 1, 1, 1, 1, 1, 1, 4, 4, 2, 4,
                                                   1, 1, 1, 1, 1, 1, 2, 2, 2, 4, 1, 1, 1};
static const struct ax_api* api;
static void* surface;
static struct cas_view* view;
static char* active_session;
static struct cas_notebook notebook;
static int display_failed;
static struct axui chrome;
static unsigned tools_open, tool_choice, calculating;
static unsigned workspace_open, workspace_choice;
static unsigned home_open;
static unsigned objects_open, object_choice;
static unsigned variables_open, variable_choice, variable_delete;
/* Borrowed for this UI call only. The supervisor releases the one temporary
 * source after return, before any ordinary evaluation or save. */
static const char* binding_source;
static unsigned binding_ready;
static struct cas_object_provider original_objects;
/* Rebuilt for each result frame; no preference or borrowed pointer survives. */
static unsigned result_pages, result_can_2d, history_preview_ready;
/* Both input and output use the application-owned optional math model.
 * No borrowed result pointers or layout state survive an overlay return. */
static struct axme_editor editor, document;
static unsigned editor_ready, document_ready, editor_release_failed, shift_pending;
#define math_tree editor.tree
static int natural_from_expression(void);
static const enum axm_kind math_kinds[] = {
    AXM_FRACTION,   AXM_POWER,    AXM_ROOT,      AXM_MATRIX2,
    AXM_INTEGRAL,   AXM_SUM,      AXM_ROW,       AXM_NTH_ROOT,
    AXM_ABS,        AXM_GROUP,    AXM_SUBSCRIPT, AXM_INDEFINITE_INTEGRAL,
    AXM_DERIVATIVE, AXM_PRODUCT,  AXM_LIMIT,     AXM_VECTOR,
    AXM_LIST,       AXM_EQUATION, AXM_SYSTEM,    AXM_COMPLEX,
    AXM_CONSTANT,   AXM_CONSTANT, AXM_CONSTANT,  AXM_CONSTANT};
static const char* math_names[] = {"Fraction",
                                   "Power",
                                   "Square root",
                                   "2x2 matrix",
                                   "Definite integral",
                                   "Sum",
                                   "Next field",
                                   "Nth root",
                                   "Absolute value",
                                   "Brackets",
                                   "Subscript",
                                   "Integral",
                                   "Derivative",
                                   "Product",
                                   "Limit",
                                   "Vector",
                                   "List",
                                   "Equation",
                                   "System of equations",
                                   "Complex number",
                                   "Pi",
                                   "Euler constant",
                                   "Imaginary unit",
                                   "Infinity"};
static const char* math_names_zh[] = {
    "分式",   "乘方", "平方根", "二阶矩阵", "定积分", "求和",     "下一项",   "高次根式",
    "绝对值", "括号", "下标",   "不定积分", "微分",   "连乘",     "极限",     "向量",
    "列表",   "方程", "方程组", "复数",     "圆周率", "自然常数", "虚数单位", "无穷大"};
static const char* mode_names[] = {"Calculate",        "Functions",  "Use result", "Templates",
                                   "History",          "Edit input", "Matrix",     "Variables",
                                   "Original objects", "Input style"};
static const char* mode_names_zh[] = {"计算",     "函数", "使用结果", "数学模板", "历史",
                                      "编辑输入", "矩阵", "变量",     "原厂变量", "切换输入方式"};
#define TOOL_COUNT (sizeof(mode_names) / sizeof(mode_names[0]))
static const char* function_names[] = {"Factor",
                                       "Expand",
                                       "Simplify",
                                       "Derivative",
                                       "Integral",
                                       "Definite integral",
                                       "Roots",
                                       "Numeric roots",
                                       "Inverse",
                                       "Determinant",
                                       "Inner product",
                                       "Decimal",
                                       "Sine",
                                       "Cosine",
                                       "Square root",
                                       "Sum",
                                       "Clear variables",
                                       "Tangent",
                                       "Natural logarithm",
                                       "Base 10 logarithm",
                                       "Exponential",
                                       "Inverse sine",
                                       "Inverse cosine",
                                       "Inverse tangent",
                                       "Product",
                                       "Limit",
                                       "Solve equation / system",
                                       "Bounded numeric root",
                                       "Transpose",
                                       "Absolute value",
                                       "Conjugate",
                                       "Real part",
                                       "Imaginary part",
                                       "List length",
                                       "List item",
                                       "Append to list",
                                       "Join lists",
                                       "Linear ODE",
                                       "Gaussian inverse",
                                       "Symmetric eigenvalues",
                                       "Symmetric eigenvectors"};
static const char* function_names_zh[] = {"因式分解",
                                          "展开",
                                          "化简",
                                          "求导",
                                          "积分",
                                          "定积分",
                                          "求根",
                                          "数值求根",
                                          "逆矩阵",
                                          "行列式",
                                          "内积",
                                          "小数",
                                          "正弦",
                                          "余弦",
                                          "平方根",
                                          "求和",
                                          "清除变量",
                                          "正切",
                                          "自然对数",
                                          "常用对数",
                                          "指数",
                                          "反正弦",
                                          "反余弦",
                                          "反正切",
                                          "连乘",
                                          "极限",
                                          "求解方程与方程组",
                                          "区间数值求根",
                                          "转置",
                                          "绝对值",
                                          "共轭",
                                          "实部",
                                          "虚部",
                                          "列表长度",
                                          "列表元素",
                                          "追加到列表",
                                          "合并列表",
                                          "一阶线性微分方程",
                                          "高斯求逆",
                                          "对称矩阵特征值",
                                          "对称矩阵特征向量"};
/* Category entries refer to stable function IDs, not text substitutions. */
static const unsigned char function_groups[][8] = {
    {7, 0, 1, 2, 26, 27, 6, 7}, {7, 3, 4, 5, 15, 24, 25, 37},  {6, 12, 13, 17, 21, 22, 23},
    {5, 14, 18, 19, 20, 11},    {7, 8, 9, 10, 28, 38, 39, 40}, {4, 29, 30, 31, 32},
    {4, 33, 34, 35, 36}};
static const char* category_names[] = {
    "Algebra",  "Calculus",        "Trigonometry", "Powers and logs",
    "Matrices", "Complex numbers", "Lists"};
static const char* category_names_zh[] = {"代数", "微积分", "三角函数", "幂与对数",
                                          "矩阵", "复数",   "列表"};
#define FUNCTION_GROUP_COUNT (sizeof(function_groups) / sizeof(function_groups[0]))
static unsigned function_group(void) {
  for (unsigned g = 0; g < FUNCTION_GROUP_COUNT; ++g)
    for (unsigned i = 1; i <= function_groups[g][0]; ++i)
      if (function_groups[g][i] == view->selected)
        return g;
  return 0;
}
static void function_move(ax_u32 key) {
  unsigned g = function_group(), i = 1, count = function_groups[g][0];
  while (i < count && function_groups[g][i] != view->selected)
    ++i;
  if (key == AX_KEY_LEFT || key == AX_KEY_RIGHT) {
    g = (g + (key == AX_KEY_RIGHT ? 1u : FUNCTION_GROUP_COUNT - 1u)) % FUNCTION_GROUP_COUNT;
    i = 1;
  } else
    i = (i - 1u + (key == AX_KEY_DOWN ? 1u : count - 1u)) % count + 1u;
  view->selected = function_groups[g][i];
}
enum { INPUT_TOP = 12 };
static int input_height(void) {
  return view->natural || view->function_mode == 5 ? 38 : 24;
}
static int result_top(void) {
  return INPUT_TOP + input_height() + 1;
}
static int result_height(void) {
  return (view->natural ? 114 : 102) - result_top();
}
static const char* label(const char* english, const char* chinese) {
  return axui_label(&chrome, english, chinese);
}
static void message(const char* english, const char* chinese) {
  eigen_snprintf(view->message, sizeof(view->message), "%s", label(english, chinese));
}
static void load_notebook(void) {
  view->notebook_available = 0;
  if (!active_session)
    return;
  ax_status status = cas_notebook_load(&notebook, api);
  if (status == AX_E_NOT_FOUND && view->notebook_pending)
    status = cas_notebook_open(&notebook, api);
  if (!status && view->notebook_pending) {
    status = cas_notebook_append(&notebook, view, active_session);
    if (!status)
      status = cas_notebook_save(&notebook);
    if (!status)
      view->notebook_pending = 0;
  }
  if (!status)
    status = cas_notebook_history(&notebook, &view->command_history);
  if (status && view->notebook_pending)
    eigen_snprintf(view->message, sizeof(view->message), "Result ready; history unavailable (%d)",
                   status);
  view->notebook_available = !status && notebook.count != 0;
  if (view->function_mode == 4 && view->selected >= view->command_history.count)
    view->selected = view->command_history.count ? view->command_history.count - 1u : 0;
}
static void recall_notebook(unsigned restore_variables) {
  unsigned natural = view->natural;
  ax_status status =
      cas_notebook_recall_at(&notebook, view->selected, view, active_session, restore_variables);
  if (status) {
    message("Saved calculation unavailable", "保存的计算不可用");
    return;
  }
  view->cursor = strlen(view->expression);
  view->natural = view->replace_end = view->function_mode = view->selected = view->answer_page = 0;
  view->result_text = 0;
  view->result_valid = 1;
  view->answer_is_ans = restore_variables;
  view->error_active = 0;
  view->error_offset = UINT32_MAX;
  view->input_selection = view->result_selection = UINT16_MAX;
  if (natural)
    natural_from_expression();
  if (restore_variables)
    message("Calculation and variables restored", "已恢复计算与变量");
  else
    message("Input and complete result recalled", "已调出完整算式与结果");
}
static void chrome_text(int x, int y, unsigned width, const char* value, unsigned shade) {
  axui_text(&chrome, x, y + (12 - (int)chrome.line_height) / 2, width, value, shade);
}
struct math_target {
  struct axg_image* image;
  unsigned scale;
};
static void math_text(void* ctx, int32_t x, int32_t y, const char* s, size_t n) {
  struct math_target* target = ctx;
  if (target->scale == 1) {
    axg_text(target->image, x, y - 7, s, n, 255);
    return;
  }
  for (size_t i = 0; i < n; ++i) {
    unsigned char bits[7] = {0};
    struct axg_image glyph = {bits, sizeof(bits), 1, 8, 7, AXG_MONO1};
    axg_text(&glyph, 0, 0, s + i, 1, 255);
    for (int row = 0; row < 7; ++row)
      for (int col = 0; col < 5; ++col)
        if (bits[row] & (0x80u >> col))
          axg_fill(target->image,
                   (struct axg_rect){(x + (int)i * 6 + col) * 2, (y - 7 + row) * 2, 2, 2}, 255);
  }
}
static void math_line(void* ctx, int32_t x, int32_t y, int32_t x2, int32_t y2) {
  struct math_target* target = ctx;
  int32_t dx = x2 > x ? x2 - x : x - x2, sx = x < x2 ? 1 : -1, dy = y2 > y ? y - y2 : y2 - y,
          sy = y < y2 ? 1 : -1, error = dx + dy;
  for (;;) {
    axg_fill(target->image,
             (struct axg_rect){x * (int)target->scale, y * (int)target->scale, target->scale,
                               target->scale},
             255);
    if (x == x2 && y == y2)
      break;
    int32_t e = 2 * error;
    if (e >= dy) {
      error += dy;
      x += sx;
    }
    if (e <= dx) {
      error += dx;
      y += sy;
    }
  }
}
static void* editor_allocate(void* context, size_t bytes) {
  const struct ax_api* owner = context;
  return bytes <= UINT32_MAX && owner->mem_alloc && owner->mem_free
             ? owner->mem_alloc(owner->context, (ax_u32)bytes)
             : NULL;
}
static void editor_release(void* context, void* pointer) {
  const struct ax_api* owner = context;
  if (!pointer)
    return;
  ax_status status = owner->mem_free(owner->context, pointer);
  if (status)
    status = owner->mem_free(owner->context, pointer);
  /* The Runtime retains ownership on a failed release. End this application
   * instead of entering the engine with a stranded UI allocation. */
  if (status)
    editor_release_failed = 1;
}
static int prepare_editor(void) {
  if (editor_ready)
    return AXM_OK;
  const struct axme_allocator allocator = {(void*)api, editor_allocate, editor_release};
  int status = axme_init(&editor, &allocator, 32, CAS_MATH_NODES);
  if (!status) {
    editor_ready = 1;
    axme_history_limit(&editor, 1);
  }
  return status;
}
static void editor_error(int status) {
  if (status == AXM_UNSUPPORTED)
    message("This structure is retained; no CAS conversion", "已保留此结构；暂无法求值");
  else if (status == AXM_FULL)
    message("Not enough expression space", "算式空间不足");
  else
    message("Complete or select an input field", "请补全或选择输入区域");
}
static int natural_from_expression(void) {
  int status = prepare_editor();
  if (!status)
    status = axme_load(&editor, view->expression, strlen(view->expression), AXD_PARSE_EIGENMATH);
  if (status < 0) {
    editor_error(status);
    return 0;
  }
  view->natural = 1;
  view->math_checkpoint_bytes = 0;
  view->replace_end = 0;
  return 1;
}
static int natural_checkpoint(void) {
  if (!view->natural) {
    view->math_checkpoint_bytes = 0;
    return AXM_OK;
  }
  if (!editor_ready)
    return AXM_OK;
  size_t bytes;
  int status =
      axme_checkpoint_export(&editor, view->math_checkpoint, CAS_MATH_CHECKPOINT_BYTES, &bytes);
  if (!status)
    view->math_checkpoint_bytes = (uint32_t)(bytes - 1u);
  return status;
}
static void natural_parent(void) {
  uint16_t id = editor.selected_node == AXM_NONE ? math_tree.selected : editor.selected_node;
  for (uint16_t i = 0; i < math_tree.used; ++i)
    for (unsigned child = 0; child < axm_child_count(math_tree.nodes[i].kind); ++child)
      if (math_tree.nodes[i].child[child] == id) {
        axme_select_node(&editor, i);
        return;
      }
  axme_select_node(&editor, math_tree.root);
}
static int natural_wrap(enum axm_kind kind) {
  if (!view->natural && !natural_from_expression())
    return 0;
  int status = axme_wrap(&editor, kind);
  if (status) {
    editor_error(status);
    return 0;
  }
  view->function_mode = view->selected = 0;
  return 1;
}
static void apply_template(void) {
  unsigned choice = view->selected;
  if (!view->natural && !natural_from_expression())
    return;
  enum axm_kind kind = math_kinds[choice];
  int status;
  if (kind == AXM_CONSTANT) {
    static const char* constants[] = {"pi", "e", "i", "infinity"};
    status = axme_insert_constant(&editor, constants[choice - 20u]);
  } else if (kind == AXM_VECTOR || kind == AXM_LIST || kind == AXM_SYSTEM)
    status = axme_container(&editor, kind, 1, 2);
  else
    status = axme_wrap(&editor, kind);
  if (status)
    editor_error(status);
  else {
    view->function_mode = view->selected = 0;
    message("Arrows move fields; Shift-Up selects a group", "方向键移位；Shift上选子式");
  }
}
static void toggle_input_style(void) {
  if (!view->natural) {
    natural_from_expression();
    return;
  }
  int status = AXM_OK;
  const struct axm_node* root = &editor.tree.nodes[editor.tree.root];
  if (root->kind == AXM_TEXT && !root->text[0])
    view->expression[0] = 0;
  else
    status =
        axme_export(&editor, AXME_ASPEX_EIGENMATH, view->expression, CAS_EXPRESSION_BYTES, NULL);
  if (status) {
    editor_error(status);
    return;
  }
  view->cursor = (uint32_t)strlen(view->expression);
  view->natural = view->replace_end = view->math_checkpoint_bytes = 0;
  axme_destroy(&editor);
  editor_ready = 0;
  message("Linear input", "线性输入");
}
static void move_natural(enum axm_direction direction) {
  if (axme_move(&editor, direction))
    message("Choose another input field", "请选择其他输入区域");
}
static size_t page_offset(size_t page) {
  size_t at = 0;
  size_t rows = (unsigned)result_height() / 9u;
  for (size_t row = 0; row < page * rows && view->answer[at]; ++row) {
    unsigned n = 0;
    while (view->answer[at] && view->answer[at] != '\n' && n < 40) {
      ++at;
      ++n;
    }
    if (view->answer[at] == '\n')
      ++at;
  }
  return at;
}
static unsigned page_count(void) {
  size_t at = 0;
  unsigned rows = 0;
  while (view->answer[at]) {
    unsigned n = 0;
    while (view->answer[at] && view->answer[at] != '\n' && n < 40) {
      ++at;
      ++n;
    }
    if (view->answer[at] == '\n')
      ++at;
    ++rows;
  }
  unsigned per_page = (unsigned)result_height() / 9u;
  return rows ? (rows + per_page - 1u) / per_page : 1u;
}
static void text(int x, int y, const char* s) {
  axg_text(&canvas, x, y, s, strlen(s), 255);
}
static void flush_canvas(void) {
  void* current = api->managed_surface(api->context);
  if (!current) {
    display_failed = 1;
    return;
  }
  if (current != surface)
    previous_valid = 0;
  surface = current;
  for (unsigned y = 0; y < 127; ++y) {
    unsigned lo = 0, hi = 256;
    if (previous_valid) {
      while (lo < 256 && ((pixels[y * 32u + lo / 8u] ^ previous_pixels[y * 32u + lo / 8u]) &
                          (0x80u >> (lo & 7u))) == 0)
        ++lo;
      while (hi > lo &&
             ((pixels[y * 32u + (hi - 1) / 8u] ^ previous_pixels[y * 32u + (hi - 1) / 8u]) &
              (0x80u >> ((hi - 1) & 7u))) == 0)
        --hi;
    }
    unsigned x = lo;
    while (x < hi) {
      unsigned first = x;
      int bit = !!(pixels[y * 32u + x / 8u] & (0x80u >> (x & 7u)));
      do {
        ++x;
      } while (x < hi && !!(pixels[y * 32u + x / 8u] & (0x80u >> (x & 7u))) == bit);
      api->line(surface, (ax_i32)first, (ax_i32)y, (ax_i32)x - 1, (ax_i32)y, bit ? 7 : 0);
    }
  }
  /* Extents are bounded by the validated state and local capacity checks. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(previous_pixels, pixels, sizeof(pixels));
  previous_valid = 1;
  chrome.surface = surface;
}
static int load_document_n(const char* source, size_t length, uint16_t* selection) {
  while (length && source[length - 1] == '\n')
    --length;
  if (!document_ready) {
    const struct axme_allocator allocator = {(void*)api, editor_allocate, editor_release};
    if (axme_init(&document, &allocator, 16, CAS_MATH_NODES))
      return 0;
    document_ready = 1;
    axme_history_limit(&document, 0);
  }
  if ((!document.source || document.source_length != length ||
       memcmp(document.source, source, length)) &&
      axme_load(&document, source, length, AXD_PARSE_SPACED_PRODUCTS | AXD_PARSE_EIGENMATH) < 0)
    return 0;
  if (axme_layout(&document))
    return 0;
  if (*selection >= document.tree.used)
    *selection = document.tree.root;
  return 1;
}
static int load_document(const char* source, uint16_t* selection) {
  return load_document_n(source, strlen(source), selection);
}
static int paint_document(uint16_t selection, int top, int height, int highlight, int right_align) {
  struct axg_image region = {
      pixels + (unsigned)top * 32u, (size_t)height * 32u, 32, 256, (uint16_t)height, AXG_MONO1};
  const struct axm_box* box = &document.boxes[document.tree.root];
  const struct axm_box* focus = &document.boxes[selection];
  int32_t fx = 0, fy = 0;
  if (axm_position(&document.tree, document.boxes, selection, &fx, &fy))
    return 0;
  int scale = right_align && !highlight && box->width <= 120 &&
                      (box->ascent + box->descent) * 2 <= height - 2
                  ? 2
                  : 1;
  int extent = height / scale;
  int32_t x = box->width * scale <= 240 ? (right_align ? 248 / scale - box->width : 8) : 8 - fx;
  int32_t y = box->ascent + box->descent <= extent - 2
                  ? (extent - box->ascent - box->descent) / 2 + box->ascent
                  : extent / 2 - fy + (focus->ascent - focus->descent) / 2;
  struct math_target target = {&region, (unsigned)scale};
  struct axm_painter painter = {&target, math_text, math_line};
  if (axme_render(&document, x, y, &painter))
    return 0;
  if (highlight) {
    int32_t left = x + fx, bottom = y + fy + focus->descent + 1;
    axg_fill(&region, (struct axg_rect){left, bottom, focus->width, 1}, 255);
    axg_fill(&region,
             (struct axg_rect){left, y + fy - focus->ascent, 1, focus->ascent + focus->descent + 1},
             255);
  }
  return 1;
}
static int draw_document(const char* source, uint16_t* selection, int top, int height,
                         int highlight, int right_align) {
  return load_document(source, selection) &&
         paint_document(*selection, top, height, highlight, right_align);
}
static void paint_history_part(void* context, unsigned part, const char* source) {
  (void)context;
  uint16_t selected = AXM_NONE;
  int top = part ? 64 : 25, height = part ? 36 : 34;
  if (!draw_document(source, &selected, top, height, 0, part != 0)) {
    size_t at = 0;
    for (unsigned row = 0; row < (unsigned)height / 9u && source[at]; ++row) {
      char line[41];
      unsigned n = 0;
      while (source[at] && source[at] != '\n' && n < 40)
        line[n++] = source[at++];
      if (source[at] == '\n')
        ++at;
      line[n] = 0;
      text(8, top + (int)row * 9, line);
    }
  }
}
static void draw_history(void) {
  history_preview_ready = 0;
  if (view->notebook_available && view->command_history.count &&
      !cas_notebook_preview(&notebook, view->selected, NULL, paint_history_part))
    history_preview_ready = 1;
  else if (view->command_history.count)
    paint_history_part(NULL, 0, view->command_history.entry[view->selected]);
  axg_fill(&canvas, (struct axg_rect){8, 61, 240, 1}, 255);
}
static void section(int y, const char* title, const char* detail);
static void literal_text(int x, int y, unsigned width, const char* value, unsigned shade);
struct variable_slice {
  size_t begin, name_end, equal, value, end;
};
static unsigned variable_at(unsigned ordinal, struct variable_slice* output) {
  if (!active_session)
    return 0;
  size_t at = 0;
  unsigned count = 0;
  while (active_session[at]) {
    size_t begin = at;
    while (active_session[at] && active_session[at] != '\n')
      ++at;
    size_t end = at;
    if (active_session[at])
      ++at;
    size_t equal = begin;
    while (equal < end && active_session[equal] != '=')
      ++equal;
    size_t name_end = begin;
    while (name_end < equal && active_session[name_end] != '(')
      ++name_end;
    if (equal == end || name_end == begin || active_session[begin] == '#' ||
        (name_end - begin == 4 && !memcmp(active_session + begin, "last", 4)))
      continue;
    if (count++ != ordinal)
      continue;
    *output = (struct variable_slice){begin, name_end, equal, equal + 1u, end};
    return 1;
  }
  return 0;
}
static unsigned variable_count(void) {
  struct variable_slice variable;
  unsigned count = 0;
  while (variable_at(count, &variable))
    ++count;
  return count;
}
static void variable_value(struct variable_slice* v) {
  if (v->end > v->value + 7u && !memcmp(active_session + v->value, "quote(", 6) &&
      active_session[v->end - 1u] == ')') {
    v->value += 6;
    --v->end;
  }
}
static int variable_encoded(const struct variable_slice* variable) {
  for (size_t at = variable->value; at + 8u <= variable->end; ++at)
    if (!memcmp(active_session + at, "axvalue(", 8))
      return 1;
  return 0;
}
static void request_binding(unsigned action, const struct variable_slice* variable) {
  view->binding_begin = (uint32_t)variable->begin;
  view->binding_length = (uint32_t)(variable->name_end - variable->begin);
  view->binding_choice = variable_choice;
  view->binding_action = action;
  view->binding_status = 0;
  view->evaluation_mode = CAS_BINDING_SOURCE;
}
static size_t binding_bytes(void) {
  size_t bytes = strlen(binding_source);
  return bytes && binding_source[bytes - 1u] == '\n' ? bytes - 1u : bytes;
}
static void draw_variable_value(void) {
  struct variable_slice variable;
  uint16_t selected = AXM_NONE;
  if (variable_at(variable_choice, &variable)) {
    variable_value(&variable);
    const char* source = active_session + variable.value;
    size_t length = variable.end - variable.value;
    if (variable_encoded(&variable)) {
      if (!binding_ready || !binding_source || view->binding_status || !binding_source[0])
        return;
      source = binding_source;
      length = binding_bytes();
    }
    if (load_document_n(source, length, &selected))
      paint_document(selected, 69, 32, 0, 1);
  }
}
static void edit_variable(unsigned create) {
  struct variable_slice variable;
  if (create) {
    char name = 'a';
    for (; name <= 'z'; ++name) {
      unsigned exists = 0;
      for (unsigned i = 0; variable_at(i, &variable); ++i)
        if (variable.name_end - variable.begin == 1 && active_session[variable.begin] == name)
          exists = 1;
      if (!exists)
        break;
    }
    if (name > 'z') {
      message("All letter names are used; edit a name", "字母变量已用完；请修改名称");
      return;
    }
    view->expression[0] = name;
    /* The 4096-byte expression reserves these three bytes at offset one. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(view->expression + 1, "=0", 3);
    view->cursor = 2;
    view->replace_end = 3;
  } else {
    if (!variable_at(variable_choice, &variable))
      return;
    variable_value(&variable);
    size_t prefix = variable.equal - variable.begin + 1u, bytes = variable.end - variable.value;
    const char* source = active_session + variable.value;
    if (variable_encoded(&variable)) {
      if (!binding_ready) {
        request_binding(CAS_BINDING_EDIT, &variable);
        return;
      }
      if (view->binding_status || !binding_source || !binding_source[0]) {
        message("Value cannot be edited; saved value kept", "无法编辑此值；保留已保存的值");
        return;
      }
      source = binding_source;
      bytes = binding_bytes();
    }
    if (prefix + bytes >= CAS_EXPRESSION_BYTES) {
      message("Value exceeds input capacity", "此值超过输入容量");
      return;
    }
    /* variable_at bounds both source spans; prefix + bytes was checked above. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(view->expression, active_session + variable.begin, prefix);
    /* The same checked total leaves room for the terminating NUL. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(view->expression + prefix, source, bytes);
    view->expression[prefix + bytes] = 0;
    view->cursor = (uint32_t)prefix;
    view->replace_end = (uint32_t)(prefix + bytes);
  }
  view->natural = view->math_checkpoint_bytes = view->function_mode = view->selected = 0;
  view->input_selection = AXM_NONE;
  if (editor_ready)
    axme_destroy(&editor);
  editor_ready = 0;
  variables_open = variable_delete = 0;
  message("Enter a value; Calc stores it", "输入新值后按计算保存变量");
}
static void draw_variables(void) {
  unsigned count = variable_count();
  char detail[20];
  eigen_snprintf(detail, sizeof(detail), "%u / %u", count ? variable_choice + 1 : 0, count);
  section(12, label("Variables", "变量"), detail);
  if (variable_delete) {
    axui_fill(&chrome, 0, 24, 256, 90, AX_LCD_WHITE);
    chrome_text(8, 43, 240, label("Delete this variable?", "删除此变量？"), AX_LCD_BLACK);
    chrome_text(8, 65, 240, label("Ans and other variables stay saved", "保留Ans与其他变量"),
                AX_LCD_DARK);
    const char* keys[6] = {label("Delete", "删除"), "", "", "", "", label("Cancel", "取消")};
    axui_softkeys(&chrome, keys);
    return;
  }
  unsigned first = variable_choice ? variable_choice - 1u : 0;
  if (count > 3 && first > count - 3)
    first = count - 3;
  for (unsigned row = 0; row < 3 && first + row < count; ++row) {
    struct variable_slice variable;
    if (!variable_at(first + row, &variable))
      break;
    char name[41];
    size_t bytes = variable.equal - variable.begin;
    if (bytes > 40)
      bytes = 40;
    /* variable_at bounds the source; bytes is clamped to the 40-byte payload. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(name, active_session + variable.begin, bytes);
    name[bytes] = 0;
    unsigned chosen = first + row == variable_choice;
    int y = 26 + (int)row * 12;
    axui_fill(&chrome, 4, y, 248, 12, chosen ? AX_LCD_DARK : AX_LCD_WHITE);
    literal_text(8, y + 3, 240, name, chosen ? AX_LCD_WHITE : AX_LCD_BLACK);
  }
  if (!count)
    chrome_text(8, 42, 240, label("No variables; choose New", "尚无变量；选择新建"), AX_LCD_DARK);
  chrome_text(4, 102, 248, label("Up/Down: select   Edit: change value", "上下选择；编辑可更改值"),
              AX_LCD_DARK);
  const char* keys[6] = {label("Use", "使用"), label("Edit", "编辑"), label("Delete", "删除"),
                         label("New", "新建"), label("Save", "保存"), label("Back", "返回")};
  axui_softkeys(&chrome, keys);
}
static void navigate_document(const char* source, uint16_t* selection, ax_u32 key) {
  if (!load_document(source, selection)) {
    message("This result needs Text view", "此结果请使用文本视图");
    return;
  }
  enum axd_move move = key == AX_KEY_UP     ? AXD_PARENT
                       : key == AX_KEY_DOWN ? AXD_FIRST_CHILD
                       : key == AX_KEY_LEFT ? AXD_PREVIOUS
                                            : AXD_NEXT;
  *selection = axme_navigate(&document, *selection, move);
}
static void select_matrix(void) {
  char matrix[257];
  size_t at = 0;
  int explicit_shape = view->matrix_rows == 1 || view->matrix_columns == 1;
  if (explicit_shape) {
    const char* name = "matrix";
    while (*name)
      matrix[at++] = *name++;
  }
  matrix[at++] = '(';
  for (unsigned row = 0; row < view->matrix_rows; ++row) {
    if (row)
      matrix[at++] = ',';
    if (explicit_shape) {
      const char* name = "vector";
      while (*name)
        matrix[at++] = *name++;
    }
    matrix[at++] = '(';
    for (unsigned col = 0; col < view->matrix_columns; ++col) {
      if (col)
        matrix[at++] = ',';
      matrix[at++] = '0';
    }
    matrix[at++] = ')';
  }
  matrix[at++] = ')';
  matrix[at] = 0;
  eigen_snprintf(view->expression, CAS_EXPRESSION_BYTES, "%s", matrix);
  view->cursor = at;
  view->replace_end = 0;
  view->natural = 0;
  view->input_selection = AXD_NONE;
  view->function_mode = 5;
  natural_from_expression();
  if (view->natural) {
    uint16_t first = math_tree.root;
    while (axm_child_count(math_tree.nodes[first].kind))
      first = math_tree.nodes[first].child[0];
    axm_select(&math_tree, first, 0);
  }
  message("Select a cell then Edit", "选择单元格后编辑");
}
static void draw_input(void) {
  int height = input_height();
  if (view->function_mode == 5 && !view->natural &&
      draw_document(view->expression, &view->input_selection, INPUT_TOP, height, 1, 0)) {
    /* Selection refers to exact source, never the displayed glyphs. */
  } else if (view->natural && editor_ready && !axme_scroll(&editor, 240, height - 2)) {
    struct axg_image region = {
        pixels + INPUT_TOP * 32u, (size_t)height * 32u, 32, 256, (uint16_t)height, AXG_MONO1};
    int32_t fx = 0, fy = 0;
    uint16_t selected =
        editor.selected_node == AXM_NONE ? math_tree.selected : editor.selected_node;
    if (editor.selected_node != AXM_NONE)
      axm_position(&math_tree, editor.boxes, selected, &fx, &fy);
    else
      axme_cursor_position(&editor, &fx, &fy);
    const struct axm_box* box = &editor.boxes[math_tree.root];
    int32_t x = box->width <= 240 ? 8 : 8 - editor.scroll_x;
    int32_t y = box->ascent + box->descent <= height - 2
                    ? (height - box->ascent - box->descent) / 2 + box->ascent
                    : 1 - editor.scroll_y;
    struct math_target target = {&region, 1};
    struct axm_painter painter = {&target, math_text, math_line};
    axme_render(&editor, x, y, &painter);
    if (view->function_mode == 2) {
      /* The result owns focus; input remains visible without a second caret. */
    } else if (editor.selected_node != AXM_NONE) {
      const struct axm_box* chosen = &editor.boxes[selected];
      math_line(&target, x + fx, y + fy + chosen->descent + 1, x + fx + chosen->width,
                y + fy + chosen->descent + 1);
    } else
      axg_fill(&region, (struct axg_rect){x + fx, y + fy - 7, 1, 9}, 255);
  } else {
    size_t offset = view->cursor > 70 ? view->cursor - 70 : 0;
    int cursor_drawn = 0;
    int top = INPUT_TOP + (height - (strlen(view->expression + offset) > 40 ? 20 : 8)) / 2;
    for (unsigned row = 0; row < 2; ++row) {
      char line[41];
      size_t n = strlen(view->expression + offset);
      if (n > 40)
        n = 40;
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(line, view->expression + offset, n);
      line[n] = 0;
      text(8, top + (int)row * 11, line);
      if (!cursor_drawn && view->cursor >= offset && view->cursor <= offset + n) {
        axg_fill(&canvas,
                 (struct axg_rect){8 + (int32_t)(view->cursor - offset) * 6,
                                   top + 7 + (int32_t)row * 11, 5, 1},
                 255);
        cursor_drawn = 1;
      }
      offset += n;
    }
  }
}
static int picker(void) {
  return view->function_mode == 1 || view->function_mode == 3 || view->function_mode == 4;
}
static int result_empty(void) {
  return !view->answer[0] || !strncmp(view->answer, "Try ", 4);
}
/* Translate only recognized engine failures at draw time. The original bytes
 * remain available to history, export, and callers; unknown text stays literal. */
static const char* result_error_message(void) {
  if (!view->error_active)
    return NULL;
  static const struct {
    const char* english;
    const char* chinese;
  } errors[] = {
      {"numeric resource unavailable", "数值运算资源不可用"},
      {"integral resource unavailable", "积分运算资源不可用"},
      {"memory exhausted", "内存不足"},
      {"memory budget exhausted", "已达内存额度"},
      {"allocator exhausted", "可用内存不足"},
      {"nroots: numeric resource unavailable", "数值求根资源不可用"},
      {"nroots: coefficients must be finite", "求根系数必须为有限值"},
      {"nroots: convergence error", "数值求根未收敛"},
      {"nroots: residual error", "数值根未通过残差检查"},
      {"nroots: polynomial?", "数值求根需要多项式"},
      {"nroots: degree?", "多项式次数超出范围"},
      {"nroots: coefficients?", "多项式系数须为数值"},
      {"nsolve: lower bound must be less than upper bound", "区间下界须小于上界"},
      {"nsolve: endpoint values must have opposite signs", "区间端点函数值须异号"},
      {"nsolve: bracket did not converge to a finite root", "区间内未收敛到有限根"},
      {"eigen: numeric resource unavailable", "特征分解资源不可用"},
      {"eigen: matrix is not finite", "矩阵元素必须为有限值"},
      {"eigen: matrix is not symmetric", "需要对称矩阵"},
      {"eigen: convergence limit reached", "特征分解未在限定步数内收敛"},
      {"eigen: accuracy could not be certified", "特征分解未通过精度检查"},
      {"eigen: result is outside finite precision range", "特征分解结果超出数值范围"},
      {"eigen: expected one matrix", "特征分解需要一个矩阵"},
      {"eigen: argument is not a square matrix", "特征分解需要方阵"},
      {"eigen: order must be 1 through 64", "矩阵阶数须为1至64"},
      {"eigen: invalid matrix extent", "矩阵尺寸无效"},
      {"eigen: matrix is not real numerical", "矩阵元素须为实数"},
      {"cancelled", "已取消"},
      {"work limit reached", "已达运算额度"},
      {"session export failed", "会话保存失败"},
  };
  for (size_t i = 0; i < sizeof(errors) / sizeof(errors[0]); ++i)
    if (!strcmp(view->answer, errors[i].english))
      return label(errors[i].english, errors[i].chinese);
  return NULL;
}
static void draw_result(const char* failure) {
  result_pages = result_can_2d = 0;
  if (picker() || view->function_mode == 6 || result_empty())
    return;
  if (failure) {
    result_pages = 1;
    view->answer_page = 0;
    /* Native text belongs to the chrome pass, after the mono canvas flush. */
    return;
  }
  /* English and unavailable native fonts retain complete literal pagination. */
  if (!view->error_active && load_document(view->answer, &view->result_selection)) {
    uint16_t root = document.tree.root;
    /* A single wide value has no smaller field to select and pan to. Show
     * every original digit in rows; compound results retain natural layout. */
    result_can_2d = document.boxes[root].width <= 240;
    for (uint16_t i = 0; i < document.tree.used; ++i)
      if (document.tree.nodes[i].kind != AXM_TEXT && document.tree.nodes[i].kind != AXM_ROW)
        result_can_2d = 1;
  }
  if (!view->result_text && result_can_2d &&
      paint_document(view->result_selection, result_top(), result_height(),
                     view->function_mode == 2, 1))
    return;
  result_pages = page_count();
  if (view->answer_page >= result_pages)
    view->answer_page = result_pages - 1u;
  size_t at = page_offset(view->answer_page), limit = strlen(view->answer);
  for (unsigned row = 0; row < (unsigned)result_height() / 9u; ++row) {
    char line[41];
    size_t n = 0;
    while (at < limit && n < 40 && view->answer[at] != '\n')
      line[n++] = view->answer[at++];
    if (at < limit && view->answer[at] == '\n')
      ++at;
    line[n] = 0;
    text(8, result_top() + (int)row * 9, line);
  }
}
static void section(int y, const char* title, const char* detail) {
  axui_fill(&chrome, 0, y, 256, 12, AX_LCD_LIGHT);
  chrome_text(4, y, 180, title, AX_LCD_BLACK);
  if (detail)
    chrome_text(188, y, 64, detail, AX_LCD_BLACK);
}
static void literal_text(int x, int y, unsigned width, const char* value, unsigned shade);
static ax_status object_name(unsigned ordinal, char name[10]) {
  struct ax_object_root root;
  ax_status status = cas_objects_root(&original_objects, ordinal, &root);
  if (status)
    return status;
  unsigned at = 0;
  for (unsigned i = 0; i < 3 && root.name[i]; ++i) {
    ax_u32 unit = root.name[i];
    if (unit >= 0xd800u && unit <= 0xdfffu)
      return AX_E_TYPE;
    if (unit < 0x80u)
      name[at++] = (char)unit;
    else {
      if (unit >= 0x800u) {
        name[at++] = (char)(0xe0u | (unit >> 12));
        name[at++] = (char)(0x80u | ((unit >> 6) & 63u));
      } else
        name[at++] = (char)(0xc0u | (unit >> 6));
      name[at++] = (char)(0x80u | (unit & 63u));
    }
  }
  name[at] = 0;
  return AX_OK;
}
static void close_objects(void) {
  objects_open = 0;
  original_objects = (struct cas_object_provider){0};
}
static void object_error(enum cas_object_issue issue) {
  if (issue == CAS_OBJECT_LAZY)
    message("Load this value in the original OS first", "请先在原厂系统中打开此值");
  else if (issue == CAS_OBJECT_ABSENT)
    message("This original value is not set", "此原厂变量尚未设置");
  else if (issue == CAS_OBJECT_SHAPE)
    message("Lists: 0-16; matrices: 1-16 cells", "列表0至16项；矩阵1至16项");
  else if (issue == CAS_OBJECT_KIND)
    message("Numeric scalars, flat lists or matrices only", "仅支持数值、数值列表和矩阵");
  else if (issue == CAS_OBJECT_CAPACITY)
    message("This value exceeds the current input capacity", "此值超过当前算式容量");
  else
    message("Original value could not be copied", "无法复制原厂变量");
}
static void import_object(void) {
  unsigned natural = view->natural;
  char name[10];
  if (object_name(object_choice, name)) {
    object_error(CAS_OBJECT_READ);
    return;
  }
  enum cas_object_issue issue;
  if (cas_objects_literal(&original_objects, object_choice, view->expression, CAS_EXPRESSION_BYTES,
                          &issue)) {
    object_error(issue);
    return;
  }
  view->cursor = (uint32_t)strlen(view->expression);
  view->natural = view->replace_end = view->function_mode = view->selected = 0;
  view->input_selection = AXD_NONE;
  if (natural)
    natural_from_expression();
  eigen_snprintf(view->message, sizeof(view->message),
                 label("Copied %s into expression", "已复制%s到算式"), name);
  close_objects();
}
static void draw_objects(void) {
  axui_fill(&chrome, 0, 24, 256, 90, AX_LCD_WHITE);
  section(12, label("Original values / Read only", "原厂变量／只读"), NULL);
  unsigned first = object_choice > 2 ? object_choice - 2 : 0;
  if (first > AX_OBJECT_ROOT_COUNT - 6u)
    first = AX_OBJECT_ROOT_COUNT - 6u;
  for (unsigned row = 0; row < 6; ++row) {
    unsigned index = first + row, selected = index == object_choice;
    int y = 26 + (int)row * 12;
    char name[10];
    if (object_name(index, name))
      eigen_snprintf(name, sizeof(name), "?");
    axui_fill(&chrome, 4, y, 248, 12, selected ? AX_LCD_DARK : AX_LCD_WHITE);
    chrome_text(8, y, 240, name, selected ? AX_LCD_WHITE : AX_LCD_BLACK);
  }
  if (view->message[0])
    chrome_text(4, 102, 248, view->message, AX_LCD_DARK);
  else {
    struct ax_object_info info = {.size = sizeof(info)};
    ax_status status = cas_objects_inspect(&original_objects, object_choice, &info);
    const char* value = label("Number", "数值");
    char detail[48];
    if (status == AX_E_UNAVAILABLE && info.state == AX_OBJECT_LAZY)
      value = object_choice >= AX_OBJECT_ROOT_LIST && object_choice < AX_OBJECT_ROOT_ANS
                  ? label("Saved list", "已保存列表")
                  : label("Not loaded in original OS", "原厂系统尚未加载");
    else if (status == AX_E_NOT_FOUND)
      value = label("Not set", "尚未设置");
    else if (status)
      value = label("Read unavailable", "暂不可读取");
    else if (info.kind == AX_OBJECT_LIST) {
      eigen_snprintf(detail, sizeof(detail), label("List: %u elements", "列表：%u项"), info.count);
      value = detail;
    } else if (info.kind == AX_OBJECT_MATRIX) {
      eigen_snprintf(detail, sizeof(detail), label("Matrix: %u x %u", "矩阵：%u×%u"), info.rows,
                     info.columns);
      value = detail;
    } else if (info.kind == AX_OBJECT_COMPLEX)
      value = label("Complex number", "复数");
    else if (info.kind != AX_VALUE_REAL && info.kind != AX_VALUE_INTEGER)
      value = label("Unsupported value type", "暂不支持此类型");
    chrome_text(4, 102, 248, value, AX_LCD_DARK);
  }
  const char* keys[6] = {label("Copy", "复制"), "", label("Group", "分组"),
                         label("Back", "返回"), "", label("Cancel", "取消")};
  axui_softkeys(&chrome, keys);
}
static void object_group(int right) {
  static const unsigned groups[] = {0, AX_OBJECT_ROOT_COMPLEX, AX_OBJECT_ROOT_MATRIX,
                                    AX_OBJECT_ROOT_LIST, AX_OBJECT_ROOT_ANS};
  unsigned group = 0;
  while (group + 1u < sizeof(groups) / sizeof(groups[0]) && groups[group + 1u] <= object_choice)
    ++group;
  object_choice = groups[(group + (right ? 1u : 4u)) % 5u];
}
static void draw_picker(void) {
  unsigned mode = view->function_mode, group = function_group();
  unsigned count = mode == 4   ? view->command_history.count
                   : mode == 3 ? sizeof(math_kinds) / sizeof(math_kinds[0])
                               : function_groups[group][0];
  unsigned selected = view->selected;
  if (mode == 1)
    for (unsigned i = 1; i <= count; ++i)
      if (function_groups[group][i] == view->selected)
        selected = i - 1u;
  unsigned first = selected > 3 ? selected - 3 : 0;
  unsigned rows = 6;
  if (count > rows && first > count - rows)
    first = count - rows;
  axui_fill(&chrome, 0, 12, 256, 103, AX_LCD_WHITE);
  char detail[20];
  eigen_snprintf(detail, sizeof(detail), "%u / %u", count ? selected + 1u : 0, count);
  section(12,
          mode == 1 ? label(category_names[group], category_names_zh[group])
                    : label(mode_names[mode], mode_names_zh[mode]),
          detail);
  if (!count) {
    chrome_text(8, 52, 240, label("No previous calculations", "暂无计算历史"), AX_LCD_DARK);
    return;
  }
  for (unsigned row = 0; row < rows && first + row < count; ++row) {
    unsigned position = first + row, chosen = position == selected;
    unsigned index = mode == 1 ? function_groups[group][position + 1u] : position;
    int y = 26 + (int)row * 12;
    unsigned foreground = chosen ? AX_LCD_WHITE : AX_LCD_BLACK;
    axui_fill(&chrome, 4, y, 248, 12, chosen ? AX_LCD_DARK : AX_LCD_WHITE);
    if (mode == 4)
      literal_text(8, y + 3, 240, view->command_history.entry[index], foreground);
    else
      chrome_text(8, y, 240,
                  mode == 3 ? label(math_names[index], math_names_zh[index])
                            : label(function_names[index], function_names_zh[index]),
                  foreground);
  }
  chrome_text(4, 102, 248,
              mode == 1 ? label("Left/Right: category", "左右切换分类")
                        : label("Up/Down: choose", "上下选择"),
              AX_LCD_DARK);
}
/* Keep every mathematical punctuation glyph even without the native font
 * service: UIKit's small ASCII fallback is intended for chrome labels. */
static void symbol(int x, int y, char value, unsigned shade) {
  unsigned char bits[7] = {0};
  struct axg_image glyph = {bits, sizeof(bits), 1, 8, 7, AXG_MONO1};
  axg_text(&glyph, 0, 0, &value, 1, 255);
  for (unsigned row = 0; row < 7; ++row)
    for (unsigned col = 0; col < 6; ++col)
      if (bits[row] & (0x80u >> col))
        api->pixel(surface, x + (int)col, y + (int)row, shade);
}
static void literal_text(int x, int y, unsigned width, const char* value, unsigned shade) {
  size_t length = strlen(value), count = width / 6u;
  if (count > length)
    count = length;
  for (unsigned i = 0; i < count; ++i)
    symbol(x + (int)i * 6, y, length > count && count >= 3 && i >= count - 3 ? '.' : value[i],
           shade);
}
static const char* status_message(void) {
  const char* message = view->message;
  if (!message[0] || !strcmp(message, "OK") || !strcmp(message, "Ready") ||
      !strncmp(message, "ON clears input; F4 ", 20))
    return NULL;
  if (!strcmp(message, "Previous variables kept"))
    return label("Previous variables kept", "已保留原变量");
  if (!strcmp(message, "Display unavailable; result kept"))
    return label("Display unavailable; result kept", "暂时无法显示；已保留结果");
  if (!strcmp(message, "Decimal unavailable; exact shown"))
    return label("Decimal unavailable; exact shown", "小数不可用；显示精确结果");
  if (!strcmp(message, "Value preview unavailable; value kept"))
    return label("Value preview unavailable; value kept", "暂时无法预览；保留变量值");
  if (!strcmp(message, "Session restored"))
    return label("Session restored", "已恢复会话");
  if (!strcmp(message, "Session and editor restored"))
    return label("Session and editor restored", "已恢复会话与算式");
  if (!strcmp(message, "Session restored; draft unavailable"))
    return label("Session restored; draft unavailable", "已恢复变量；算式恢复失败");
  if (!strcmp(message, "Session and history saved"))
    return label("Session and history saved", "已保存会话与历史");
  if (!strcmp(message, "Session saved; result history unavailable"))
    return label("Session saved; result history unavailable", "已保存会话；完整历史不可用");
  if (!strncmp(message, "Result ready; history unavailable", 32))
    return label("Result ready; history unavailable", "结果已完成；完整历史不可用");
  if (!strcmp(message, "Save failed; F6 again exits unsaved"))
    return label("Save failed / Exit discards changes", "保存失败；再次退出将放弃更改");
  if (!strcmp(message, "Session saved; history did not fit"))
    return label("Saved / History limit reached", "已保存；历史记录已达上限");
  return message;
}
static void draw_status(void) {
  const char* message = status_message();
  if (view->natural && !picker() && view->function_mode != 6) {
    if (calculating || message) {
      axui_fill(&chrome, 0, 0, 256, 12, AX_LCD_BLACK);
      chrome_text(4, 0, 248,
                  calculating ? label("Calculating... ON: cancel", "正在计算；ON取消") : message,
                  AX_LCD_WHITE);
    }
    return;
  }
  axui_fill(&chrome, 0, 102, 256, 12, AX_LCD_WHITE);
  if (calculating) {
    chrome_text(4, 102, 170, label("Calculating...", "正在计算…"), AX_LCD_BLACK);
    chrome_text(180, 102, 72, label("ON: Cancel", "ON：取消"), AX_LCD_DARK);
  } else if (message) {
    chrome_text(4, 102, 248, message, AX_LCD_DARK);
  } else if (result_pages > 1 && (view->function_mode == 0 || view->function_mode == 2)) {
    chrome_text(4, 102, 248, label("Up/Down: pages", "上下翻页"), AX_LCD_DARK);
  } else if (view->function_mode == 0) {
    chrome_text(4, 102, 60, label("Symbols", "符号"), AX_LCD_DARK);
    if (characters[view->selected] == ' ')
      chrome_text(76, 102, 150, label("Space", "空格"), AX_LCD_BLACK);
    else
      for (unsigned i = 0; i < 7; ++i) {
        unsigned index = (view->selected + sizeof(characters) - 4u + i) % (sizeof(characters) - 1u);
        int x = 70 + (int)i * 22;
        if (i == 3)
          axui_fill(&chrome, x, 103, 18, 10, AX_LCD_DARK);
        symbol(x + 6, 105, characters[index], i == 3 ? AX_LCD_WHITE : AX_LCD_DARK);
      }
    /* Up/Down changes symbols; Left/Right remains the expression cursor. */
    for (int row = 0; row < 3; ++row) {
      axui_fill(&chrome, 244 - row, 103 + row, (unsigned)(row * 2 + 1), 1, AX_LCD_DARK);
      axui_fill(&chrome, 244 - row, 112 - row, (unsigned)(row * 2 + 1), 1, AX_LCD_DARK);
    }
  } else {
    const char* hint =
        view->function_mode == 6
            ? label("Up/Down: rows   Left/Right: columns", "上下调整行数，左右调整列数")
        : view->function_mode == 5 ? label("Choose a field then Edit", "选择输入区域后编辑")
        : view->function_mode == 4 && view->notebook_available
            ? label("Recall result / Vars restores bindings", "调出结果；变量键恢复当时变量")
        : view->function_mode == 2
            ? (result_pages ? label("Reuse selected result", "使用所选结果")
                            : label("Choose a part to reuse", "选择要使用的结果部分"))
            : label("Up/Down: choose", "上下选择");
    chrome_text(4, 102, 248, hint, AX_LCD_DARK);
  }
}
static void draw_chrome(const char* failure) {
  axui_header(&chrome, "Eigen CAS");
  chrome_text(168, 0, 84,
              home_open        ? label("Send to Home", "发送到主页")
              : workspace_open ? label("Workspace", "工作空间")
              : variables_open ? label("Variables", "变量")
              : objects_open   ? label("Original objects", "原厂变量")
              : tools_open
                  ? label("Tools", "工具")
                  : label(mode_names[view->function_mode], mode_names_zh[view->function_mode]),
              AX_LCD_WHITE);
  axui_fill(&chrome, 0, 115, 256, 12, AX_LCD_WHITE);
  if (home_open) {
    char preview[31];
    size_t length = cas_home_length(view->answer);
    /* The validator bounds the complete source to 30 bytes; preview has 31. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(preview, view->answer, length);
    preview[length] = 0;
    axui_fill(&chrome, 0, 12, 256, 103, AX_LCD_WHITE);
    axui_fill(&chrome, 16, 26, 224, 24, AX_LCD_LIGHT);
    literal_text(24, 34, 208, preview, AX_LCD_BLACK);
    chrome_text(16, 64, 224, label("Save and exit to Home", "保存并退出，填入主页空输入框"),
                AX_LCD_DARK);
    chrome_text(16, 82, 224, label("Press Enter in Home to calculate", "回到主页后按确认键计算"),
                AX_LCD_DARK);
    const char* keys[6] = {label("Send", "发送"), "", "", "", "", label("Cancel", "取消")};
    axui_softkeys(&chrome, keys);
    return;
  }
  if (workspace_open) {
    axui_fill(&chrome, 0, 12, 256, 103, AX_LCD_WHITE);
    section(12, label("Calculation workspace", "计算工作空间"), NULL);
    for (unsigned i = 0; i < 2; ++i) {
      int y = 30 + (int)i * 18;
      axui_fill(&chrome, 4, y, 248, 16, i == workspace_choice ? AX_LCD_DARK : AX_LCD_WHITE);
      chrome_text(8, y + 2, 240,
                  i ? label("48 KiB / Larger calculations", "48 KiB／较大的计算")
                    : label("32 KiB / Default", "32 KiB／默认"),
                  i == workspace_choice ? AX_LCD_WHITE : AX_LCD_BLACK);
    }
    chrome_text(8, 75, 240, label("Save keeps this choice", "保存会话时保留此选择"), AX_LCD_DARK);
    chrome_text(8, 91, 240,
                label("Memory errors keep previous variables", "内存不足时保留原有变量"),
                AX_LCD_DARK);
    const char* keys[6] = {label("Apply", "应用"), "", "", "", "", label("Cancel", "取消")};
    axui_softkeys(&chrome, keys);
    return;
  }
  if (variables_open) {
    draw_variables();
    return;
  }
  if (objects_open) {
    draw_objects();
    return;
  }
  if (tools_open) {
    axui_fill(&chrome, 0, 24, 256, 90, AX_LCD_WHITE);
    section(12, label("Choose a tool", "选择工具"), NULL);
    unsigned first = tool_choice >= 7 ? tool_choice - 6u : 0;
    for (unsigned row = 0; row < 7; ++row) {
      unsigned i = first + row;
      int y = 26 + (int)row * 12;
      axui_fill(&chrome, 4, y, 248, 12, i == tool_choice ? AX_LCD_DARK : AX_LCD_WHITE);
      chrome_text(8, y, 240, label(mode_names[i], mode_names_zh[i]),
                  i == tool_choice ? AX_LCD_WHITE : AX_LCD_BLACK);
    }
    const char* keys[6] = {label("Select", "选择"),
                           api->capabilities & AX_CAP_HOME_INPUT ? label("Home", "主页") : "",
                           "",
                           label("Back", "返回"),
                           label("Memory", "空间"),
                           label("Cancel", "取消")};
    axui_softkeys(&chrome, keys);
    return;
  }
  if (view->function_mode == 4) {
    char detail[20];
    eigen_snprintf(detail, sizeof(detail), "%u / %u",
                   view->command_history.count ? view->selected + 1u : 0,
                   view->command_history.count);
    section(12, label("History", "历史"), detail);
    chrome_text(4, 102, 248,
                history_preview_ready
                    ? label("Up/Down: history  Recall: complete", "上下浏览；调出完整算式与结果")
                    : label("Complete saved result unavailable", "完整结果当前不可用"),
                AX_LCD_DARK);
    const char* keys[6] = {label("Recall", "调出"),
                           label("Recall", "调出"),
                           view->notebook_available ? label("+ Vars", "与变量") : "",
                           label("Tools", "工具"),
                           label("Save", "保存"),
                           label("Exit", "退出")};
    axui_softkeys(&chrome, keys);
    return;
  }
  if (picker()) {
    draw_picker();
    const char* keys[6] = {
        label("Insert", "插入"),
        label("Insert", "插入"),
        view->function_mode == 4 && view->notebook_available ? label("Vars", "变量") : "",
        label("Tools", "工具"),
        label("Save", "保存"),
        label("Exit", "退出")};
    axui_softkeys(&chrome, keys);
    return;
  }
  const char* input_mode =
      view->input_flags & INPUT_ALPHA
          ? (view->input_flags & INPUT_UPPER ? (view->input_flags & INPUT_LOCK ? "ABC*" : "ABC")
                                             : (view->input_flags & INPUT_LOCK ? "abc*" : "abc"))
          : NULL;
  if (input_mode)
    literal_text(104, 3, 54, input_mode, AX_LCD_WHITE);
  char detail[20];
  axui_fill(&chrome, 168, 0, 88, 12, AX_LCD_BLACK);
  if (result_pages > 1) {
    eigen_snprintf(detail, sizeof(detail), "%u / %u", view->answer_page + 1, result_pages);
    chrome_text(168, 0, 84, detail, AX_LCD_WHITE);
  } else if (view->function_mode == 0 || view->function_mode == 2)
    chrome_text(168, 0, 84,
                view->answer_approximate ? label("Decimal", "小数") : label("Exact", "精确"),
                AX_LCD_WHITE);
  if (picker())
    draw_picker();
  else if (view->function_mode == 6) {
    int top = result_top() + (result_height() - 28) / 2;
    eigen_snprintf(detail, sizeof(detail), "%u", view->matrix_rows);
    chrome_text(8, top, 110, label("Rows", "行数"), AX_LCD_BLACK);
    chrome_text(126, top, 110, detail, AX_LCD_BLACK);
    eigen_snprintf(detail, sizeof(detail), "%u", view->matrix_columns);
    chrome_text(8, top + 14, 110, label("Columns", "列数"), AX_LCD_BLACK);
    chrome_text(126, top + 14, 110, detail, AX_LCD_BLACK);
  } else if (result_empty() && !calculating) {
    chrome_text(8, result_top() + (result_height() - 12) / 2, 240,
                label("Enter: exact   Shift Enter: decimal", "确认：精确值；Shift确认：小数"),
                AX_LCD_DARK);
  } else if (failure)
    chrome_text(8, result_top(), 240, failure, AX_LCD_BLACK);
  draw_status();
  const char* keys[6] = {
      view->function_mode == 2
          ? (view->answer_approximate ? label("Exact", "精确") : label("Decimal", "小数"))
      : view->function_mode == 1 || view->function_mode == 3 ? label("Insert", "插入")
      : view->function_mode == 4                             ? label("Recall", "调出")
      : view->function_mode == 6                             ? label("Build", "创建")
                                                             : label("Calc", "计算"),
      view->function_mode == 2                               ? label("Reuse", "使用")
      : view->function_mode == 1 || view->function_mode == 3 ? label("Insert", "插入")
      : view->function_mode == 4                             ? label("Recall", "调出")
      : view->function_mode == 5                             ? label("Edit", "编辑")
      : view->function_mode == 6
          ? label("Build", "创建")
          : (view->natural ? label("Math", "数学") : label("Insert", "插入")),
      view->function_mode == 2
          ? (result_can_2d ? (result_pages ? label("2D", "二维") : label("Text", "文本"))
                           : (result_pages > 1 ? label("First", "首页") : ""))
      : view->function_mode == 4 && view->notebook_available ? label("Vars", "变量")
                                                             : label("Delete", "删除"),
      label("Tools", "工具"),
      label("Save", "保存"),
      label("Exit", "退出")};
  axui_softkeys(&chrome, keys);
}
static void draw(void) {
  const char* failure = result_error_message();
  if (failure && !strcmp(failure, view->answer))
    failure = NULL; /* English and missing native fonts use the mono result. */
  int height = input_height();
  /* Chrome is painted after the mono canvas. Moving the Result band must
   * erase its old gray/text pixels, including unchanged canvas whitespace. */
  if (height != previous_input_height)
    previous_valid = 0;
  previous_input_height = height;
  axg_fill(&canvas, (struct axg_rect){0, 0, 256, 127}, 0);
  if (variables_open) {
    /* The preceding linear view may leave gray labels and a status message
     * outside the mono diff. Clear them on the first Variables frame too. */
    previous_valid = 0;
    draw_variable_value();
  } else if (!tools_open && !objects_open && !workspace_open && !home_open) {
    if (view->function_mode == 4)
      draw_history();
    else if (!picker()) {
      draw_input();
      axg_fill(&canvas, (struct axg_rect){8, result_top() - 1, 240, 1}, 255);
      draw_result(failure);
    }
  }
  flush_canvas();
  if (display_failed)
    return;
  draw_chrome(failure);
  /* Native-font results, lists and placeholders overlap the mono canvas.
   * Repaint the next frame so leaving them cannot retain gray or text pixels. */
  if (tools_open || objects_open || variables_open || workspace_open || home_open || picker() ||
      view->function_mode == 6 || result_empty() || failure)
    previous_valid = 0;
  if (chrome.status) {
    display_failed = 1;
    return;
  }
  /* Every drawing operation precedes present. This retains the display lease;
   * only the supervisor restores the original UI after the final phase. */
#ifdef AX_API_V1_8_BYTES
  ax_status shown = aspex_display_present(api);
  if (shown != AX_OK && shown != AX_E_UNAVAILABLE)
    display_failed = 1;
#endif
}
static void insert(const char* s) {
  if (view->natural) {
    int status = axme_insert(&editor, s, strlen(s));
    if (status)
      editor_error(status);
    return;
  }
  size_t n = strlen(view->expression), extra = strlen(s);
  size_t end = view->replace_end > view->cursor ? view->replace_end : view->cursor;
  if (extra > CAS_EXPRESSION_BYTES - 1u - n + end - view->cursor) {
    message("Expression capacity reached", "算式已达到容量上限");
    return;
  }
  /* Extents are bounded by the validated state and local capacity checks. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memmove(view->expression + view->cursor + extra, view->expression + end, n - end + 1u);
  /* Extents are bounded by the validated state and local capacity checks. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(view->expression + view->cursor, s, extra);
  view->cursor += extra;
  view->replace_end = 0;
  view->input_selection = AXD_NONE;
}
static void apply_function(unsigned selected) {
  if (selected == 19 && !view->natural && !natural_from_expression())
    return;
  if (view->natural && (selected == 15 || selected == 24)) {
    natural_wrap(selected == 15 ? AXM_SUM : AXM_PRODUCT);
    return;
  }
  int status = AXM_OK;
  if (view->natural && function_arguments[selected]) {
    char name[16];
    size_t bytes = strlen(functions[selected]) - 1u;
    /* The checked function ID selects a constant name of at most 9 bytes; name holds 16. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(name, functions[selected], bytes);
    name[bytes] = 0;
    status = axme_function(&editor, name, function_arguments[selected]);
  } else
    insert(functions[selected]);
  if (status)
    editor_error(status);
  else
    view->function_mode = view->selected = 0;
}
static char physical_character(ax_u32 key) {
  if (view->input_flags & INPUT_ALPHA) {
    static const ax_u8 letters[26] = {16, 17, 18, 19, 21, 22, 23, 24, 25, 26, 27, 28, 29,
                                      30, 31, 32, 33, 34, 35, 37, 38, 39, 40, 42, 43, 44};
    for (unsigned i = 0; i < 26; ++i)
      if (key == letters[i]) {
        char result = (char)((view->input_flags & INPUT_UPPER ? 'A' : 'a') + i);
        if (!(view->input_flags & INPUT_LOCK))
          view->input_flags &= (uint8_t)~INPUT_ALPHA;
        return result;
      }
    return 0;
  }
  static const ax_u8 digits[10] = {47, 42, 43, 44, 37, 38, 39, 32, 33, 34};
  for (unsigned i = 0; i < 10; ++i)
    if (key == digits[i])
      return (char)('0' + i);
  switch (key) {
  case 48:
    return '.';
  case 40:
  case 49:
    return '-';
  case 45:
    return '+';
  case 35:
    return '*';
  case 30:
    return '/';
  case 28:
    return '(';
  case 29:
    return ')';
  case 31:
    return ',';
  case 27:
    return '^';
  default:
    return 0;
  }
}
static int bounded(const char* value, size_t capacity) {
  for (size_t i = 0; i < capacity; ++i)
    if (!value[i])
      return 1;
  return 0;
}
static int overlaps(const void* left, size_t left_bytes, const void* right, size_t right_bytes) {
  uintptr_t a = (uintptr_t)left, b = (uintptr_t)right;
  return a >= b ? a - b < right_bytes : b - a < left_bytes;
}
static int source_overlaps(const char* source, const void* target, size_t extent) {
  return overlaps(source, strlen(source) + 1u, target, extent);
}
static int32_t leave(int32_t request) {
  close_objects();
  ax_status closed = cas_notebook_close(&notebook);
  if (closed != AX_OK)
    closed = cas_notebook_close(&notebook);
  if (closed != AX_OK)
    request = closed;
  if (natural_checkpoint())
    request = AX_E_RANGE;
  if (editor_ready)
    axme_destroy(&editor);
  editor_ready = 0;
  if (document_ready)
    axme_destroy(&document);
  document_ready = 0;
  if (editor_release_failed)
    request = AX_E_IO;
  chrome = (struct axui){0};
  view = NULL;
  api = NULL;
  surface = NULL;
  active_session = NULL;
  binding_source = NULL;
  binding_ready = 0;
  return request;
}
static int valid_view(void) {
  if (view->initialized > 1 || !view->expression ||
      view->expression_capacity != CAS_EXPRESSION_BYTES ||
      !bounded(view->expression, CAS_EXPRESSION_BYTES) ||
      !bounded(view->answer, sizeof(view->answer)) ||
      !bounded(view->message, sizeof(view->message)) || view->function_mode > 6 ||
      !view->math_checkpoint || view->math_checkpoint_bytes >= CAS_MATH_CHECKPOINT_BYTES ||
      (view->math_checkpoint_bytes && view->math_checkpoint[view->math_checkpoint_bytes]) ||
      view->natural > 1 || view->result_text > 1 || view->save_failed > 1 ||
      view->notebook_available > 1 || view->notebook_pending > 1 || view->result_valid > 1 ||
      view->answer_approximate > 1 || view->answer_is_ans > 1 || view->error_active > 1 ||
      view->evaluation_mode > CAS_BINDING_SOURCE || view->binding_action > CAS_BINDING_EDIT ||
      (view->heap_budget != CAS_ENGINE_HEAP_BUDGET && view->heap_budget != CAS_ENGINE_HEAP_LARGE) ||
      view->command_history.count > HISTORY_COUNT || view->matrix_rows < 1 ||
      view->matrix_rows > AXD_MAX_MATRIX || view->matrix_columns < 1 ||
      view->matrix_columns > AXD_MAX_MATRIX || view->answer_page > CAS_ANSWER_BYTES / 3u)
    return 0;
  if ((view->input_flags & ~(INPUT_ALPHA | INPUT_LOCK | INPUT_UPPER)) ||
      ((view->input_flags & INPUT_LOCK) && !(view->input_flags & INPUT_ALPHA)))
    return 0;
  size_t length = strlen(view->expression);
  if (view->cursor > length ||
      (view->replace_end && (view->replace_end < view->cursor || view->replace_end > length)))
    return 0;
  for (unsigned i = 0; i < view->command_history.count; ++i)
    if (!bounded(view->command_history.entry[i], sizeof(view->command_history.entry[i])))
      return 0;
  size_t count = view->function_mode == 4   ? view->command_history.count
                 : view->function_mode == 3 ? sizeof(math_kinds) / sizeof(math_kinds[0])
                 : view->function_mode == 1 ? sizeof(functions) / sizeof(functions[0])
                 : view->function_mode == 0 ? sizeof(characters) - 1u
                                            : 1u;
  if (view->selected >= (count ? count : 1u))
    return 0;
  return 1;
}
int32_t cas_ui_entry(const struct ax_api* input_api, struct cas_view* state) {
  return cas_ui_entry_session(input_api, state, NULL);
}
int32_t cas_ui_entry_session(const struct ax_api* input_api, struct cas_view* state,
                             char* session) {
  return cas_ui_entry_preview(input_api, state, session, NULL);
}
int32_t cas_ui_entry_preview(const struct ax_api* input_api, struct cas_view* state, char* session,
                             const char* source) {
  if (!input_api || input_api->magic != AX_API_MAGIC || input_api->major != 1 ||
      input_api->size <
          offsetof(struct ax_api, managed_redraw) + sizeof(input_api->managed_redraw) ||
      !input_api->managed_surface || !input_api->line || !input_api->pixel ||
      !input_api->key_wait || !state || state->magic != CAS_PHASE_MAGIC ||
      state->version != CAS_PHASE_VERSION || state->bytes != sizeof(*state) || !state->expression ||
      state->expression_capacity != CAS_EXPRESSION_BYTES || !state->math_checkpoint ||
      (session && !bounded(session, CAS_SESSION_BYTES)) ||
      (source && !bounded(source, CAS_ANSWER_BYTES)))
    return AX_E_ARGUMENT;
  if (overlaps(state->expression, CAS_EXPRESSION_BYTES, state, sizeof(*state)) ||
      overlaps(state->expression, CAS_EXPRESSION_BYTES, state->math_checkpoint,
               CAS_MATH_CHECKPOINT_BYTES) ||
      (session && overlaps(state->expression, CAS_EXPRESSION_BYTES, session, CAS_SESSION_BYTES)) ||
      (source && source_overlaps(source, state->expression, CAS_EXPRESSION_BYTES)) ||
      overlaps(state->math_checkpoint, CAS_MATH_CHECKPOINT_BYTES, state, sizeof(*state)) ||
      (session &&
       overlaps(state->math_checkpoint, CAS_MATH_CHECKPOINT_BYTES, session, CAS_SESSION_BYTES)) ||
      (source && source_overlaps(source, state->math_checkpoint, CAS_MATH_CHECKPOINT_BYTES)))
    return AX_E_ARGUMENT;
  if (source && (source_overlaps(source, state, sizeof(*state)) ||
                 (session && source_overlaps(source, session, CAS_SESSION_BYTES))))
    return AX_E_ARGUMENT;
  api = input_api;
  view = state;
  active_session = session;
  binding_source = source;
  binding_ready = 0;
  notebook = (struct cas_notebook){0};
  editor = document = (struct axme_editor){0};
  editor_ready = document_ready = editor_release_failed = shift_pending = 0;
  if (!view->initialized) {
    *view = (struct cas_view){.magic = CAS_PHASE_MAGIC,
                              .version = CAS_PHASE_VERSION,
                              .bytes = sizeof(*view),
                              .expression = view->expression,
                              .expression_capacity = view->expression_capacity,
                              .math_checkpoint = view->math_checkpoint,
                              .initialized = 1,
                              .natural = 1,
                              .heap_budget = CAS_ENGINE_HEAP_BUDGET,
                              .cursor = 7,
                              .matrix_rows = 2,
                              .matrix_columns = 2,
                              .result_selection = AXD_NONE,
                              .input_selection = AXD_NONE,
                              .error_offset = UINT32_MAX};
    static const char initial_expression[] = "1/3+1/6";
    for (size_t i = 0; i < sizeof(initial_expression); ++i)
      view->expression[i] = initial_expression[i];
  }
  if (!valid_view()) {
    view = NULL;
    api = NULL;
    active_session = NULL;
    binding_source = NULL;
    return AX_E_TYPE;
  }
  if (view->error_active && view->error_offset != UINT32_MAX &&
      view->error_offset <= strlen(view->expression)) {
    view->natural = view->math_checkpoint_bytes = view->function_mode = view->selected = 0;
    view->cursor = view->error_offset;
    view->replace_end = view->expression[view->cursor] ? view->cursor + 1u : 0;
    view->error_offset = UINT32_MAX;
  }
  if (view->natural) {
    int status = prepare_editor();
    if (!status)
      status =
          view->math_checkpoint_bytes
              ? axme_checkpoint_import(&editor, view->math_checkpoint, view->math_checkpoint_bytes)
              : axme_load(&editor, view->expression, strlen(view->expression), AXD_PARSE_EIGENMATH);
    if (status < 0)
      return leave(status == AXM_FULL ? AX_E_RESOURCE : AX_E_TYPE);
  }
  surface = api->managed_surface(api->context);
  if (!surface)
    return leave(AX_E_UNAVAILABLE);
  if (axui_init(&chrome, api, surface))
    return leave(AX_E_UNAVAILABLE);
  load_notebook();
  previous_valid = display_failed = 0;
  tools_open = tool_choice = calculating = 0;
  home_open = 0;
  workspace_open = workspace_choice = 0;
  objects_open = object_choice = variables_open = variable_choice = variable_delete = 0;
  original_objects = (struct cas_object_provider){0};
  if (view->binding_action) {
    unsigned action = view->binding_action;
    view->binding_action = CAS_BINDING_NONE;
    view->evaluation_mode = CAS_EVAL_EXACT;
    struct variable_slice variable;
    if (variable_at(view->binding_choice, &variable) && variable.begin == view->binding_begin &&
        variable.name_end - variable.begin == view->binding_length) {
      variable_choice = view->binding_choice;
      variables_open = binding_ready = 1;
      if (view->binding_status || !binding_source || !binding_source[0])
        message("Value preview unavailable; value kept", "暂时无法预览；保留变量值");
      else {
        view->message[0] = 0;
        if (action == CAS_BINDING_EDIT)
          edit_variable(0);
      }
    }
  }
  int redraw = 1;
  for (;;) {
    if (variables_open && !variable_delete && !binding_ready) {
      struct variable_slice variable;
      if (variable_at(variable_choice, &variable) && variable_encoded(&variable)) {
        request_binding(CAS_BINDING_PREVIEW, &variable);
        return leave(CAS_UI_BINDING);
      }
    }
    if (redraw) {
      draw();
      redraw = 0;
      if (display_failed)
        return leave(AX_E_IO);
    }
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_NONE || key == AX_KEY_INTERNAL)
      continue;
    redraw = 1;
    if (home_open) {
      if (key == AX_KEY_F1 || key == KEY_ENTER)
        return leave(CAS_UI_SEND_HOME);
      if (key == AX_KEY_F6 || key == AX_KEY_ON_C || key == AX_KEY_F4) {
        home_open = 0;
        tools_open = 1;
      }
      continue;
    }
    if (workspace_open) {
      if (key == AX_KEY_UP || key == AX_KEY_DOWN)
        workspace_choice ^= 1u;
      else if (key == AX_KEY_F1 || key == KEY_ENTER) {
        view->heap_budget = workspace_choice ? CAS_ENGINE_HEAP_LARGE : CAS_ENGINE_HEAP_BUDGET;
        workspace_open = 0;
        message("Workspace changed; Save keeps choice", "工作空间已改变；保存后保留");
      } else if (key == AX_KEY_F6 || key == AX_KEY_ON_C || key == AX_KEY_F4) {
        workspace_open = 0;
        tools_open = key == AX_KEY_F4;
      }
      continue;
    }
    if (variables_open) {
      struct variable_slice variable;
      unsigned count = variable_count();
      if (variable_delete) {
        if ((key == AX_KEY_F1 || key == KEY_ENTER) && variable_at(variable_choice, &variable)) {
          size_t after = variable.end + (active_session[variable.end] == '\n');
          /* Both spans are within one validated session; this only removes a complete line. */
          // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
          memmove(active_session + variable.begin, active_session + after,
                  strlen(active_session + after) + 1u);
          if (variable_choice && variable_choice + 1u == count)
            --variable_choice;
          variable_delete = 0;
          binding_ready = 0;
        } else if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
          variable_delete = 0;
        continue;
      }
      if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
        variables_open = 0;
      else if (key == AX_KEY_F5)
        return leave(CAS_UI_SAVE);
      else if (key == AX_KEY_F4)
        edit_variable(1);
      else if (count && (key == AX_KEY_UP || key == AX_KEY_DOWN)) {
        variable_choice = (variable_choice + (key == AX_KEY_DOWN ? 1u : count - 1u)) % count;
        binding_ready = 0;
      } else if (count && key == AX_KEY_F3)
        variable_delete = 1;
      else if (count && key == AX_KEY_F2) {
        edit_variable(0);
        if (view->binding_action)
          return leave(CAS_UI_BINDING);
      } else if (count && (key == AX_KEY_F1 || key == KEY_ENTER) &&
                 variable_at(variable_choice, &variable)) {
        size_t bytes = variable.name_end - variable.begin;
        int function = variable.equal > variable.name_end;
        unsigned arguments = 1;
        for (size_t i = variable.name_end; i < variable.equal; ++i)
          arguments += active_session[i] == ',';
        if (view->natural && function) {
          if (bytes > 31) {
            message("Use Linear input for this function name", "此函数名请使用线性输入");
            variables_open = 0;
            continue;
          }
          char name[32];
          /* The branch rejects bytes > 31; variable_at bounds the source span. */
          // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
          memcpy(name, active_session + variable.begin, bytes);
          name[bytes] = 0;
          int status = axme_function(&editor, name, arguments);
          if (status)
            editor_error(status);
        } else if (view->natural) {
          int status = axme_insert(&editor, active_session + variable.begin, bytes);
          if (status)
            editor_error(status);
        } else if (bytes + (unsigned)function < CAS_EXPRESSION_BYTES - strlen(view->expression)) {
          char* name = editor_allocate((void*)api, bytes + 2u);
          if (name) {
            /* The live allocation is bytes + 2 and variable_at bounds the source span. */
            // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
            memcpy(name, active_session + variable.begin, bytes);
            if (function)
              name[bytes++] = '(';
            name[bytes] = 0;
            insert(name);
            editor_release((void*)api, name);
          }
        }
        variables_open = 0;
        view->function_mode = view->selected = 0;
      }
      continue;
    }
    if (objects_open) {
      if (key == AX_KEY_F1 || key == AX_KEY_F2 || key == KEY_ENTER)
        import_object();
      else if (key == AX_KEY_F4 || key == AX_KEY_F6 || key == AX_KEY_ON_C) {
        close_objects();
        tools_open = key == AX_KEY_F4;
      } else if (key == AX_KEY_UP || key == AX_KEY_DOWN) {
        object_choice = (object_choice + (key == AX_KEY_DOWN ? 1u : AX_OBJECT_ROOT_COUNT - 1u)) %
                        AX_OBJECT_ROOT_COUNT;
        view->message[0] = 0;
      } else if (key == AX_KEY_LEFT || key == AX_KEY_RIGHT || key == AX_KEY_F3) {
        object_group(key != AX_KEY_LEFT);
        view->message[0] = 0;
      }
      continue;
    }
    if (tools_open) {
      if (key == AX_KEY_F2 && (api->capabilities & AX_CAP_HOME_INPUT)) {
        if (!view->result_valid || !cas_home_length(view->answer)) {
          tools_open = 0;
          message("Home needs a short complete result", "主页仅接收较短的完整计算结果");
        } else {
          tools_open = 0;
          home_open = 1;
        }
      } else if (key == AX_KEY_F5) {
        workspace_choice = view->heap_budget == CAS_ENGINE_HEAP_LARGE;
        tools_open = 0;
        workspace_open = 1;
      } else if (key == AX_KEY_UP || key == AX_KEY_DOWN)
        tool_choice = (tool_choice + (key == AX_KEY_DOWN ? 1u : TOOL_COUNT - 1u)) % TOOL_COUNT;
      else if (key == AX_KEY_F1 || key == KEY_ENTER) {
        if (tool_choice == 7) {
          tools_open = 0;
          variables_open = 1;
          variable_choice = variable_delete = 0;
          binding_ready = 0;
          continue;
        }
        if (tool_choice == 9) {
          tools_open = 0;
          view->function_mode = view->selected = 0;
          toggle_input_style();
          continue;
        }
        if (tool_choice == 8) {
          tools_open = 0;
          view->message[0] = 0;
          if (cas_objects_open(api, &original_objects))
            message("Original objects service unavailable", "原厂变量读取服务不可用");
          else
            objects_open = 1;
          continue;
        }
        view->function_mode = tool_choice;
        view->selected =
            tool_choice == 4 && view->command_history.count ? view->command_history.count - 1u : 0;
        view->replace_end = 0;
        view->message[0] = 0;
        tools_open = 0;
      } else if (key == AX_KEY_F4 || key == AX_KEY_F6 || key == AX_KEY_ON_C)
        tools_open = 0;
      continue;
    }
    if (key == AX_KEY_F6)
      return leave(view->save_failed ? CAS_UI_EXIT_UNSAVED : CAS_UI_SAVE_EXIT);
    view->save_failed = 0;
    view->message[0] = 0;
    if (key == KEY_ALPHA) {
      if (!(view->input_flags & INPUT_ALPHA))
        view->input_flags |= INPUT_ALPHA;
      else if (!(view->input_flags & INPUT_LOCK))
        view->input_flags |= INPUT_LOCK;
      else
        view->input_flags &= (uint8_t)~(INPUT_ALPHA | INPUT_LOCK);
      continue;
    }
    if (key == KEY_SHIFT) {
      if (view->input_flags & INPUT_ALPHA)
        view->input_flags ^= INPUT_UPPER;
      shift_pending = 1;
      continue;
    }
    unsigned shifted = shift_pending;
    shift_pending = 0;
    if (shifted && key == KEY_ENTER && !(view->input_flags & INPUT_ALPHA)) {
      key = AX_KEY_F1;
      view->function_mode = view->selected = 0;
    }
    if ((key == AX_KEY_F1 || key == KEY_ENTER) && view->function_mode == 2) {
      if (!view->result_valid || !view->answer_is_ans || !active_session) {
        message("Calculate to switch exact and decimal", "计算后可切换精确值与小数");
        continue;
      }
      view->evaluation_mode =
          view->answer_approximate ? CAS_DISPLAY_EXACT : CAS_DISPLAY_APPROXIMATE;
      return leave(CAS_UI_DISPLAY);
    }
    if (shifted && !(view->input_flags & INPUT_ALPHA)) {
      if (key == KEY_NEGATIVE) {
        if (view->natural) {
          int status = axme_insert_constant(&editor, "ans");
          if (status)
            editor_error(status);
        } else
          insert("last");
        continue;
      }
      if (key == KEY_SQUARE) {
        if (view->natural)
          natural_wrap(AXM_ROOT);
        else
          insert("sqrt(");
        continue;
      }
      if (key == AX_KEY_DOWN) {
        view->function_mode = view->function_mode == 2 ? 0 : 2;
        view->selected = 0;
        continue;
      }
    }
    if (shifted && view->natural && !(view->input_flags & INPUT_ALPHA)) {
      if (key == AX_KEY_F3 || key == AX_KEY_F2) {
        int status = key == AX_KEY_F3 ? axme_undo(&editor) : axme_redo(&editor);
        if (status)
          message("No further edit to restore", "没有可恢复的编辑");
        continue;
      }
      if (key == AX_KEY_UP) {
        natural_parent();
        continue;
      }
    }
    if (!(view->input_flags & INPUT_ALPHA)) {
      if (key == 16) {
        variables_open = 1;
        variable_choice = variable_delete = 0;
        binding_ready = 0;
        continue;
      }
      if (key >= 21 && key <= 25) {
        static const unsigned char direct[] = {12, 13, 17, 18, 19};
        static const unsigned char inverse[] = {21, 22, 23, 20, 19};
        apply_function((shifted ? inverse : direct)[key - 21u]);
        continue;
      }
      if (key == 17) {
        view->function_mode = shifted ? 3 : 1;
        view->selected = 0;
        continue;
      }
      if (key == 18 && view->natural) {
        natural_wrap(shifted ? AXM_NTH_ROOT : AXM_FRACTION);
        continue;
      }
    }
    unsigned square = key == KEY_SQUARE && !(view->input_flags & INPUT_ALPHA);
    char typed = physical_character(key);
    if (typed || square) {
      char value[2] = {typed, 0};
      if (view->function_mode == 2 || view->function_mode == 4 || view->function_mode == 6)
        view->function_mode = view->selected = 0;
      if (view->natural && (square || typed == '^' || typed == '/')) {
        if (square) {
          int status = axme_power(&editor, "2");
          if (status)
            editor_error(status);
        } else
          natural_wrap(typed == '/' ? AXM_FRACTION : shifted ? AXM_NTH_ROOT : AXM_POWER);
      } else
        insert(square ? "^2" : value);
      continue;
    }
    if (key == KEY_DELETE) {
      if (view->function_mode == 2)
        view->function_mode = view->selected = 0;
      key = AX_KEY_F3;
    }
    if (key == KEY_ENTER)
      key = AX_KEY_F1;
    if (key == AX_KEY_F1 && (view->function_mode == 1 || view->function_mode == 3 ||
                             view->function_mode == 4 || view->function_mode == 6))
      key = AX_KEY_F2;
    if (key == AX_KEY_ON_C) {
      view->expression[0] = 0;
      view->cursor = 0;
      if (view->natural) {
        int status = axme_load(&editor, "", 0, 0);
        if (status < 0)
          editor_error(status);
      }
      view->math_checkpoint_bytes = 0;
      view->replace_end = 0;
      view->input_selection = AXD_NONE;
      message("Expression cleared", "已清空算式");
    } else if (view->function_mode == 4 && (key == AX_KEY_LEFT || key == AX_KEY_RIGHT)) {
      unsigned count = view->command_history.count;
      if (count)
        view->selected = (view->selected + (key == AX_KEY_RIGHT ? 1u : count - 1u)) % count;
    } else if (view->function_mode == 1 && (key == AX_KEY_LEFT || key == AX_KEY_RIGHT ||
                                            key == AX_KEY_UP || key == AX_KEY_DOWN)) {
      function_move(key);
    } else if ((key == AX_KEY_LEFT || key == AX_KEY_RIGHT || key == AX_KEY_UP ||
                key == AX_KEY_DOWN) &&
               (view->function_mode == 5 || (view->function_mode == 2 && !result_pages) ||
                (view->natural && !picker() && view->function_mode != 2 &&
                 view->function_mode != 6))) {
      if (view->natural && view->function_mode != 2) {
        move_natural(key == AX_KEY_LEFT    ? AXM_LEFT
                     : key == AX_KEY_RIGHT ? AXM_RIGHT
                     : key == AX_KEY_UP    ? AXM_UP
                                           : AXM_DOWN);
        continue;
      }
      navigate_document(view->function_mode == 5 ? view->expression : view->answer,
                        view->function_mode == 5 ? &view->input_selection : &view->result_selection,
                        key);
    } else if ((key == AX_KEY_LEFT || key == AX_KEY_RIGHT || key == AX_KEY_UP ||
                key == AX_KEY_DOWN) &&
               view->function_mode == 6) {
      if (key == AX_KEY_UP && view->matrix_rows < AXD_MAX_MATRIX)
        ++view->matrix_rows;
      if (key == AX_KEY_DOWN && view->matrix_rows > 1)
        --view->matrix_rows;
      if (key == AX_KEY_RIGHT && view->matrix_columns < AXD_MAX_MATRIX)
        ++view->matrix_columns;
      if (key == AX_KEY_LEFT && view->matrix_columns > 1)
        --view->matrix_columns;
    } else if (key == AX_KEY_LEFT || key == AX_KEY_RIGHT) {
      view->replace_end = 0;
      if (view->natural)
        move_natural(key == AX_KEY_LEFT ? AXM_LEFT : AXM_RIGHT);
      else if (key == AX_KEY_LEFT && view->cursor)
        --view->cursor;
      else if (key == AX_KEY_RIGHT && view->cursor < strlen(view->expression))
        ++view->cursor;
    } else if (key == AX_KEY_UP || key == AX_KEY_DOWN) {
      if (result_pages &&
          (view->function_mode == 2 || (view->function_mode == 0 && result_pages > 1))) {
        if (key == AX_KEY_UP && view->answer_page)
          --view->answer_page;
        if (key == AX_KEY_DOWN && view->answer_page + 1u < result_pages)
          ++view->answer_page;
      } else {
        size_t count = view->function_mode == 4   ? view->command_history.count
                       : view->function_mode == 3 ? sizeof(math_kinds) / sizeof(math_kinds[0])
                       : view->function_mode      ? sizeof(functions) / sizeof(functions[0])
                                                  : strlen(characters);
        if (count)
          view->selected = key == AX_KEY_DOWN ? (view->selected + 1u) % count
                                              : (view->selected + count - 1u) % count;
      }
    } else if (key == AX_KEY_F2) {
      if (view->function_mode == 6) {
        select_matrix();
        continue;
      }
      if (view->function_mode == 5) {
        if (view->natural) {
          uint16_t selected =
              editor.selected_node == AXM_NONE ? math_tree.selected : editor.selected_node;
          axme_select_node(&editor, selected);
          view->function_mode = 0;
          view->selected = 0;
          message("Next input replaces the selection", "下一次输入将替换所选部分");
          continue;
        }
        if (!load_document(view->expression, &view->input_selection)) {
          message("Complete the expression before editing", "请先补全算式");
          continue;
        }
        size_t begin, end;
        if (axme_source_span(&document, view->input_selection, &begin, &end)) {
          message("Choose an original expression field", "请选择原算式区域");
          continue;
        }
        view->cursor = (uint32_t)begin;
        view->replace_end = (uint32_t)end;
        view->natural = 0;
        view->function_mode = 0;
        view->selected = 0;
        message("Next input replaces the selection", "下一次输入将替换所选部分");
        continue;
      }
      if (view->function_mode == 4) {
        if (!view->command_history.count) {
          message("No previous calculations", "暂无计算历史");
          continue;
        }
        if (view->notebook_available) {
          recall_notebook(0);
          continue;
        }
        if (view->command_history.preview_mask & (1u << view->selected)) {
          message("Complete history record unavailable", "完整历史记录当前不可用");
          continue;
        }
        unsigned natural = view->natural;
        eigen_snprintf(view->expression, CAS_EXPRESSION_BYTES, "%s",
                       view->command_history.entry[view->selected]);
        view->cursor = strlen(view->expression);
        view->natural = 0;
        view->replace_end = 0;
        view->input_selection = AXD_NONE;
        view->function_mode = 0;
        view->selected = 0;
        if (natural)
          natural_from_expression();
        message("Recalled expression", "已调出算式");
        continue;
      }
      if (view->function_mode == 2) {
        unsigned natural = view->natural;
        int parsed = load_document(view->answer, &view->result_selection);
        size_t bytes = strlen(view->answer);
        while (bytes && view->answer[bytes - 1u] == '\n')
          --bytes;
        if ((parsed && axme_extract(&document, view->result_selection, view->expression,
                                    CAS_EXPRESSION_BYTES)) ||
            (!parsed && bytes >= CAS_EXPRESSION_BYTES)) {
          message("Selection cannot be reused", "无法使用所选结果");
          continue;
        }
        if (!parsed) {
          /* The branch checked bytes against expression capacity before complete reuse. */
          // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
          memcpy(view->expression, view->answer, bytes);
          view->expression[bytes] = 0;
        }
        view->natural = 0;
        view->replace_end = 0;
        view->cursor = strlen(view->expression);
        view->input_selection = AXD_NONE;
        view->function_mode = 0;
        view->selected = 0;
        if (natural)
          natural_from_expression();
        message("Result copied to expression", "已复制结果到算式");
        continue;
      }
      if (view->function_mode == 3) {
        apply_template();
      } else if (view->function_mode) {
        apply_function(view->selected);
      } else if (view->natural) {
        view->function_mode = 3;
        view->selected = 0;
      } else {
        char s[2] = {characters[view->selected], 0};
        insert(s);
      }
    } else if (key == AX_KEY_F3) {
      if (view->function_mode == 4 && view->notebook_available) {
        if (view->command_history.count)
          recall_notebook(1);
        else
          message("No previous calculations", "暂无计算历史");
        continue;
      }
      if (view->function_mode == 2) {
        if (result_can_2d)
          view->result_text = !view->result_text;
        else
          view->answer_page = 0;
        continue;
      }
      if (view->replace_end > view->cursor) {
        /* Extents are bounded by the validated state and local capacity checks. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memmove(view->expression + view->cursor, view->expression + view->replace_end,
                strlen(view->expression + view->replace_end) + 1);
        view->replace_end = 0;
      } else if (view->natural) {
        int status = axme_backspace(&editor);
        if (status)
          editor_error(status);
      } else if (view->cursor) {
        /* Extents are bounded by the validated state and local capacity checks. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memmove(view->expression + view->cursor - 1, view->expression + view->cursor,
                strlen(view->expression + view->cursor) + 1);
        --view->cursor;
      }
    } else if (key == AX_KEY_F4) {
      tools_open = 1;
      tool_choice = view->function_mode;
    } else if (key == AX_KEY_F5) {
      return leave(CAS_UI_SAVE);
    } else if (key == AX_KEY_F1) {
      view->evaluation_mode = shifted ? CAS_EVAL_APPROXIMATE : CAS_EVAL_EXACT;
      if (view->natural) {
        int prepared = axme_solve(&editor);
        if (!prepared) {
          view->function_mode = view->selected = 0;
          message("Enter the unknowns, then Calculate", "填写未知量，然后计算");
          continue;
        }
        if (prepared != AXM_UNSUPPORTED) {
          editor_error(prepared);
          continue;
        }
        int status = axme_export(&editor, AXME_ASPEX_EIGENMATH, view->expression,
                                 CAS_EXPRESSION_BYTES, NULL);
        if (status) {
          editor_error(status);
          continue;
        }
        view->cursor = (uint32_t)strlen(view->expression);
        view->replace_end = 0;
        view->input_selection = AXD_NONE;
      }
      history_push(&view->command_history, view->expression);
      view->function_mode = view->selected = 0;
      calculating = 1;
      draw();
      return leave(display_failed ? AX_E_IO : CAS_UI_EVALUATE);
    }
  }
}
