# Fixed boot-configuration INFO candidate / 固定启动配置核对候选

This is a separate INFO-only build. It preserves the original 64-byte INFO
prefix and appends three little-endian words. The ordinary 64-byte reader and
previously supplied acquisition packages remain separate.

| INFO byte offset | Fixed register | Meaning |
| --- | --- | --- |
| 64 | `0x8002c000` | OCOTP control snapshot |
| 68 | `0x8002c1b0` | Boot-configuration shadow, read only when the bank was already open and not busy |
| 72 | `0x8001c310` | DIGCTL CHIPID snapshot |

`RD_BANK_OPEN` is control bit 12; `BUSY` is bit 8. When the bank is closed or
busy, the reader does **not** read the shadow register and returns zero in that
field. The host records `ocotp_shadow_read=false`,
`ocotp_shadow_interpretable=false` and `ocotp_boot_search_nibble=null`.
That zero is **not an observed fuse value**. CHIPID is always read; its low byte
and all raw register words are retained in the bounded run log.

There is no arbitrary address parameter, OTP write, bank-opening operation,
NAND page read, program or erase. The firmware rejects READ_PAGE and unknown
operations. Its NAND page-read function is absent from the linked image. INFO
requires zero pages read, then the existing strict host sends STOP. The host
requires the exact new build ID, 76-byte payload, CRCs, NAND identity, geometry,
physical USB port and supervised worker ownership. The feature report remains
2145 bytes. There is no backup entry or runtime image/hash override.

Build the ARM contract from a checkout with its verified ARM compiler:

```sh
python -m hardware.reader.v2.boot_config_check --out NEW-OUTPUT --compiler /path/to/arm-none-eabi-gcc
```

The separate Windows candidate uses `READER_BOOT_CONFIG,READER_IMAGE`, the
actual checked image and generated `ReaderImagePin.cs`. Compile against the
Microsoft .NET Framework 4.5.2 reference assemblies with `/nostdlib+`; runtime
assemblies are not a substitute. The source build command and exact reference,
source, executable and payload hashes accompany the candidate. Its offline
contracts include both linked ARM vectors and rejection of the old 64-byte
layout. Cross-compilation and Linux contracts do not constitute a Windows or
physical-device acceptance result.

本候选只核对固定启动配置。旧 INFO 的前 64 字节保持不变，新增上述 3 个字段，
总长 76 字节。不会重新读取整片 NAND，也没有备份入口。

程序先读取 OCOTP 控制状态。只有窗口已经打开且不忙时，才读取固定启动配置影子值；
否则根本不读该地址，字段置零，并在日志中明确标记“未读取／不可判定”。
不得把这个占位零解释为真实熔丝为零。程序不会主动打开 OTP 窗口或写入 OTP。
CHIPID 始终只读，完整原值及低字节会记入日志。

按候选包 README 先完成离线检查；主会话审查后只运行一次 INFO/STOP。
沿用原来的 USB 端口和 ROM 进入方式，不需要重新导出 USB 枚举或整片 NAND。
结束后完整断电，再按原流程启动原厂系统并核对原有数据。任何异常均停止，不自动重试。
