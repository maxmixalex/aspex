#ifndef ASPEX_SYNCHRONOUS_CPP_HPP
#define ASPEX_SYNCHRONOUS_CPP_HPP

#include "aspex_sdk.h"

#if __cplusplus < 201703L || defined(__cpp_exceptions) || defined(__GXX_RTTI)
#error "Use the explicit cpp17-sync-v1 application profile (C++17, no exceptions or RTTI)"
#endif

namespace aspex {
/* Ordinary new cannot return a usable object on OOM in this profile. Its
 * terminal path returns this application exit value through the C SDK entry.
 * It does not unwind C++ frames or run atexit/global destructors. Runtime
 * invocation ownership still reclaims memory and the C port closes streams.
 * Use new (std::nothrow) and explicit error returns for recoverable failure. */
inline constexpr int allocation_failure_exit = 125;
inline constexpr int contract_failure_exit = 134;
} // namespace aspex

#endif
