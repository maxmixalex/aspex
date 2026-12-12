# CAS: actual model LCD captures / 原厂模型 LCD 实录

These are selected LCD states from the original Rev17818 OS running in the model with the Core137 verification candidate. They are component evidence, not physical-device photographs or acceptance of the final Core140 combination.

这些素材来自 Rev17818 原厂系统模型与 Core137 验证候选的真实 LCD 状态，用于展示已验证的 CAS 组件；不是实体机拍摄，也不是最终 Core140 组合验收。

| File / 文件 | State / 内容 |
| --- | --- |
| [fraction-exact-zh.png](fraction-exact-zh.png) | Natural fraction, exact 1/3 / 自然分式精确结果 |
| [fraction-decimal-zh.png](fraction-decimal-zh.png) | Decimal 0.3333333333 / 同一分式近似结果 |
| [draft-restored-zh.png](draft-restored-zh.png) | Unfinished editor and previous result restored / 未完成草稿与上一结果恢复 |
| [eigenvectors-zh.png](eigenvectors-zh.png) | eigenvec(((2,0),(0,3))) / 二维特征向量结果 |
| [gamma-zh.png](gamma-zh.png) | Gamma(0.5) = 1.772453851 |
| [fraction-exact-to-decimal-sampled.gif](fraction-exact-to-decimal-sampled.gif) | Sampled exact-to-decimal transition / 精确到近似的时间采样播放 |

PNGs are 512×256 pixel crops of the recorded LCD, without resizing or retouching. The GIF uses five recorded snapshots and Guest-clock intervals rounded to 10 ms; identical states are coalesced. Its 8.95 s duration includes an additional 1 s hold on the last frame. It is sampled-state playback, not continuous video; no frames were interpolated.

PNG 为原始 LCD 的 512×256 像素裁切，没有缩放或改绘。GIF 使用五张已有截图，按 Guest 时钟间隔取整至 10 毫秒，并合并相同状态；总长 8.95 秒，末帧另加 1 秒展示停留。它不是连续录像，没有补帧。

The fraction images and GIF come from the passed math prefix of r4; a later observer failure remains recorded. The separate r5 run restored the draft and completed normal SAVE/OFF. Advanced-r3 independently completed the displayed advanced calculations and normal SAVE/OFF. These runs must not be described as one complete passing run.

分式图片与 GIF 来自 r4 已通过的数学前缀，其后观察器失败记录仍然保留；r5 独立完成草稿恢复与正常 SAVE/OFF。Advanced-r3 独立完成所示高级数学计算与正常 SAVE/OFF。不能将这些阶段合称一次整体通过。

CAS component identity / CAS 组件身份 (SHA-256):

- `eigen-cas.axf`: `a2465f915106360358c74f1b3a416ecbc8dda16fce96381b9c56ee5c8c970786`
- Build receipt binding the application and 28 modules / 绑定应用及 28 个模块的构建记录: `0ff3f351bdd10a52f2dd3fb729888097be782d40a8e78fe59c29da08bd066bdd`

[provenance.json](provenance.json) records media dimensions and SHA-256 values, plus source capture, report and session hashes. It contains no private absolute paths, NAND images or user-data records.

[provenance.json](provenance.json) 仅记录媒体尺寸、SHA-256 及源截图、报告、会话哈希，不包含私有绝对路径、NAND 镜像或用户数据记录。
