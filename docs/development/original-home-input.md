# Experimental original Home text exchange

This optional Rev19148 path transfers short ASCII text to the **empty original
Home input** after a Shell-launched application exits. It leaves evaluation and
STO to the user. It is an experimental paired build, disabled by default, and
has no original-OS or physical-device acceptance yet. It is not scalar assignment,
clipboard ownership, a queued editor event, or a replacement original-object API.

## Why this native boundary

Static analysis found that the ordinary original text event copies a UTF-16
string synchronously. Given an existing empty buffer and **capacity greater than
text length plus one**, it does not enter the original allocator. Equality is
insufficient: the original implementation reallocates at equality. The default
32-unit buffer therefore admits at most 30 ASCII characters.

The original scalar constructor can fall back from its fixed object pool to the
throwing allocator; the latter enters original error/save/restart handling. A
status-returning allocation alone does not confer original object identity.
The scalar setter's conversion branch can release its old root before creating
a replacement. These paths do not establish failure-atomic assignment, so this
feature uses neither constructor nor setter and never writes private object memory.

The native adapter reads the current manager descriptor, G0 identity, exact shared
input widget, parent, focus, vtable/handler, existing buffer, capacity and zero
cursor/scroll state. It also fingerprints the five native functions on the copy
path. Home is checked explicitly; sharing the widget with another view is not
sufficient. It never changes focus, switches views, clears text or supplies an
Enter/STO event. The full firmware identity gate in the firmware builder remains
required. Pointer ownership comes from this fixed original profile, not arbitrary
application-supplied original pointers.

Single `+`, `-`, `*`, `/`, `^` and the two-character `^2` are rejected because
the original method can prefix those native keystroke tokens with `Ans`. Empty
strings, control characters, non-ASCII text and more than 30 characters are also
rejected. Ordinary `-42`, `1/2` and `2^2` are preserved exactly.

## Lifetime and compatibility

1. The application checks `AX_CAP_HOME_INPUT`, retains its result durably if
   needed, and returns `AX_OK` with `AX_RESULT_HOME_INPUT` and a NUL-terminated
   pointer to still-live static or owned application storage. The ARM result
   record remains eight bytes. A local stack-array pointer is invalid.
2. Core validates the optional Bootstrap 1.6 tail and descriptor, then asks it to
   copy the text into the Bootstrap caller's 68-byte state. No heap allocation is
   added. The original input is only inspected at this point.
3. Core ends the child scope, including task cleanup, unloads the application,
   releases the deferred Shell snapshot, ends the parent scope and synchronizes
   storage. Busy ownership retains the frame and continues bounded native waits;
   it never authorizes premature unload. Any reported cleanup/sync failure
   prevents the READY result. A failed app can return to the Shell; a later
   capture replaces the abandoned pending copy.
4. Bootstrap receives the READY marker, releases the complete Core allocation,
   and rechecks the native Home/input state. Only then does the original method
   copy the text. No application/Core pointer or callback survives. A changed
   focus/input or insufficient capacity cancels without changing the input and
   shows an explicit message, rather than entering Runtime recovery.

Bootstrap 1.5 retains its 44-byte advertised prefix. The experimental build uses
ABI 1.6/48 bytes and capability 64; the home descriptor is provided only for
ordinary Shell dispatch. Core never advertises the app capability with an older
ABI, short prefix, absent capability, null/short descriptor or missing capture
function. No original setting is changed. Default builds do not link the new
native adapter or advertise the capability.

Build both experimental sides explicitly; do not mix their receipts with frozen
release candidates:

```sh
python bootstrap/build.py --out build/home-bootstrap --experimental-home-input
python integration/build_runtime.py --out build/home-core --dist dist/home-core \
  --version 0x30118 --experimental-home-input --experimental-services \
  --experimental-threads --experimental-objects --experimental-hardware \
  --instruction-set arm-thumb-v5tej --optimize-size z --lto --split-shell
```

The initial isolated paired Core image was 93,880 bytes plus 328 bytes BSS, requesting
94,279 bytes with header/alignment: **24 pages**, 71 bytes above the 23-page
boundary. The earlier frozen 23-page Core requests 94,055 bytes. The optional portable
tail validation is Thumb code; no original call boundary was relaxed to obtain
this measurement. The combined `0x30118` candidate now includes the Shell USB
presentation and requests **94,199 bytes, 23 pages**, after compacting the
resident error mapping and fallback text. See [the measured combined
budget](usb-shell-presentation.md#combined-home-input-candidate). Neither
measurement substitutes for acceptance of the actual changed binary.
Bootstrap text storage is on the existing foreground stack, with no mutable BSS.

## Maintained bounded checks

```sh
python -m unittest tests.test_home_input tests.test_catalog_control
python bootstrap/tests/check_runtime_gate.py --build-dir build/home-bootstrap-default \
  --out build/home-bootstrap-default/runtime-contract.json
python bootstrap/tests/check_runtime_gate.py --build-dir build/home-bootstrap \
  --out build/home-bootstrap/runtime-contract.json
python bootstrap/tests/check_home_input_arm.py build/home-bootstrap \
  --output build/home-bootstrap/home-contract.json
```

ASan/UBSan tests use actual truncated API objects and exercise borrowed-source
destruction, strict capacity boundaries, invalid text, repeated capture, all
negative inspection/cleanup outcomes and the capability-absent UI. The compiled
Bootstrap ARM/Thumb fixture verifies copy-before-unload, commit-after-unload,
stack/register preservation and no extra allocation. Its Runtime return and
native editor are explicit boundary mocks: no original firmware executes.
The full 24-case loading/update/rollback gate runs on both Bootstrap ABI 1.5
and the optional ABI 1.6. It binds the binary hash, build receipt, compiled
feature and exact ABI extent; the optional Shell capability and stack-owned
descriptor are checked without weakening the older prefix assertions.

Before product integration, a healthy original-OS run must verify the exact
compiled pair and AXF: original Home input remains unchanged for nonempty input,
non-Home focus, cancel and cleanup failure; success shows exactly `1/2` after all
owners unload; original Enter/STO remains user-controlled; original values and
normal OFF remain intact. CAS integration is deferred until that boundary passes.

## 中文说明

本实验只在应用、任务与 Core 全部退出后，把最多 30 个 ASCII 字符交给原厂
Home 的空输入框。它不会自动计算或赋值，不会直接写原厂对象，不依赖 PPL。
必须同时确认 Home 页面、共享输入控件的父对象和焦点、合法缓冲区及严格容量
余量；已有输入、其他页面或焦点变化均拒绝，绝不清空或覆盖用户未提交的输入。

应用必须先检查可选能力，返回的字符串在 Core 复制之前保持有效；退出过程
只要清理、任务结束或同步失败，就不提交。Bootstrap 在 Core 卸载后再次检查，
再调用原厂同步复制方法。旧 Bootstrap 不广告能力，无需更新原厂设置。

主机与独立 ARM fixture 已覆盖所有权和取消逻辑，但不能代替原厂系统验收。
当前实验 Core 明确需要 24 页，正式冻结的 23 页候选保持不变。需先完成真实
原厂输入与正常关机验收，再决定接入 CAS 和最终内存预算。
