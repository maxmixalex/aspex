# Aspex SRAM reader: development review / 开发审阅

This kit is a concrete, software-tested candidate for **read-only NAND
acquisition**, not a physically accepted recovery tool. Its host tests, GPMI/USB
register contracts and linked ARM926 instruction tests pass. No physical
calculator, USB transfer, ROM image-policy acceptance, or power-cycle return has
been verified with this payload. The outstanding physical boundaries below must
be reviewed before the first download.

For Windows, a separate [descriptor-only preflight package](PREFLIGHT_GUIDE.md)
can collect original-HP and ROM HID capabilities without downloading this
payload. That package does not add Windows acquisition support to this kit.

此包用于审阅只读 NAND 采集候选实现。主机、寄存器及 ARM926 指令测试已通过；
实体 USB、ROM 镜像策略、读时序和断电返回原系统尚未验证。不能据此承诺实机可用。

## Host and contents / 主机与内容

The implemented development workflow is **Linux x86_64 with CPython 3.12 or
3.13** and the system `libusb-1.0` runtime. Those Python versions passed the
software tests on Linux. The physical libusb backend remains unaccepted.
Windows, macOS, WSL USB forwarding and virtual-machine USB passthrough have no
acceptance evidence or supported setup procedure in this kit.

Prebuilt acquisition needs only `cryptography==50.0.0` as a Python dependency.
The kit includes its SB parser and JSON helpers; it does not require another
Aspex checkout, an HP updater, an old firmware Kit, or an ARM compiler.
Rebuilding additionally needs `pyelftools==0.33` and the project's pinned ARM
GCC 14.2.1. Instruction tests additionally need `unicorn==2.1.4` and a host C
compiler with ASan/UBSan. Native ARM builds use no proprietary firmware input.

已验证的软件环境为 Linux x86_64、Python 3.12/3.13。预编译采集工具只需
libusb-1.0 和 requirements-host.txt 中的 cryptography；不需要旧版固件包。
Windows/macOS/虚拟机 USB 转发目前不在已验证范围。

The archive contains:

- `payload/`: exact SB, ELF, binary, map and build receipt; entry/load address
  `0x10000`, SRAM reservation `0x10000..0x1ffff`, upper 8 KiB stack.
- `hardware/reader/`: all target/host source, reference URLs and MIT USB notice.
- `firmware/sb_gate.py`, `tools/json_data.py`: complete host import dependencies.
- `tests/test_reader_host.py`: software tests which do not open physical USB.
- `kit.json`: member hashes, build ID and explicit unverified physical flags.

Keep at least **300 MiB** free for the two 132 MiB captures, plus logs and the
kit. The two passes are separate reads, not copies of one acquired file.

## Prepare without a calculator / 先完成离线检查

Extract the archive and enter `aspex-reader-dev`. On a Linux host with Python
3.12/3.13, venv support, libusb-1.0 and `lsusb` installed:

```sh
python3 --version
python3 -m venv .venv
.venv/bin/python -m pip install -r hardware/reader/requirements-host.txt
.venv/bin/python -m unittest discover -s tests -p test_reader_host.py -v
.venv/bin/python -m hardware.reader verify --manifest payload/build.json
```

For a Debian/Ubuntu host, the system packages providing the USB runtime and
enumeration utility are `libusb-1.0-0` and `usbutils`; the Python interpreter
must still satisfy the version above. No kernel driver replacement is provided.
A Linux device-access error must be resolved for the explicitly selected device;
do not install a broad world-writable USB rule or switch to an updater.

`verify` checks canonical SB commands and hashes without loading libusb or
opening a device. Its success is format consistency, not an HP signature.
The ROM image contains exactly a bounded SRAM LOAD and a JUMP. Physical OTP
policy may reject its public zero-key format; rejection ends the experiment.

## ROM entry: documented, not our physical verification / ROM 进入来源

