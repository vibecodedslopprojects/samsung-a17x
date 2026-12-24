# Agent handoff: Samsung Galaxy A17 5G (read this first)

A coding agent keeps this file current: what is true now, what is next.
Newest state on top; trim history that no longer matters. Facts that live
elsewhere (config.toml, docs/STATUS.md, git log) are linked, not copied.

## State 2026-12-23 20:00 -06:00 (opencode agent)

- **Device**: No device is attached. Nothing was installed, flashed,
  unlocked or verified on the target `SM-A176U`; its bootloader state,
  PIT/GPT, DT and `/proc/iomem` have not been captured. All work below is
  host-side or based on an external report.
- **Hardware-verified externally (sister model only)**: Root My Galaxy
  PR #426 @ `caa212486386ef1f933214c65bb7c533ba5d3f9d` reports on exact
  `SM-A176U1` / `A176U1UES5AZD2` (Android 16, SDK 36, kernel
  `5.15.180-android13-3-32407857`) a successful CVE-2026-43499 temp-root
  pair on attempt 2 (attempt 1 panicked at PI/MCAST and rebooted), helper
  output `uid=0(root) ... u:r:kernel:s0`, SELinux `Permissive`, bootloader
  unchanged (`warranty_bit=0`, `flash.locked=1`, `verifiedbootstate=green`).
  A KernelSU v3.3.1 late-load (module versionCode 331, UAPI 5) was then
  verified on the same model/firmware: `kernelsu` in `/proc/modules`,
  SELinux `Enforcing`, Manager v3.3.1 (32680) in `--ephemeral` mode; that
  closes the payload helper socket for the rest of the boot. Both are per
  boot. **No payload is published for `SM-A176U`; do not reuse
  `A176U1UES5AZD2` offsets on another build.**
- **Kernel**: `pmos/aports/device/testing/linux-postmarketos-exynos1330/APKBUILD`
  is still a placeholder (`pkgver=0.0.0_git00000000`, empty `_base` and
  `_commit`; no patch/checksums). Mainline Linux has no Exynos 1330
  support (no `exynos1330.dtsi`, clock or pinctrl driver). No bootable
  secondary `Image`, DTB or initramfs exists.
- **Packages / images**: None built or published; no `pmos/VERIFIED`
  export, no releases, no signing-key fingerprint (`[update] fingerprint`
  is empty; `scripts/config check` exits 0 with that warning). The new
  device package `device-samsung-a17x` and kernel aport are unbuilt and
  unverified (no pmbootstrap/aports build was run).
- **Implemented and offline-tested (host side)**: `scripts/tempboot`
  (`profiles`, `doctor`, `fetch`, `root`, `late-load`,
  `kexec build|stage|run`), `scripts/tempboot-kexec`,
  `scripts/tempboot-kexecctl.c`, `tests/tempboot/` (58 tests using mock
  adb + local HTTP), `docs/TEMPBOOT.md`, and updated docs/CI. Tests pass on
  Windows (`OK (skipped=1)` for the host-C-compile test) and WSL (`OK`,
  all 58); no test touches a device or GitHub. `scripts/tempboot kexec
  build|stage|run` has never run against a real arm64 kernel build or a
  device.
- **kexec-mod arm64 status (unverified)**: pinned `physwizz/A176B` @
  `fa45e27b5c6a40391ff213ef7086495cdbcae732` (defconfig
  `s5e8535-a17xxx_defconfig`) and `crosbreaker/kexec` @
  `d7dfa9c164dae13c48a7416cde38c2bf6dd3a553`. Known blockers: no
  `EXPORT_SYMBOL` between `kexec_mod.ko` and `kexec_mod_arm64.ko`;
  classic load path never calls `machine_kexec_post_load()`
  (`kern_reloc` stays 0); `kimage->arch.dtb_mem` never assigned;
  EL2/RKP/DEFEX, idmap/hyp shim (`detect_el2=1`, `shim_hyp=0`) and module
  signature/CFI/modversion checks unverified. Build helper only prints
  these; it does not fix them.
- **Git / push**: work is committed on `main` on top of `697bb705` and
  pushed to `https://github.com/vibecodedslopprojects/samsung-a17x` (a
  public fork of `exynos-linux/device-template`; local `origin` and
  upstream tracking now point there). The first commit is `9369bf7b`;
  later pushes only add small deltas. An empty stray repo
  `vibecodedslopprojects/samsung-a17x-empty` was created while setting up
  the push (GitHub Desktop OAuth token lacked `delete_repo` to remove it)
  and can be deleted from GitHub settings. `config.toml` `[project] repo`
  still names `exynos-linux/samsung-a17x` for eventual upstream hosting.
- **Open (next three, same as `docs/PLAN.md`)**:
  1. Capture `SM-A176U` facts (stock firmware snapshot/extract, PIT/GPT,
     DT, `/proc/iomem`, Samsung GPL source) and find out whether any
     exact-firmware temp-root payload exists for its firmware. Do not reuse
     `A176U1UES5AZD2` offsets. Blocked on the owner's device + stock
     package.
  2. Fix and hardware-test the kexec-mod arm64 blockers on the externally
     verified `SM-A176U1` / `A176U1UES5AZD2` build: cross-module symbols,
     `machine_kexec_post_load()` / `kern_reloc` and `dtb_mem` wiring,
     EL2/RKP/DEFEX, module loading policy; exercise `scripts/tempboot
     kexec build -> stage -> run --modules-only` under helper root.
  3. Bring up mainline Exynos 1330 from downstream GPL source + stock DT:
     `exynos1330.dtsi` / board DT, clock and pinctrl drivers, early UART,
     storage; then build the secondary `Image` + DTB + initramfs for
     `scripts/tempboot kexec stage`.
- **Waiting for the owner (physical/external)**: connect an exact device
  with USB debugging for `doctor`/`fetch`/`root`/`kexec` verification
  (only sister `SM-A176U1` on `A176U1UES5AZD2` is supported by the current
  profile; `SM-A176U` needs its own payload first); provide `SM-A176U`
  stock firmware + GPL source; delete the stray
  `vibecodedslopprojects/samsung-a17x-empty` repo; run
  `scripts/new-signing-key` and set `SYSUPDATE_SIGNING_KEY` before any
  publishing.

## Who / what

- Device: Samsung Galaxy A17 5G (SM-A176U), Exynos 1330
- Repo: https://github.com/vibecodedslopprojects/samsung-a17x (public fork of
  exynos-linux/device-template; local `origin` points here). `config.toml`
  still names the intended upstream `exynos-linux/samsung-a17x`.
- Mission: postmarketOS Duranium with every piece of hardware working and
  verified on the device; signed images per UI, rebuilt automatically on
  postmarketOS publishes; the port maintains kernel, drivers and device
  packages only.

## Standing rules

See `CLAUDE.md` and `.claude/rules/`. Device rules from the owner go here,
in their words, with the date.
