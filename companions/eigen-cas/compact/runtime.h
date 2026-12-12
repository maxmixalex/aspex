/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_RUNTIME_H
#define EIGEN_COMPACT_RUNTIME_H
#include "aspex.h"
int cas_runtime_begin(const struct ax_api*);
/* Engine-only bounded allocation recovery. Never replays an expression. */
int cas_runtime_begin_engine(const struct ax_api*);
/* Consume one tick from the engine's shared allocation-recovery budget.
 * Call only after a failed allocation and all active API calls have returned. */
int cas_runtime_pressure_tick(void);
/* End only after all owned objects and borrowed callbacks have retired.
 * A nonzero return means allocator cleanup was required or failed. */
unsigned cas_runtime_end(void);
/* Supervisor-only exit result. Text must stay in application static storage
 * until Core has copied it; the optional provider revalidates the target. */
void cas_runtime_result_home(const char*);
#endif
