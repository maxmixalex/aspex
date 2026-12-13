/* SPDX-License-Identifier: MIT. HP 39gII packed LCD palette. */
#ifndef ASPEX_LCD_H
#define ASPEX_LCD_H

/* The current original-OS packed mode has four uniform output levels. These
 * are encoded values, not consecutive intensity indices. In the packed
 * 3/3/2 format the first two
 * pixels accept 0/2/4/7; the third stores the same value shifted right once.
 * Codes 1/3/5/6 are reserved in the first two positions and must not be used
 * as raw panel colors. The original 3-bit storage is not eight LCD levels. */
#define AX_LCD_WHITE 0u
#define AX_LCD_LIGHT 2u
#define AX_LCD_DARK 4u
#define AX_LCD_BLACK 7u
#define AX_LCD_LEVELS 4u

#endif
