#ifndef ASPEX_SDK_TEXT_H
#define ASPEX_SDK_TEXT_H
#include "aspex.h"

/* A small bitmap-text convenience for the 256 x 127 stock G0 surface.
 * The uppercase glyphs are shared with the original GraphPad example.
 * Supports A-Z and 0-9; other bytes advance by one blank character.
 * The caller borrows a managed surface and chooses the 0..7 shade. */
static inline void aspex_draw_text(const struct ax_api* api, void* surface, ax_i32 x, ax_i32 y,
                                   const char* text, ax_u32 shade) {
  static const ax_u8 letters[36][7] = {
      {14, 17, 17, 31, 17, 17, 17}, {30, 17, 17, 30, 17, 17, 30}, {14, 17, 16, 16, 16, 17, 14},
      {30, 17, 17, 17, 17, 17, 30}, {31, 16, 16, 30, 16, 16, 31}, {31, 16, 16, 30, 16, 16, 16},
      {14, 17, 16, 23, 17, 17, 15}, {17, 17, 17, 31, 17, 17, 17}, {31, 4, 4, 4, 4, 4, 31},
      {7, 2, 2, 2, 2, 18, 12},      {17, 18, 20, 24, 20, 18, 17}, {16, 16, 16, 16, 16, 16, 31},
      {17, 27, 21, 21, 17, 17, 17}, {17, 25, 21, 19, 17, 17, 17}, {14, 17, 17, 17, 17, 17, 14},
      {30, 17, 17, 30, 16, 16, 16}, {14, 17, 17, 17, 21, 18, 13}, {30, 17, 17, 30, 20, 18, 17},
      {15, 16, 16, 14, 1, 1, 30},   {31, 4, 4, 4, 4, 4, 4},       {17, 17, 17, 17, 17, 17, 14},
      {17, 17, 17, 17, 17, 10, 4},  {17, 17, 17, 21, 21, 27, 17}, {17, 17, 10, 4, 10, 17, 17},
      {17, 17, 10, 4, 4, 4, 4},     {31, 1, 2, 4, 8, 16, 31},     {14, 17, 19, 21, 25, 17, 14},
      {4, 12, 4, 4, 4, 4, 14},      {14, 17, 1, 2, 4, 8, 31},     {30, 1, 1, 14, 1, 1, 30},
      {2, 6, 10, 18, 31, 2, 2},     {31, 16, 16, 30, 1, 1, 30},   {14, 16, 16, 30, 17, 17, 14},
      {31, 1, 2, 4, 8, 8, 8},       {14, 17, 17, 14, 17, 17, 14}, {14, 17, 17, 15, 1, 1, 14}};
  if (!api || !api->pixel || !surface || !text || x < 0 || y < 0 || y > 120)
    return;
  while (*text && x <= 250) {
    ax_u32 index = 36;
    if (*text >= 'A' && *text <= 'Z')
      index = (ax_u32)(*text - 'A');
    else if (*text >= '0' && *text <= '9')
      index = 26u + (ax_u32)(*text - '0');
    if (index < 36)
      for (ax_u32 row = 0; row < 7; ++row)
        for (ax_u32 column = 0; column < 5; ++column)
          if (letters[index][row] & (16u >> column))
            api->pixel(surface, x + (ax_i32)column, y + (ax_i32)row, shade & 7u);
    ++text;
    x += 6;
  }
}
#endif
