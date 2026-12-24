# Samsung Galaxy A17 5G: hardware status, strictly

"Works" means **tested on the device** at that level. Two levels:

- **Bring-up**: the bring-up Linux (nolibc init, drivers loaded by hand,
  console tools).
- **Duranium**: postmarketOS Duranium as users run it, driven by the normal
  userspace (udev, NetworkManager, PipeWire, the compositor).

Only a **Duranium ✔** counts as done. Everything else is work.

Legend: ✔ verified · ◐ partly / with caveats (stated) · ✘ broken ·
— not built yet · ? not tested at that level.

| Block (stock spec) | Driver / state | Bring-up | Duranium | What is left |
|---|---|---|---|---|
| **CPU** Exynos 1330 | | — | — | |
| **CPU frequency** | | — | — | |
| **CPU idle** | | — | — | |
| **GPU** | | — | — | |
| **RAM** | | — | — | |
| **Storage** (UFS / eMMC) | | — | — | |
| **microSD** | | — | — | |
| **Display** | | — | — | |
| **Backlight** | | — | — | |
| **Touch** | | — | — | |
| **Pen** | | — | — | |
| **Keys** | | — | — | |
| **Vibrator** | | — | — | |
| **Wi-Fi** | | — | — | |
| **Bluetooth** | | — | — | |
| **NFC** | | — | — | |
| **Audio** (speaker, jack, mics) | | — | — | |
| **USB-C** (charging, gadget, host) | | — | — | |
| **Battery** / fuel gauge | | — | — | |
| **Thermal** | | — | — | |
| **PMIC** / regulators | | — | — | |
| **Cameras** | | — | — | |
| **Sensors** (accel, gyro, light, ...) | | — | — | |
| **GPS** | | — | — | |
| **Modem** | | — | — | |
| **Fingerprint** | usually TrustZone-owned | — | — | |

## postmarketOS (Duranium) integration

| Piece | State |
|---|---|
| Boot chain (S-Boot → loader → U-Boot → systemd-boot → UKI) | — |
| Immutable /usr (EROFS + dm-verity), A/B slots, LUKS root | — |
| USB debug layer in dev images | — |
| Updates from the channels (systemd-sysupdate, boot counting) | — |
| Suspend | — |
| Hang recovery (watchdog, fallback) | — |

## Temp-root / kexec route (separate from the block table)

The rows above stay at `—` on purpose: nothing has been verified on the
target `SM-A176U`, and no Linux bring-up kernel or Duranium image has
booted on any A17. The entries below are a separate track and name their
exact scope. "Hardware-verified externally" means the Root My Galaxy
PR #426 report demonstrated it on the sister model `SM-A176U1` running
exact firmware `A176U1UES5AZD2`; it is **not** a verification on
`SM-A176U` and was not re-run by this repository.

| Piece | State | Evidence / caveat |
|---|---|---|
| CVE-2026-43499 temp-root payload (PR #426 pair) | Hardware-verified externally on `SM-A176U1` / `A176U1UES5AZD2` only | Report 2026-10-23, clean boot, attempt 2; attempt 1 panicked at PI/MCAST and rebooted. Helper returned `uid=0(root) ... u:r:kernel:s0`, SELinux `Permissive`; bootloader stayed locked (`warranty_bit=0`, `flash.locked=1`, `verifiedbootstate=green`). Root is per boot. Source: PR #426 report @ `caa212486386ef1f933214c65bb7c533ba5d3f9d` |
| KernelSU v3.3.1 late-load (module 331, Manager v3.3.1 / 32680, UAPI 5) | Hardware-verified externally on `SM-A176U1` / `A176U1UES5AZD2` only | Report 2026-10-24: `kernelsu` in `/proc/modules`, SELinux `Enforcing`, Manager `Working <LKM>` in `--ephemeral` mode. Closes payload helper socket for the rest of the boot; per boot; kexec work (if any) must run before it. |
| `scripts/tempboot`, `scripts/tempboot-kexec`, `scripts/tempboot-kexecctl.c`, `tests/tempboot/` | Offline-tested only | 58 tests against mock adb + local HTTP; C helper compiled and argument-checked when a host compiler exists. No real arm64 kernel/module build, no device, no GitHub fetch in tests. See [TEMPBOOT.md](TEMPBOOT.md) |
| kexec-mod arm64 (`crosbreaker/kexec` @ `d7dfa9c1`) | Unverified; known blockers | No `EXPORT_SYMBOL` between `kexec_mod.ko` and `kexec_mod_arm64.ko`; `machine_kexec_post_load()` never called on the classic load path (`kern_reloc` stays 0); `dtb_mem` never set; EL2/RKP/DEFEX, idmap/hyp shim, vermagic/modversion/CFI/signature checks unresolved. Builds offline only |
| Secondary Linux `Image` + DTB + initramfs | Not built | No mainline Exynos 1330 support, no captured stock DT, no bootable image; nothing to hand to kexec |
| `SM-A176U` target temp-root | Blocked | No published payload for `SM-A176U` firmware; only sister `SM-A176U1` / `A176U1UES5AZD2` is profiled. Do not reuse offsets |

Full chain, pinned artifact SHA-256s, CLI reference, blockers and failure
matrix: [TEMPBOOT.md](TEMPBOOT.md).
