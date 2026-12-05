# Aspex

**面向 HP 39gII 原厂操作系统的 ARM 原生应用平台。**

[English](README.md) · [构建](docs/building.md) · [安装](docs/installation.md) · [SDK](sdk/README.md) · [兼容性](docs/compatibility.md)

Aspex 接续已有 C03、AXF、原厂系统服务适配和 ASPEXGFX 的工程成果，将平台分为三个独立构建的部分：固件中的小型兼容引导层、可独立更新的 AXRT Runtime，以及独立分发的 AXF 应用。图形应用通过原厂 Apps Catalog 启动；`ASPEX(id,a,b)` 保留为 HP PPL 的原生函数调用接口。

当前开发目标为 **Rev 19148 原厂 ARM 固件与维护后的 EmuGII 模型**。项目处于研究阶段。真实硬件的 ROM/OTP 接受条件、物理更新与恢复，以及 Rev 17818 的二进制兼容性，必须分别验证，不能从模拟器结果推定。具体已通过项目与未通过项目见[验收记录](docs/acceptance.md)。

## 构建

需要 Linux x86-64、Python 3.12 或更新版本、主机 C 编译器及 ARM GCC。固定版本的交叉编译器通过带版本和 SHA-256 的 Debian 包获取并解压到项目私有目录。

```sh
git clone https://github.com/maxmixalex/aspex.git
cd aspex
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
make build
make test
```

默认构建不需要 HP 固件，输出引导层、独立 Runtime、示例应用及安装源文件。主机依赖、单独构建应用、可选原厂固件集成和 EmuGII 源码重建步骤见[构建文档](docs/building.md)。

## 应用与开发

GraphPad 提供原生画布、光标绘图、擦除、撤销和持久化保存，使用公开的图形、键盘、文件及内存服务。其他示例覆盖数值对象返回、资源清理、应用私有文件和基于 newlib 的标准 C `main`、分配及 stdio。

原厂 Apps 中的启动、保存、冷启动读回和正常退出已有实际运行证据。原厂 SAVE 可创建同一应用包的具名工作区；更新同步每个副本的版本、图标和状态，并保留各自的笔记与关联 Program。验收记录明确绑定实际运行的 Runtime、AXF 和模拟器版本。

Runtime 和应用使用独立的暂存、双版本文件和校验日志。移除外部 Runtime 时保留兼容引导层、普通用户数据、应用包及应用私有数据；恢复 Runtime 不需要回滚完整 NAND。彻底恢复纯原厂固件则涉及持久化扩展对象的迁移，不能与保留数据的 Runtime 卸载混为一谈。

Runtime 2.0.3 将包事务和应用写文件关闭接入原厂文件缓存与 NAND 映射提交。安装结束后，还通过原厂 Program Catalog 执行最终存储同步回执。验收记录分别说明原厂调用返回、冷启动文件恢复及尚未验证的真实 flash 条件。

## 仓库边界

本仓库保存维护所需的源码、构建工具、测试、文档、依赖版本和许可证。它不包含 HP 原厂固件、集成固件、NAND 状态、完整第三方工程、工具链压缩包、构建缓存或原始运行轨迹。EmuGII 以固定上游提交和补丁系列维护。

Aspex 自有源码保留已有 [MIT 许可证](LICENSE)。EmuGII/QEMU 补丁、新版 C SDK 使用的 newlib/libgcc 以及解包辅助代码分别遵循其原有许可要求，详见 [THIRD-PARTY.md](THIRD-PARTY.md)。

项目参考 Ndless、arTIfiCE 和 HP-GCC / ARM Toolbox 的架构与开发体验，基于 EmuGII/QEMU 进行原厂系统研究。Aspex 是独立项目，与 HP 无隶属关系。
