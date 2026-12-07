# Optional SDK example / 可选 SDK 示例

Build from the SDK root:

在 SDK 根目录编译：

```sh
python apps/build.py --manifest sdk/examples/optional-libraries/manifest.json \
  --out build/optional-example --dist dist/optional-example
```

Copy `optional-sdk-0.1.0.axf` through USB to any directory in Aspex, eject the
volume, and RUN the file. **F1** advances through fraction, power, root, matrix,
integral and summation layouts; **F6** or **ON** returns to the Shell. The mixed
language/supplementary-character conversion is checked byte for byte before
drawing. Its ASCII status is not a demonstration of original Chinese fonts.

通过 USB 将 AXF 复制到 Aspex 任意目录，安全弹出后选择 RUN。**F1** 依次显示
分数、乘方、根式、矩阵、积分及求和布局；**F6** 或 **ON** 返回 Shell。绘制前
会逐字节校验含中文和补充平面字符的转换往返；ASCII 状态文本并不代表原厂
中文字体验收。

The Gray8 image is application-owned; the ABI 1.7 adapter emits runs of equal
logical shade as horizontal lines. This is a portable library example, not a
hardware gray-level or throughput claim. No files, original objects, hardware
registers or persistent settings are modified. The manifest selects three
optional static libraries and requests a 16 KiB application stack.

Gray8 图像属于应用；ABI 1.7 适配层将连续相同逻辑灰度的像素合并为水平线段。
此示例展示可移植库，不作为硬件灰度或吞吐量结论。它不修改文件、原厂对象、
硬件寄存器或持久设置。manifest 选择三个可选静态库并申请 16 KiB 应用栈。

See [library contracts / 库契约](../../optional-libraries.md) for limits and
verification boundaries. A built AXF is not automatically an original-OS or
physical-device acceptance result.
