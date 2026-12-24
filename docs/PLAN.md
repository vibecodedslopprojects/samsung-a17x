# Samsung Galaxy A17 5G (SM-A176U): port plan

The way from stock Android to postmarketOS Duranium with every block
working. `docs/STATUS.md` says what is verified, this file says what comes
next (docs/STATUS.md and docs/AGENT-HANDOFF.md hold the live state).

Current state (2026-12-23): no device is attached and no image exists. The
only hardware-verified step in this port is the per-boot temp-root chain
(and optional KernelSU late-load) on the sister model **SM-A176U1** running
exact firmware `A176U1UES5AZD2` (external PR #426 report). The target
**SM-A176U** has no published payload and no captured stock dump. The
kexec-mod arm64 build/stage/run tooling is implemented and offline-tested
only; the secondary mainline kernel does not exist yet. Details:
[TEMPBOOT.md](TEMPBOOT.md).

## Risks first

| Risk | What we know (source) | What it means for the plan |
|---|---|---|
| Bootloader unlock on the current firmware | `docs/PORTING.md`: newer Samsung firmware (One UI 8) has been reported to remove **OEM unlocking**. Target `SM-A176U` bootloader state is not yet inspected here. The verified sister `SM-A176U1` report ran with a locked bootloader and wrote no partition. | The normal flash-a-boot-chain-at-BOOT install path is not available until a device is unlocked. Work proceeds on two tracks: (a) per-boot temp-root + kexec on exact supported firmware, (b) mainline Exynos 1330 bring-up that can later boot from either path. |
| KnoxGuard / carrier lock | Unlocking trips Samsung's warranty fuse; carrier/company-managed devices may block unlock; a factory reset / recovery "Factory data reset" can set KnoxGuard to Prenormal (`docs/PORTING.md`, `docs/INSTALL.md`). `config.toml` sets `fus_model = "SM-A176U"` but `tested_firmware = ""`, `boot_partition_bytes = 0`, `userdata_f2fs_* = ""`. | Never test with a factory reset. Keep protected partitions untouched. No installer path is offered until these values are verified on the device. |
| Upstream clocks / pinctrl for Exynos 1330 | Mainline Linux has no `exynos1330.dtsi`, no Exynos 1330 clock driver and no Exynos 1330 pinctrl driver (as of 2026-12-23). | These are the critical-path blocks: without them no bring-up kernel can boot or print a console. They must be derived from Samsung GPL source and stock DT dumps, not guessed. |
| Temp-root is exact-firmware bound and probabilistic | Payload offsets/P0 fingerprint are built for `SM-A176U1` / `A176U1UES5AZD2` only (`docs/TEMPBOOT.md`). No payload is published for `SM-A176U` or other A17 firmwares. Attempt 1 of the reported run panicked at PI/MCAST and rebooted; attempt 2 succeeded. Root is per boot. | `scripts/tempboot` refuses mismatched devices and never flashes. Do not reuse offsets on another build. A panic costs a reboot, not a brick. KernelSU late-load closes the helper socket, so kexec work (if used) must come first. |
| kexec-mod arm64 is unverified on this Samsung 5.15 GKI target | Pinned `crosbreaker/kexec` @ `d7dfa9c1` has no `EXPORT_SYMBOL` between its two modules; its classic load path never calls `machine_kexec_post_load()` (`kern_reloc` stays 0) and never sets `kimage->arch.dtb_mem`; EL2/RKP/DEFEX, idmap, hyp shim and module signature/modversion/CFI checks are unverified (`docs/TEMPBOOT.md`). | `scripts/tempboot kexec build|stage|run` is host/offline tooling until the modules are patched and shown to load and boot on hardware. No boot claim is attached to it. |

## Starting points

Existing trees this port reads or builds on, maintained or archived. They
are where registers, clocks, pin setups and power sequences come from;
the drivers we write are clean mainline code. Their history and GPL
attribution stay intact (`src/` clones keep every commit, ported files
keep their headers, commits credit the authors).

| Tree (URL) | Kind | Match | Commit / SHA-256 | License | How we use it | What it gives us |
|---|---|---|---|---|---|---|
| [SokolskyNikita/Root-My-Galaxy-Payloads PR #426](https://github.com/SokolskyNikita/Root-My-Galaxy-Payloads/pull/426) | temp-root payload + KernelSU late-load for one exact firmware | `SM-A176U1` / `A176U1UES5AZD2`, Android 16, kernel `5.15.180-android13-3-32407857` (hardware-verified externally) | head `caa212486386ef1f933214c65bb7c533ba5d3f9d`; artifact SHA-256s in [TEMPBOOT.md](TEMPBOOT.md) | see PR | pinned raw downloads via `scripts/tempboot fetch` into gitignored `firmware/tempboot/` | per-boot root helper, `--run-payload` chain, `ksud` + LKM pair; not valid on `SM-A176U` firmware |
| [physwizz/A176B](https://github.com/physwizz/A176B) | downstream Samsung 5.15 GKI kernel tree (A17 / Exynos 1330) | defconfig `s5e8535-a17xxx_defconfig`, target release `5.15.180-android13-3-32407857` | `fa45e27b5c6a40391ff213ef7086495cdbcae732` | GPL-2.0 | cloned by `scripts/tempboot-kexec` into `src/tempboot/A176B`; builds prepared output into `src/tempboot/A176B-build` when `--build-kernel` is passed | prepared `Module.symvers`/autoconf for external module build; defconfig facts (`KPROBES=y`, `KALLSYMS_ALL=y`, `MODVERSIONS=y`, `MODULE_SIG=y`, LTO/CFI, no `CONFIG_KEXEC`); downstream source facts for bring-up (not upstream-clean code) |
| [crosbreaker/kexec](https://github.com/crosbreaker/kexec) | loadable kexec-mod (arm64 path) | `ARCH=arm64`, `KERNEL_COMPAT=5.x` | `d7dfa9c164dae13c48a7416cde38c2bf6dd3a553` | GPL-2.0 | cloned by `scripts/tempboot-kexec` into `src/tempboot/kexec`; builds `kexec_mod.ko` + `kexec_mod_arm64.ko`; `scripts/tempboot-kexecctl.c` is our `kexecctl` root helper | `/dev/kexec` driver (`0x45584542`/`0x45584543` ioctls), arm64 relocation code; ships with the blocked arm64 issues listed in [TEMPBOOT.md](TEMPBOOT.md) |
| [torvalds/linux](https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git) (mainline) | upstream Linux target | no Exynos 1330 support yet (no `exynos1330.dtsi`, clock or pinctrl driver) | none exported yet (`pmos/aports/.../linux-postmarketos-exynos1330/APKBUILD` has empty `_base`/`_commit`) | GPL-2.0 | base for the bring-up kernel once DT, clocks and pinctrl exist | long-term kernel for Duranium; see `docs/STATUS.md` |

## Phases

Because the target bootloader is expected to stay locked, phase 1 is being
explored through the per-boot temp-root + kexec route on the exact
hardware-verified sister `SM-A176U1` (`A176U1UES5AZD2`). That route still
depends on the phase 2 bring-up kernel existing and on the kexec-mod arm64
blockers being fixed. No phase is done on `SM-A176U` yet.

| # | Phase | Done when | Depends on | State (2026-12-23) |
|---|---|---|---|---|
| 0 | Unlock, backups, firmware snapshot | OEM unlock done (or a per-boot temp-root path verified on the exact target firmware), EFS backup on the PC, `firmware/` snapshot + stock extract | the owner | **Blocked on SM-A176U**: no OEM unlock expected on current firmware, no published payload for its firmware, no stock dump captured. Sister `SM-A176U1` has external temp-root + KernelSU verification only |
| 1 | Downstream first boot (stepping stone) | a postmarketOS downstream-kernel image boots from BOOT (or via kexec from temp-root), shell over USB, the hardware dump in `firmware/downstream/`; never released, retired after phase 3 | 0 | Not started. No secondary `Image`/DTB/initramfs exists; kexec-mod arm64 builds offline only and is hardware-unverified |
| 2 | Bring-up kernel | a mainline kernel boots and stays up (panic -> Download mode) | 0 (1 for the dump) | Not started. Mainline Exynos 1330 support (DT, clocks, pinctrl) is absent |
| 3 | USB console | root shell over USB NCM, `put`/`get` | 2 | Not started |
| 4 | Storage | UFS/eMMC partitions readable, the nested GPT | 3 | Not started |
| 5 | Display + input | framebuffer/DRM on the panel, touch, keys | 3 | Not started |
| 6 | Boot chain + installer | U-Boot + systemd-boot from BOOT, `./setup.sh` tests pass | 4 | Not started |
| 7 | First Duranium image | GNOME/Phosh on the panel, A/B update works | 5, 6 | Not started |
| 8 | The rest, block by block | `docs/STATUS.md` all verified | 7 | Not started |

## Blocks

One row per block of the hardware map. Size: S (DT only), M (driver
changes), L (new driver or reverse engineering). No block has been
surveyed against the stock DT or GPL source yet because no firmware
snapshot exists in `firmware/`; every row needs a source before work
starts.

| Block | Upstream state (source) | Reference (starting tree file, GPL kernel file, sibling SoC, docs/re note) | Size | Depends on |
|---|---|---|---|---|
| CPU, PMU, timers | No `exynos1330.dtsi` in mainline | downstream `physwizz/A176B` GPL source; target facts (`erd8535` / `s5e8535`) in Root My Galaxy PR #426 | ? | — |
| Clocks (CMU) | No Exynos 1330 clock driver in mainline | downstream `physwizz/A176B` GPL source; stock DT not yet captured | ? | CPU/PMU map |
| Pinctrl, GPIO | No Exynos 1330 pinctrl driver in mainline | downstream `physwizz/A176B` GPL source; stock DT not yet captured | ? | Clocks |
| UART / USI | No Exynos 1330 support in mainline | downstream `physwizz/A176B`; stock DT / serial nodes not yet captured | ? | Clocks, Pinctrl |
| Storage (UFS / eMMC) | No Exynos 1330 support in mainline | downstream `physwizz/A176B`; stock DT not yet captured | ? | Clocks, Pinctrl |
| USB (DRD, PHY) | No Exynos 1330 support in mainline | downstream `physwizz/A176B`; stock DT not yet captured | ? | Clocks, Pinctrl |
| PMIC, regulators | No Exynos 1330 board DT in mainline | downstream `physwizz/A176B`; stock DT not yet captured | ? | Pinctrl |
| Display (DECON/DPU, DSIM, panel) | No Exynos 1330 support in mainline | downstream `physwizz/A176B`; stock DT not yet captured | ? | Clocks, Pinctrl, PMIC |
| Touch, keys | Not surveyed | stock DT not yet captured | ? | Pinctrl |
| GPU | Not surveyed | downstream `physwizz/A176B`; stock DT not yet captured | ? | Clocks, PMIC |
| Wi-Fi, Bluetooth | Not surveyed | stock DT / vendor firmware not yet captured | ? | Pinctrl, PMIC |
| Audio | Not surveyed | stock DT / vendor firmware not yet captured | ? | Clocks, Pinctrl, PMIC |
| Battery, charger | Not surveyed | stock DT not yet captured | ? | PMIC |
| Sensors | Not surveyed | stock DT not yet captured | ? | Pinctrl |
| Cameras | Not surveyed | stock DT / vendor firmware not yet captured | ? | Pinctrl, PMIC |
| GNSS, NFC, modem | Not surveyed | stock DT / vendor firmware not yet captured | ? | Pinctrl, PMIC |

## Next three steps

1. **Capture target facts and check for a `SM-A176U` payload route.**
   Snapshot the target's stock firmware/GPL source and PIT/GPT, DT and
   `/proc/iomem` (`scripts/firmware-*`), and determine whether any
   exact-firmware temp-root payload exists for the target's firmware. Do
   not reuse `A176U1UES5AZD2` offsets on another build. Needs the owner's
   phone and a stock firmware package.
2. **Fix and hardware-test the kexec-mod arm64 path on the verified
   `SM-A176U1` build.** Resolve the cross-module symbols, wire
   `machine_kexec_post_load()` / `kern_reloc` and `dtb_mem` on the classic
   load path, check EL2/RKP/DEFEX and module signature/CFI/modversion
   behavior, then run `scripts/tempboot kexec build -> stage -> run
   --modules-only` under helper root. Until then, treat all kexec steps as
   offline-tested only.
3. **Bring up mainline Exynos 1330 to produce a bootable secondary
   kernel.** From the downstream GPL source and stock DT, add
   `exynos1330.dtsi` / `exynos1330-a17x.dts`, clock and pinctrl drivers,
   early UART and storage; then build the `Image` + DTB + initramfs that
   `scripts/tempboot kexec stage` expects. This is the critical path for
   every `docs/STATUS.md` row.
