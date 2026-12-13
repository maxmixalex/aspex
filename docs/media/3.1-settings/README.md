# Settings, Unicode and storage / 设置、Unicode 与容量

These are actual LCD captures from the original Rev19148 ARM operating system
running in the maintained model. They are not physical-device photographs.
The captures use the optional original-font/display provider. The default
Runtime profile still has an English ASCII fallback.

以下画面来自维护中的模型内实际执行的 Rev19148 原厂 ARM 操作系统，不是实体机照片。
截图使用可选原厂字体／显示服务；默认 Runtime 配置仍保留英文 ASCII 回退。

## Languages and saved preferences / 语言与已保存设置

![Follow original language, explicit English, Chinese and two volume bars](languages-settings.gif)

The six states show Follow original OS, explicit English, the saved English
browser, explicit Simplified Chinese, two volume bars, and the saved Chinese
browser. CPU load, battery and clock remain visibly unavailable. Selecting
Follow was observed; changing the original OS language itself was not part of
this run.

六幅画面依次为跟随原厂语言、独立英文、保存后的英文浏览器、独立简体中文、双卷容量条，
以及保存后的中文浏览器。CPU 负载、电池和时钟继续明确显示不可用。本次观察了“跟随原厂”
选项，没有在原厂设置中切换系统语言。

## Unicode and capacity / Unicode 与容量

![Long Unicode filename and text preview](unicode.gif)

The long Chinese filename is shortened at a character boundary to fit the
measured pixel width. The text preview includes Chinese, Latin and Greek text.
These files were copied through USB; this does not establish non-ASCII keyboard
input or an original-OS input-method integration.

长中文文件名按像素宽度、在字符边界截断；文本预览包含中文、拉丁文字和希腊文字。
文件通过 USB 复制，本记录不证明非 ASCII 键盘输入或原厂输入法接入。

![Separate Aspex and original-storage capacity pages](capacity.gif)

The Aspex page shows 32,768 KiB total, 3,248 KiB used and 29,520 KiB available in
this particular seed. The original-storage page shows 99,264 / 34,928 / 64,336
KiB. The Aspex container is already part of original storage use: do not add
the totals or the used amounts. Historical containers, backup allocations and
protected headroom are not individually measured by this page; that limitation
appears on the actual LCD.

本次种子中 Aspex 卷总量为 32,768 KiB，已用 3,248 KiB，可用 29,520 KiB；原厂存储页
分别为 99,264、34,928、64,336 KiB。Aspex 容器已经包含在原厂存储占用中，不能把两组
总量或已用量相加。页面尚未单独测量历史容器、备份占用和保护余量，实际 LCD 已注明。

## Cold start and Runtime update / 冷启动与 Runtime 更新

![Persisted Chinese settings before and after update and USB](cold-update.gif)

A separate process cold-started the saved NAND, performed an ordinary Runtime
update and completed two USB sessions with the new Runtime. The Chinese and
dual-bar preference record stayed identical at each independently checked
readback. Three Settings captures before/after update and final USB have the
same G0 hash. The GIF selects the cold Settings view, the new Runtime browser
after USB, and the final Settings view; it does not simulate an update animation.

另一独立进程从正常保存的 NAND 冷启动，执行普通 Runtime 更新，并在新 Runtime 下完成
两次 USB 会话。各次独立读回的中文／双卷容量条配置记录保持一致；冷启动、更新后及最后
一次 USB 后三幅设置页的 G0 哈希一致。GIF 选择冷启动设置页、USB 后的新 Runtime 浏览器
和最终设置页，没有制作或模拟更新动画。

## Evidence and reproduction / 证据与重建

- [Exact source frames, audit identities and settings record hashes](sources.json)
- [Rendering receipt](render.json)
- [Run scope and persistence checks](../../acceptance/settings-3.1.md)

All 13 selected LCDs preserve the 256 × 127 logical pixels at exact 2× scaling.
The shared renderer verifies source SHA-256, the independently checked G0/LCD
match, every scaled pixel, reopened GIF RGB values and 2,500 ms holds. Those
holds are presentation timing, not real-time footage or a frame-rate result.

13 幅选用 LCD 保留 256 × 127 逻辑像素，严格放大 2 倍。共用重建脚本检查源 SHA-256、
独立 G0/LCD 核对结果、全部放大像素、重开 GIF 后的 RGB 值及每幅 2,500 毫秒停留。
固定停留仅用于展示，不是实时录像或帧率测量。

```sh
python tools/render_model_gallery.py \
  --source docs/media/3.1-settings/source \
  --manifest docs/media/3.1-settings/sources.json \
  --out build/settings-media-review
```

Proprietary firmware, NAND and complete execution journals are not included in
the public repository. Later Runtime candidates require their own applicable
acceptance; these records do not complete physical-device or release validation.

公开仓库不包含专有固件、NAND 或完整执行日志。后续 Runtime 候选需要自己的适用验收；
这些记录不等于实体机或正式发行验收完成。
