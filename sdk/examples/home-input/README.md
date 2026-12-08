# Send to the original Home input / 发送到原厂主页输入框

This **experimental** ordinary AXF offers `1/2` and waits for F1 **Send** or F6
**Cancel**. A supporting Core and Bootstrap copy the text while the app exists,
finish all application resources, unload the app and Core, then insert the copy
through the original Home input method. The user still presses the original
Enter or STO keys. It does not evaluate, assign a variable, or save an original
object automatically. The current frozen Runtime and CAS do not include it.

本例是独立的**实验程序**，显示 `1/2`，按 F1 发送、F6 取消。支持此能力的
Core 和 Bootstrap 会先复制文本，等应用资源、应用本身和 Core 全部退出后，
调用原厂 Home 输入方法填入空输入框。仍需用户自行按原厂确认或存储键；
程序不会自动计算、赋值或保存原厂对象。当前冻结的 Runtime 和 CAS 不含此功能。

The capability is optional: the AXF manifest deliberately does **not** require
`AX_CAP_HOME_INPUT`. Without it, the screen explains that a supporting Runtime is
needed; F1 has no effect and F6 exits normally. UIKit follows the Shell language
when native fonts are available, with an English ASCII fallback.

能力缺失时，界面会明确提示不支持，F1 没有副作用，F6 正常返回。UIKit 在原厂
字体可用时继承 Shell 的中英偏好，否则使用英文 ASCII 字体。

Build with the usual pinned SDK toolchain:

```sh
python apps/build.py --manifest sdk/examples/home-input/manifest.json \
  --out build/home-input-app --dist dist/home-input-app
```

This freestanding example links only the optional UIKit library and a bounded
byte-fill routine for compiler-generated aggregate initialization. It does not
link newlib startup, allocate application heap, create tasks or open files. Its
declared application stack is 4096 bytes. `output->value.input` points to static
app storage; never return a pointer to a local stack array.

Prerequisites and failure behavior are specified in
[the experimental exchange contract](../../../docs/development/original-home-input.md).
The checked host and compiled-ARM fixtures establish ownership and cancellation,
**not original-OS or physical-device acceptance**. Do not install an experimental
firmware on a device on the strength of those fixtures.
