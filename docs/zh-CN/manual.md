# Aspex 3.0 Shell 手册

原厂 Apps 中的唯一 **Aspex** 入口和 **ALPHA + APPS** 都进入内置 Shell。
Runtime 在应用运行期间保持常驻；应用返回后恢复当前目录和选中项。
在 Shell 主界面按 ON/C 返回原厂 OS。

## 显示与按键

屏幕显示标题、FAT 剩余空间、`ASPEX:` 路径、Name/Type/Size 列、图标、
选中行、多选标记和滚动条。选中 AXF 可显示其实际元数据图标，详情显示更大缩略图。

| 按键 | 操作 |
|---|---|
| 上 / 下 | 移动选择，必要时跨页 |
| 左 | 父目录 |
| 右 / ENTER | 打开目录、运行 AXF、更新 AXRT 或预览文件 |
| `+` / `−` | 下一页 / 上一页 |
| ALPHA | 切换当前项的多选标记 |
| SHIFT / F6 MORE | 切换软键页 |
| DELETE | 确认删除当前项或已标记项目 |
| ON/C | 主界面退出；对话框内取消或返回 |

七行缓存不限制目录条目总数。排序始终把目录放在前面，支持名称、类型、
文件大小升序和修改时间从新到旧。

## 六软键菜单

| 页 | F1 | F2 | F3 | F4 | F5 | F6 |
|---|---|---|---|---|---|---|
| 1 | OPEN / RUN / UPDATE | MARK | COPY | MOVE | MENU | MORE |
| 2 | PASTE | RENAME | DELETE | MKDIR | TREE | MORE |
| 3 | SORT | DETAIL | VIEW | DISK | EXIT | MORE |

MENU 还提供 MARK ALL 和 CLEAR MARKS。多选标记属于当前目录。
COPY/MOVE 保存已标记项目，未标记时保存当前项目；进入目标目录后 PASTE。
目标重名时保留已有文件并报错，不会静默覆盖。递归复制中途失败可能留下部分新目录，
源文件仍保留；重试前先检查目标。

DELETE 需要确认，并包含目录内容。RENAME/MKDIR 打开名称编辑器。
按 ALPHA 再按实体字母键，数字可直接输入；可见字符表支持常用字母和标点。
方向键选择，ADD 插入，DEL 删除，CASE 切换大小写，CLEAR 清空，OK/ENTER 接受，
BACK 取消。名称仍需符合 FAT 限制。

TREE 是分层目录选择器：OPEN 进入分支，UP 返回父级，ROOT 到根目录，
PREV/NEXT 翻页，USE 采用当前目录，ON/C 取消选择。

## 运行、详情与预览

RUN 直接验证并加载选中的 AXF，文件可位于任意可访问 FAT 目录。
返回时清理该应用的句柄、内存和代码映像，再恢复 Shell。
加载失败或非零返回值会显示在界面上。

DETAIL 显示实际文件大小、FAT 修改时间及可用的名称、版本、图标和兼容需求，
不会为了查看详情而执行 AXF。VIEW 按换行和行宽预览文本，非 ASCII 字节显示为点。
PREV/NEXT 翻页，TOP 返回开头，BACK 关闭预览。

## 磁盘与更新

DISK 提供 USB 传输、容量和原厂可用空间、新建、扩容；配置原生迁移时还提供
RETRY DATA MIGRATION。真正首次缺盘时先选择默认 32 MiB、16、64 MiB 或自定义整数
MiB，确认后才创建；取消后 RUN 保持禁用，仍可使用文件／磁盘工具并重试。已有卷
不会弹出容量选择。尚存或损坏的迁移／清理记录会阻止 CREATE，应恢复原卷后重试。
扩容保留文件，空间不足时明确失败，不会谎报新容量。

USB 期间 FAT 卷由电脑独占；先在电脑安全弹出，再继续设备侧操作。
异常断开产生的脏卷需要检查/修复后才能恢复正常写入。

选中 AXRT 并确认 UPDATE 后，系统验证并事务提交非活动 Runtime 存储槽。
当前会话继续使用已加载版本；退出再进入 Aspex 才激活更新。
Bootstrap 另保留不可变恢复 Runtime。

原生准备/迁移失败时，Shell 显示原文件保留，阻止 RUN，但继续开放文件和磁盘工具。
可在 DISK 重试；成功新建/扩容也会自动重试。参见[部署](deployment.md)
及 [3.0 验收记录](../acceptance/3.0.0.md)。