The pinned upstream [ExistOS HP39gII README, commit
af6233575451e3a6420320223734e35674069d54](https://github.com/ExistOS-Team/ExistOS-For-HP39GII/blob/af6233575451e3a6420320223734e35674069d54/README.md)
documents this sequence in its generic-install and OSLoader-RAM sections:
disconnect power, remove all batteries, hold **ON/C**, then attach USB to the
computer. It identifies the resulting ROM HID device as **066f:3770**.

This establishes a source for the sequence; we have not observed it on the
user's calculator. Do not run that project's subsequent OSLoader/EDB installation
commands. Those are firmware installation steps and are outside this read-only
workflow. The original HP updater is also excluded: observed updater
initialization can program or erase NAND before a requested host write.

上游固定提交明确记载：完全断电、移除所有电池、按住 ON/C 后连接 USB，
预期枚举为 066f:3770。这里有文档来源，但没有我们自己的实体按键验收。
仅审阅其 ROM 进入步骤；不要执行该教程后续 OSLoader、EDB 或原厂更新程序。

After an agreed first-entry observation, enumerate only; no payload is sent:

```sh
lsusb -d 066f:3770
```

Record the actual decimal bus and device address from the result. Stop if the
identity is absent or differs. The payload does not initialize an LCD, so a blank
screen alone proves neither ROM entry nor reader execution.

## One restricted SRAM download / 单次受限 SRAM 加载

The following variables must be set to the values actually observed, not to
example numbers. The CLI rejects missing or out-of-range selectors.

```sh
ROM_BUS=observed_bus
ROM_ADDRESS=observed_address
.venv/bin/python -m hardware.reader download \
  --manifest payload/build.json --bus "$ROM_BUS" --address "$ROM_ADDRESS" \
  --out rom-download.json
lsusb -d 1209:0001
```

The host sends only ROM BLTC download command 2, report-2 chunks of 48 payload
bytes, and checks BLTS signature, transaction tag, zero residue and success.
A timeout, partial transfer or rejected status ends the download. There is no
alternate arbitrary-memory command or updater fallback.

The reader should re-enumerate as private-test HID **1209:0001**. That PID is
not globally unique; the host additionally checks the exact device descriptor
and build ID. Re-read the bus/address after enumeration; the ROM address must
not be reused by assumption. A successful download receipt alone does not prove
execution. Failure to enumerate or answer INFO remains a failed physical test.

设为实际观测的总线/设备号后才能运行。加载只允许 BLTC 命令 2 和审阅过的
SRAM 镜像。重新枚举后必须重新记录地址；1209:0001 还需精确描述符和 build ID
匹配。任何超时、短包、ROM 拒绝或无 INFO 都不能算成功。

## Identity and two independent raw passes / 身份确认与两次原始读取

```sh
READER_BUS=observed_bus
READER_ADDRESS=observed_address
.venv/bin/python -m hardware.reader info \
  --manifest payload/build.json --bus "$READER_BUS" --address "$READER_ADDRESS" \
  > reader-info.json
.venv/bin/python -m hardware.reader acquire \
  --manifest payload/build.json --bus "$READER_BUS" --address "$READER_ADDRESS" \
  --out capture-01
```

Only Samsung NAND ID prefix **ec f1 00 95 40** or the exact Hynix ID
**ad f1 00 1d ad f1 00 1d** enables reads (see [NAND_PROFILES.md](NAND_PROFILES.md)): 65,536 physical pages,
a nominal 2,048-byte data + 64-byte spare geometry, 64 pages per block.
The raw byte order is separate from this geometry. An unknown
ID is reported but refused; there is no user override. A new part needs separate
source and geometry review.

Each of `pass-1.raw` and `pass-2.raw` must be **138,412,032 bytes**. Each page
contains 2,112 unmodified physical serial bytes; nothing is skipped, ECC
corrected, deinterleaved or reconstructed through an FTL. The observed ECC8
layout interleaves data and parity; see [physical serial format](NAND_PROFILES.md#physical-serial-format).
Receipt v2 records the whole image, raw offsets `[0,2048)` and `[2048,2112)`
per page, 256-page chunk SHA-256 values, identity and read counters. Those two
slice hashes are not decoded main/OOB hashes. Its status becomes `verified-two-pass` only after both complete
captures match and STOP is acknowledged. This means two reads agreed; it does
not establish that electrical acquisition was correct or restore-ready.

Failures retain completed/partial captures and a failed receipt. Preserve those
files; do not label them a verified backup or retry into the same directory.
An uninterrupted second attempt requires a fresh reader session because STOP
is latched. Reading equal all-FF spare data alone does not prove correct OOB
access; real spare content and bad-block-marker interpretation need review.

只有上述 NAND ID 可读。每页按 NAND 实际串行顺序保留全部 2112 字节，包括
交错的校验码和元数据，不做 ECC 纠错、解交错或 FTL 变换。前 2048 字节并不
等于解码后的主区；新收据中的前段/后段哈希仅按原始字节偏移划分。两份原始文件和 acquisition.json 必须一起保存。两次哈希相同只能证明
读回一致，不能替代真实 OOB、电气时序和恢复可用性的验收。

## Stop and return: proposed physical step / 停止与返回仍待实测

`acquire` attempts STOP on success or failure. To stop after INFO without an
acquisition:

```sh
.venv/bin/python -m hardware.reader stop \
  --manifest payload/build.json --bus "$READER_BUS" --address "$READER_ADDRESS"
```

STOP permanently disables further NAND operations in that SRAM session. It
does not reboot, remove the USB device or resume the original OS. The proposed
exit, with batteries still removed, is to disconnect USB so SRAM loses power,
then reinstall batteries and use the normal power-on action. The exact
power-loss/return behavior has not been physically tested; it is an acceptance
step, not a guaranteed recovery procedure. There is no automatic restore or
flash operation in this kit.

STOP 只锁止本次 SRAM 会话的 NAND 操作，不会重启或返回原系统。计划中的退出是
保持电池已移除，断开 USB 完全断电，再装回电池正常开机；该流程需要实体确认，
不能承诺一定恢复。若设备行为异常，应保存日志并停止；本工具不提供刷写兜底。

## Evidence to retain / 需要保留的证据

Retain the kit hash, `kit.json`, payload build receipt, host OS/Python/libusb
versions, calculator revision as observed before entry, ROM/reader enumeration,
`rom-download.json`, `reader-info.json`, both raw files, `acquisition.json`,
and the observed cold return result. Required unresolved checks are ROM SRAM
ownership and MMU/cache handoff, OTP acceptance, actual HID framing and
re-enumeration, GPMI ready/timing and raw OOB, and full-power exit. A firmware
image or backup already unavailable to the user is not a prerequisite request.
