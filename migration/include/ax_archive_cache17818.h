#ifndef ASPEX_ARCHIVE_CACHE17818_H
#define ASPEX_ARCHIVE_CACHE17818_H
/* Exact Rev17818 original SB a4173914004ca01b8104bda81a83042d4a3e4f8b036bc9384e23e040763bd934.
 * Rev19148 original 1eed3bed shares these addresses and the complete
 * acquire/request/release/lookup/drive instruction contracts. Its byte33
 * refcount helper differs only by the relocated identical IRQ-only helper.
 * Both profiles retain all live table/geometry/refcount checks; this static
 * equivalence is not a claim of actual empty-directory model acceptance.
 * cache initialization 10460c: +48 stride, +52 count, +56 44-byte table;
 * 108024 publishes 5a000000 | real index; 108110 releases byte33 refcount.
 * 10452a binds logical sector through actual drive metadata from 24f76.
 * These are read/acquire/release entries, not the adjacent write/flush APIs.
 */
#define AX_ARCHIVE_CACHE17818_GLOBAL 0x0001fd44u
#define AX_ARCHIVE_CACHE17818_DRIVE 0x00024f77u
#define AX_ARCHIVE_CACHE17818_ACQUIRE 0x00108365u
#define AX_ARCHIVE_CACHE17818_RELEASE 0x001083d9u
#define AX_ARCHIVE_CACHE17818_FAT_POINTER 0x0001f884u
#define AX_ARCHIVE_CACHE17818_FAT_TABLE 0x0001a6b4u
#define AX_ARCHIVE_CACHE17818_FAT_COUNT 0x00024064u
#endif
