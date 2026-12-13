# Runtime 140 first use — actual model LCDs / 首次使用真实模型画面

These are existing Rev17818 model captures from a completed first-use run: create the default 32 MiB container, copy the official CAS package through ordinary USB, copy the app into Apps with the file browser, use the LOG key for 100 and obtain numeric 2, save and reopen the session, then return to the original system Home. The run subsequently completed the original system SAVE/OFF checks and closed normally.

这些画面取自已经完成的 Rev17818 模型首次使用流程：创建默认 32 MiB 容器，通过普通 USB 复制正式 CAS 包，在文件浏览器中将应用复制到 Apps，使用 LOG 键输入 100 得到数值 2，保存并重新打开会话，最后返回原厂 Home。该次运行随后通过原厂 SAVE/OFF 检查并正常关闭。

The four PNGs preserve the visible LCD crop pixel for pixel. The six-frame GIF selects chronological steps and adds captions outside the LCD. Its 11.2-second playback uses chosen display durations; it is not continuous video, real elapsed time, or a performance measurement. No screen content is redrawn or generated.

四张 PNG 原样保留可见 LCD 裁切像素。六帧 GIF 按实际先后顺序节选，标题位于 LCD 之外；11.2 秒播放时长为展示设置，不代表连续录像、实际耗时或性能测量。画面内容未经重绘或生成。

| File / 文件 | Actual content / 实际内容 |
|---|---|
| `first-use-settings.png` | Chinese Settings, follow original system / 中文设置，跟随原系统 |
| `first-use-apps.png` | Apps after copying CAS / CAS 复制后的 Apps |
| `first-use-log100.png` | LOG-key input and numeric result 2 / LOG 键输入与数值结果 2 |
| `first-use-reopened.png` | Session reopened with the saved expression and result / 保存的表达式与结果重新打开 |
| `first-use-model.gif` | Settings → Apps → result → save → reopen → original Home / 设置→应用→结果→保存→重开→原厂 Home |

`provenance.json` records the original capture hashes, steps and Guest timestamps, component identities, and report/session/closure hashes. The initial test action added an unnecessary right parenthesis and produced a syntax error; that failure remains in the original report and is not included in this short selection. The successful input then used the normal LOG template without the extra parenthesis.

`provenance.json` 记录原图哈希、步骤及 Guest 时间、组件身份与报告／会话／关闭记录哈希。最初测试操作多按一次右括号而出现语法错误，该失败保留在原始报告中，未选入短片；之后使用正常 LOG 模板、不追加多余括号，得到上述结果。

Scope: Runtime 140 (3.1.58), the recorded CAS components, and a Rev17818 model using the candidate SB RAM bootstrap. This is not a physical-device demonstration or a ROM-to-NAND cold boot, and it adds no allocator/module-release measurement. Save/reopen occurred in the same run; no additional cold-persistence test is claimed. The package contains no firmware, NAND, or raw logs.

范围为 Runtime 140（3.1.58）、记录中的 CAS 组件，以及通过候选 SB RAM 引导的 Rev17818 模型。本材料不代表实体机演示或 ROM→NAND 冷启动，也未新增分配器／模块释放测量。保存重开发生在同次运行，不宣称额外冷启动持久化验收。媒体文件不含固件、NAND 或原始日志。
