# Archive USB lease / 归档 USB 静默接管

The internal `ax_usb_msc_quiet_begin()` and `ax_usb_msc_quiet_end()` calls
protect the archive interval between startup and final Runtime cleanup.
Ordinary applications do not receive these functions. The lease shuts down
the original HID interface on the original USB worker and pauses its verified
OTG monitor. It does not allocate DMA, mount FAT, open a file or alter original
file contents. Only successful begin permits the caller to inventory original
files or write its FAT archive.

Every attempted begin must be paired with end, including a failed begin.
Begin can acquire the monitor and then fail to enqueue shutdown, or observe
an original shutdown still pending. A foreign binding rejected before any
ownership is taken makes end an idempotent success. After ownership is taken,
end returns only success or BUSY. BUSY requires retaining the Runtime and
retrying after an ordinary yield; it never authorizes releasing code or data
that an original callback might still use.

| State | HID | Monitor | Permitted next operation |
| --- | --- | --- | --- |
| Original | Original lifecycle | Original lifecycle | Attempt quiet begin |
| Quiet | Detached | Paused | Bounded device-side archive I/O |
| MSC | Replaced by bounded FAT MSC | Original connection setup, then leased | Standard host copy and safe eject |
| Quiet after MSC | Still detached | Paused | Remount, verify receipt, close archive |
| Restoring | Original binding being restored | Paused until restoration completes | Retry end while BUSY |

The lease survives repeated MSC sessions. `ax_usb_msc_start()` borrows it;
`ax_usb_msc_stop()` returns to quiet and releases DMA only after the usual
callback, original BOT/CSW and eject checks. It does not restart HID between
host transfer and device-side receipt verification. Final quiet end restores
the original platform and resumes the monitor. A completed hot connection is
remembered across quiet shutdown so MSC can initialize on the existing cable.
A cold, uninitialized connection still waits for the original VBUS machinery;
the code does not invent a cable edge or weaken the monitor identity guard.

Lifecycle changes are serialized through original worker 0. Only short table,
flag and timer changes hold the interrupt guard; shutdown, initialization,
queue waits, file I/O and allocations never run with it held. An uncertain
HID initialization is not started a second time. A failed monitor restart,
or a successful restart return without an active timer, retains ownership.
Unknown platform/table bindings are retained for recovery rather than replaced
with guessed values.

归档开始前先暂停经过身份校验的 OTG 定时器，并在原厂 USB 工作线程中关闭 HID。
只有 begin 成功后才能读取原厂清单或写 FAT 归档。即使 begin 失败，也必须调用 end：
它可能已暂停定时器，需要稍后恢复。未取得所有权时 end 可直接成功；取得后恢复
尚不明确则只返回 BUSY，Runtime 必须继续驻留。

电脑安全弹出后，MSC 结束会回到静默状态，收据校验期间不会重新开放 HID。所有 FAT
句柄关闭、归档流程结束后，最终 end 才恢复原厂 USB。容量不足、传输失败或取消都
不会因此获得转换原厂文件的权限。

The ARM boundary tests execute the production adapter with explicit original
service fixtures. They cover hot/cold/unplugged entry, no-ownership rejection,
partial acquisition, two host cycles, CSW waiting, allocation and worker queue
failure, changed binding, incomplete initialization and timer restoration.
These tests do not establish USB wire behavior or original-OS acceptance of
the new archive lease. The original two-stage startup and full FAT archive
must still be exercised through normal original-OS USB and a standard host
driver. Physical host/device acceptance is separate.

An already active HID channel may have changed objects before begin. This
lease is not proof of an untouched post-restore snapshot. The original
POWER_SW timer and other OS tasks also remain outside its ownership. Future
conversion needs its own accepted preservation point, SAVE exclusion,
complete external archive proof and non-returning conversion contract.
