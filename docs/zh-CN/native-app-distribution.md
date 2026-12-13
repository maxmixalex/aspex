# Aspex 3.0 应用分发

分发独立 `.axf` 和所需外部资源。Runtime 直接加载选中的 FAT 文件；原厂 Apps 中
只有一个 **Aspex** 入口。Shell 内置于 Runtime，不依赖另一个管理器 AXF。

```sh
poetry run python apps/build.py --out build/apps --dist dist/apps
poetry run python runtime/tools/axf.py verify dist/apps/hello-world-3.0.0.axf
```

正常构建产生 GraphPad、Standard C、Hello World、Tally 四个 3.0.0 AXF，以及
System Information 和 Bounded Benchmark 两个 0.1.0 AXF。
`--include-test-fixtures` 另外生成仓库合同测试使用的旧数值示例，公共平台打包器会
排除它们。正常分发不再生成 `.axapp`、`.hpapp`、PPL 载体或安装 Program。

在 Shell 的 USB 模式中把 AXF 复制到 `/Apps`，把资源复制到 `/Resources`，安全
弹出后按 **RUN**。其他支持目录中的 AXF 也可以直接运行。Standard C 需要把
`apps/resources/sdk.txt` 原样复制到 `/Resources/sdk.txt`，并生成另一个外部大资源：

```sh
poetry run python apps/generate_resources.py --output build/resources/sdk-large.dat
```

将输出复制到 `/Resources/sdk-large.dat`。生成器拒绝覆盖已有文件；确定性的
1 MiB + 513 字节输出仍为独立普通资源，不嵌入 AXF。

更新时保持 app ID，私有文件位于 `/Data/<八位大写十六进制 ID>/`；移动、重命名或
替换 AXF 不改变此目录。已发布的 ID/版本不能对应不同字节。删除 AXF 不自动删除
用户数据。Shell 粘贴和重命名拒绝覆盖已有目标；可先采用新文件名，确认后再删除旧
文件。USB 主机替换遵循主机文件操作语义，应用运行期间不能同时主机挂载。

AXF 校验检查格式、ARM 重定位、API、内存声明和校验和，不代表发布者签名或本机
代码安全沙箱。Runtime 使用单独的 `.axrt` 更新：在 Shell 检查并确认 UPDATE，
完成非活动银行写入、回读和日志提交后，退出并重新进入 Aspex 才激活新版本。
Bootstrap 中的不可变恢复 Runtime 不依赖公共 FAT 文件及可变银行。

[2.x 原厂 App 封装记录](../history/2.x/zh-CN/native-app-distribution-2.x.md)保留用于迁移分析，不属于
3.0 常规分发路径。[部署](deployment.md)和[兼容性](compatibility.md)说明当前验证
范围；实体机原生部署尚未验收。
