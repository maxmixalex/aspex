/* Host adapter-contract shim only. Target builds use actual newlib headers. */
#ifndef ASPEX_TEST_REENT_H
#define ASPEX_TEST_REENT_H
struct _reent
{
    int _errno;
};
#endif
