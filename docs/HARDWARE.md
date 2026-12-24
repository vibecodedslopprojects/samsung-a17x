# Samsung Galaxy A17 5G (SM-A176U): hardware map

From the stock firmware and Samsung's GPL kernel source. Sources for every
row (file, DT node, register dump): no guesses without a "?". Nothing in
the memory-map, bus or partition tables has been captured for `SM-A176U`
yet; no device or stock dump was available while this page was written.

## Identity

| | |
|---|---|
| Target model | `SM-A176U` (US Galaxy A17 5G) |
| Config models | `SM-A176U`, `SM-A176U1`, `SM-A176B`, `SM-A176W`, `SM-A1760`, `SM-S176V` (`config.toml` `[device] models`) |
| Sister model with hardware-verified temp root | `SM-A176U1` only, on exact firmware `A176U1UES5AZD2` |
| SoC | Exynos 1330 (`s5e8535` / `erd8535`; `config.toml` `[device] soc_name`) |
| Stock firmware tested | None on `SM-A176U`. On `SM-A176U1`: `A176U1UES5AZD2` (CSC `OYM5AZD2`), reported 2026-10-23 |
| Bootloader revision | None on `SM-A176U`. On `SM-A176U1`: `A176USQS5AZD2`, locked (`ro.boot.flash.locked=1`, `ro.boot.warranty_bit=0`, `ro.boot.verifiedbootstate=green`) |
| Android / kernel (sister verified) | Android 16 / SDK 36; kernel `5.15.180-android13-3-32407857` |
| Fingerprint (sister verified) | `samsung/a17xue/a17x:16/BP2A.250605.031.A3/A176U1UES5AZD2_OYM5AZD2:user/release-keys` |
| Samsung GPL source | Not yet retrieved. Source for the sister target facts: Root My Galaxy PR #426 `docs/SM-A176U1-A176U1UES5AZD2.md` @ `caa212486386ef1f933214c65bb7c533ba5d3f9d`; downstream kernel tree `physwizz/A176B` @ `fa45e27b5c6a40391ff213ef7086495cdbcae732` is the reference build source (see [PLAN.md](PLAN.md)) |

The `SM-A176U1` facts above come from the external temp-root report; they
are not measurements of `SM-A176U`. No serial, partition table, DTB or
register dump has been captured for this port yet. See
[TEMPBOOT.md](TEMPBOOT.md) for the verified temp-root chain and its limits.

## Memory map (from the stock DT / /proc/iomem)

Not captured yet. Every row needs a stock `Image`/DTB or `/proc/iomem`
dump from the exact device before it can be filled.

| Block | Base | Size | Stock driver | Mainline driver |
|---|---|---|---|---|
| | | | | |

## Buses and peripherals

Not captured yet (no stock DT or vendor firmware snapshot for `SM-A176U`).
Known from the sister report only: SoC Exynos 1330 (`erd8535`), device
`a17x`, kernel `5.15.180-android13-3-32407857`.

| Peripheral | Bus / address | IRQ / GPIO | Supplies | Firmware file | Notes |
|---|---|---|---|---|---|
| | | | | | |

## Partitions (PIT / GPT)

Not captured yet. `config.toml` currently carries the template/assumed
partition policy (`installer.protected`, `flash_allow=["BOOT","RECOVERY"]`,
`main_disk="sda"`, `sector_size=4096`, `boot_partition_bytes=0`); those
values still need verification against the device PIT/GPT before any
installer path exists.

| Name | LUN / device | Size | Contents | Installer |
|---|---|---|---|---|
| | | | | |

Mark every partition the installer must never touch: they belong in
`installer.protected` in config.toml.

## Boot

- Target `SM-A176U` is expected to ship with a locked bootloader and no
  OEM-unlock option on current One UI builds; the unit has not been
  inspected by this port. On the verified sister `SM-A176U1`, the
  bootloader stayed locked through the temp-root and KernelSU experiments.
- S-Boot: boot image header version, page size, DTB / DTBO handling and
  AVB / vbmeta behaviour are not dumped yet.
- Download mode / recovery key combos: not verified on `SM-A176U`.
- PMU registers for the reboot reason: not known.
- Temp-root route (sister model only, per boot, no partition writes):
  [TEMPBOOT.md](TEMPBOOT.md).
