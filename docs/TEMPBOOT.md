# Temp-root and kexec boot path (Galaxy A17 5G, a17x)

This page covers the per-boot temp-root chain and the kexec-mod helper work.
It is the only path in this repository with a hardware-verified step on a
Galaxy A17 5G, and that verification is on the sister model **SM-A176U1**
only. Nothing here unlocks a bootloader, flashes a partition, or claims a
bootable postmarketOS image.

## State at a glance

| Step | Target | State |
|---|---|---|
| CVE-2026-43499 temp-root payload, Root My Galaxy PR #426 | SM-A176U1 `A176U1UES5AZD2` | Hardware-verified externally (2026-10-23, attempt 2); per boot |
| Same temp-root payload | SM-A176U `SM-A176U` target | **Blocked**: no published payload for `SM-A176U` firmware |
| KernelSU v3.3.1 late-load (module 331) | SM-A176U1 `A176U1UES5AZD2` | Hardware-verified externally (2026-10-24); per boot; closes the payload helper socket |
| `scripts/tempboot` CLI (profiles, doctor, fetch, root, late-load, kexec) | Host side | Implemented; 58 offline tests (mock adb + local HTTP); not run against a device from this repo |
| `scripts/tempboot-kexec` (module + `kexecctl` build helper) | Host side | Implemented; offline-tested argument handling and option checks only; no real arm64 kernel/module build was run here |
| kexec-mod arm64 modules (`crosbreaker/kexec`) | SM-A176U1 | **Unverified**; known arm64 blockers are listed below |
| Secondary Linux `Image` + DTB + initramfs | Any A17 | **Not built**; no mainline Exynos 1330 support exists upstream yet |

Sources for the verified rows: the Root My Galaxy PR #426 report
[`docs/SM-A176U1-A176U1UES5AZD2.md`](https://github.com/SokolskyNikita/Root-My-Galaxy-Payloads/blob/caa212486386ef1f933214c65bb7c533ba5d3f9d/docs/SM-A176U1-A176U1UES5AZD2.md)
at commit `caa212486386ef1f933214c65bb7c533ba5d3f9d`, plus the artifact
README in the same PR. Those results were produced by the device owner on
the exact device and reported upstream; this repository's tests run only
against mocks. No device was attached while this page was written.

## Safety boundary

- The bootloader stays locked and no partition is written. The payload and
  KernelSU load live in kernel memory; everything is cleared by a reboot.
- The only host-side writes are under gitignored `firmware/` (payload
  cache at `firmware/tempboot/<profile>/`, kexec outputs under
  `firmware/tempboot/kexec/` by default). The only device-side writes are
  under `/data/local/tmp/` (`/data/local/tmp/a17x.so`,
  `/data/local/tmp/cve-2026-43499-root`, `/data/local/tmp/a17x.log`,
  `/data/local/tmp/ksud-s25u-kdp`, and `/data/local/tmp/tempboot/`).
- Root is **per boot**. Do not rerun the exploit while the helper already
  returns `uid=0(root)`; reboot is the clean reset. Root is launched from
  `adb shell` (`uid=2000`, `u:r:shell:s0`); the tracefs KASLR route is not
  available to a normal app domain.
- `kexecctl load` writes only into RAM via `/dev/kexec`. `kexecctl exec` /
  `tempboot kexec run --exec` jumps to the loaded image and leaves Android
  immediately; recovery is a reboot/Download mode. Physical addresses are
  never guessed: `--entry` and at least one `--segment FILE=PHYS` are
  mandatory and validated.
- A bad heap layout during the payload can panic the kernel at the
  PI/MCAST stage and reboot the phone (attempt 1 of the reported run did
  exactly that). `tempboot root` watches `boot_id` and stops with the log
  tail if that happens. Nothing was flashed, so the phone comes back to
  Android.

## Verified target: SM-A176U1 / A176U1UES5AZD2

From the PR #426 report and target header:

| Field | Value |
|---|---|
| Model | `SM-A176U1` (Galaxy A17 5G), device `a17x` |
| SoC | Exynos 1330 (`erd8535` / `s5e8535`) |
| Firmware | `A176U1UES5AZD2` (CSC `OYM5AZD2`) |
| Build display | `BP2A.250605.031.A3.A176U1UES5AZD2` |
| Fingerprint | `samsung/a17xue/a17x:16/BP2A.250605.031.A3/A176U1UES5AZD2_OYM5AZD2:user/release-keys` |
| Android / SDK | 16 / 36 |
| Kernel | `5.15.180-android13-3-32407857` |
| Bootloader | `A176USQS5AZD2`, locked; nothing flashed |
| Boot state after root | `ro.boot.warranty_bit=0`, `ro.boot.flash.locked=1`, `ro.boot.verifiedbootstate=green` |
| Launch context | `adb shell`, `uid=2000`, `u:r:shell:s0`; helper daemon runs as `uid=0(root)`, `u:r:kernel:s0`, SELinux `Permissive` |

Successful chain reported upstream:

```text
adb shell
-> tracefs KASLR slide
-> KernelSnitch mm_struct leak
-> order-3 SKB reclaim
-> MCAST stale waiter write
-> fake ashmem fops
-> configfs arbitrary read/write
-> pipe physical read/write
-> workqueue usermode helper
-> uid 0 root daemon
```

The root client returned `uid=0(root) gid=0(root) groups=0(root)
context=u:r:kernel:s0` and `Permissive`. Attempt 1 of the same pair
panicked at PI/MCAST and rebooted; attempt 2 completed the chain. The
report notes the exploit is probabilistic (fops page leak needed 10-20
inner attempts in observed runs; the physrw pipe leak needed 37).

### Pinned payload artifacts

Base URL (immutable raw commit):
`https://raw.githubusercontent.com/SokolskyNikita/Root-My-Galaxy-Payloads/caa212486386ef1f933214c65bb7c533ba5d3f9d`

| Purpose | Path in PR #426 | Bytes | SHA-256 |
|---|---|---|---|
| Payload app (`a17x.so`) | `artifacts/a17x-A176U1UES5AZD2/cve-2026-43499-app.so` | 130224 | `258b4ecb6b6f317a7282e1030b44185ba3807c7e9c699ff81204bf786058616b` |
| Root helper | `artifacts/a17x-A176U1UES5AZD2/cve-2026-43499-root` | 27072 | `be5a00fbf1dcce576fa5f18df99cdada9aa6918ef6cab0807495923b60e23b5d` |
| KernelSU late-load driver | `kernelsu/ksud-a17x-A176U1UES5AZD2-ksu331` | 5133632 | `cf0d0ae003640b509f605b8e290bd02902ac1dfdb5053dc58fb74b7a7c9d56a5` |
| KernelSU LKM | `kernelsu/android13-5.15_kernelsu-a17x-A176U1UES5AZD2-ksu331.ko` | 390712 | `97cda22acd04989ab677031f562e3bb80be0732191e6b944942728022bcef7c1` |

`scripts/tempboot` checks size, SHA-256 and the 64-bit little-endian
aarch64 ELF header for every artifact before use.

### KernelSU late-load (optional, after kexec work)

The KernelSU pair is built for `5.15.180-android13-3-32407857` from
KernelSU `v3.3.1` (kernel version 32680, UAPI 5) with Samsung KDP/RKP/DEFEX
patches and `CONFIG_KSU_SAMSUNG_NO_PATCH_TEXT=y` (RKP rejects live text
patching in EL2), using the `__arm64_sys_setresuid` kretprobe and sucompat
kprobes fallback. Reported state after `--late-load`:

```text
$ adb shell grep kernelsu /proc/modules
kernelsu 241664 0 - Live 0x0000000000000000 (OE)
$ adb shell getenforce
Enforcing
```

Load it only from a boot that already has live helper root, and run the
helper from `adb shell` (not from a root context): its `--late-load` path
starts the loader in a private mount namespace with the loader
bind-mounted over `/system/bin/logcat` because Samsung DEFEX blocks
executing a file from `/data/local/tmp` from a privileged task.

The load is per boot. It closes the payload helper's own su channel for
the rest of the boot because the module replaces the SELinux policy and
calls `setenforce(true)`; run all payload-helper steps (including
`kexecctl`) **before** late-loading KernelSU. The matching Manager is
KernelSU v3.3.1 (versionCode 32680, UAPI 5); `--ephemeral` skips the
`/data/adb` installation, so Manager runs without the ksud daemon and
daemon-backed features. The standalone `kernelsu/...ksu331.ko` in the PR is
the same module embedded in the `ksud` late-load binary.

## Target gaps

### SM-A176U has no payload

Only `SM-A176U1` on exact firmware `A176U1UES5AZD2` is profiled and
verified. The payload offsets are bound to that specific kernel `Image`
(P0 fingerprint, offsets, struct sizes and slide candidates in the PR's
`target.h`); reusing them on another build or model is not supported.
`SM-A176U` has no published temp-root payload as of 2026-12-23.
`SM-A176B` (Root My Galaxy PR #188) is not wired into this repo and has no
hardware verification for this port; do not treat it as matching
`A176U1UES5AZD2`. `scripts/tempboot root` and `doctor` refuse devices that
do not match every checked property (model, device, PDA, bootloader,
fingerprint, Android release, SDK, kernel release).

### No secondary kernel to kexec yet

Exynos 1330 has no upstream mainline support: no `exynos1330.dtsi`, no
clock or pinctrl drivers in mainline Linux. `pmos/aports/device/testing/linux-postmarketos-exynos1330/APKBUILD`
is a placeholder (`pkgver=0.0.0_git00000000`, empty `_base`/`_commit`), and
no `Image`, DTB (`exynos1330-a17x` or otherwise) or initramfs exists. The
kexec path can be built and staged, but there is nothing bootable to hand
it. Bring-up work is tracked in [PLAN.md](PLAN.md) and [STATUS.md](STATUS.md).

## `scripts/tempboot` CLI

Host requirements: Python 3.11+ and `adb` on `PATH` (or `ADB` pointing at
an adb executable or a `.py` mock), plus `git` for the gitignore guard.
`CONFIG` selects an alternate `config.toml` for `scripts/config`.
`scripts/tempboot` imports only the Python standard library and calls
`scripts/config get` with the same Python interpreter. It never invokes a
shell for adb commands and validates its own helper command strings.

```
scripts/tempboot profiles
scripts/tempboot doctor [--profile NAME]
scripts/tempboot fetch [--profile NAME]
scripts/tempboot root [--profile NAME] [--timeout SEC] [--interval SEC]
scripts/tempboot late-load [--profile NAME]
scripts/tempboot kexec build [tempboot-kexec args...]
scripts/tempboot kexec stage --kernel IMAGE --dtb DTB --initramfs INITRD
                             [--tools-dir DIR] [--remote-dir DIR]
scripts/tempboot kexec run [--remote-dir DIR] [--modules-only | --unload |
                            --entry HEX --segment FILE=PHYS ...] [--exec]
```

### `profiles`

Prints the pinned profile (`a17x-A176U1UES5AZD2`), its exact device fields,
the raw base URL, and each artifact with size and SHA-256. Exits 0.

### `doctor [--profile NAME]`

Read-only inspection. With no `--profile`, it checks every configured
profile; if `--profile` is given it must exist. It reads `getprop`,
`uname -r`, `getenforce`, `/proc/modules`, the boot state
(`ro.boot.warranty_bit`, `ro.boot.flash.locked`,
`ro.boot.verifiedbootstate`), whether `/dev/kexec` and the helper exist,
and whether the helper is live (`helper -c id` contains `uid=0(root)`). It
reports `kernelsu` as loaded/not loaded, checks each cached artifact, and
exits 1 with `next: no profile matches this device; nothing was pushed`
when nothing matches (a note explains `SM-A176U` has no published payload
and other models/firmwares are unsupported). `doctor` never pushes or
changes anything.

### `fetch [--profile NAME]`

Downloads missing or invalid artifacts into
`<firmware.dir>/tempboot/<profile>/` (default
`firmware/tempboot/a17x-A176U1UES5AZD2/`), one file at a time, atomically:
`.part` is removed on any failure, size is capped while downloading, and
size, SHA-256 and aarch64 ELF type are verified before `os.replace`.
Already-valid cached files are skipped. The cache directory (and parent
`firmware/`) must be gitignored; if not, it refuses before writing. A
mismatch or HTTP error exits non-zero and leaves no partial file.

### `root [--profile NAME] [--timeout SEC] [--interval SEC]`

Defaults: `--timeout 600`, `--interval 2`. Rejects non-positive timeout or
negative interval. Reads the device first; any mismatch prints every
mismatched field, adds the model note when relevant, pushes nothing and
exits 1. If the helper already answers `uid=0(root)`, it refuses
(`do not rerun the exploit`). All four artifacts must already be fetched
and valid.

Then it reads `/proc/sys/kernel/random/boot_id`, pushes the app to
`/data/local/tmp/a17x.so` (0644) and the helper to
`/data/local/tmp/cve-2026-43499-root` (0755), and launches:

```sh
nohup env SLIDE_SOURCE=tracefs EXPLOIT_ATTEMPTS=1 \
  P0_ATTEMPT_TIMEOUT_SEC=115 EXPLOIT_ATTEMPT_TIMEOUT_SEC=5400 \
  /data/local/tmp/cve-2026-43499-root \
  --run-payload /data/local/tmp/a17x.so \
  /data/local/tmp/cve-2026-43499-root \
  /data/local/tmp/a17x.log >/dev/null 2>&1 &
```

It polls the helper every `--interval` seconds until `helper -c "id;
getenforce"` returns `uid=0(root)`, printing the boot state and exiting 0.
If `boot_id` changes while polling, it exits 1 immediately with
`device rebooted while waiting for root (boot_id changed)` and the last 20
lines of the remote log (a PI/MCAST panic is the likely cause). On timeout
it exits 1 with the log tail. The device should be left about a minute
after boot before starting, as in the upstream test notes.

### `late-load [--profile NAME]`

Requires live helper root (`helper -c id` returns `uid=0(root)`), requires
the cached `ksud` artifact to be valid, refuses if `kernelsu` is already in
`/proc/modules`, pushes it to `/data/local/tmp/ksud-s25u-kdp` (0755), runs
`/data/local/tmp/cve-2026-43499-root --late-load` directly from `adb shell`
with a 180 s timeout, then verifies `kernelsu` appears in `/proc/modules`
and `getenforce` is exactly `Enforcing`. Exits non-zero with the command
output on any failure, including when the helper returned 0 but
verification failed. Reminder: after success the payload helper socket is
closed; do kexec work first.

### `kexec build [args...]`

Forwards all remaining arguments to `scripts/tempboot-kexec` through bash
(on Windows the script path is converted to a relative POSIX path because
Git Bash and WSL accept that from a native cwd). Returns the helper's exit
code. See the build helper section below.

### `kexec stage --kernel IMAGE --dtb DTB --initramfs INITRD [--tools-dir DIR] [--remote-dir DIR]`

Validates before pushing:

- kernel: at least 64 bytes, arm64 Linux Image magic `0x644d5241` at
  offset `0x38`;
- DTB: flattened device tree magic `0xd00dfeed` and a valid `totalsize`;
- initramfs: non-empty and one of gzip (`1f 8b`), xz, zstd, lz4, cpio newc
  (`070701`) or cpio crc (`070702`) magic;
- tools directory (default `firmware/tempboot/kexec`):
  `kexec_mod_arm64.ko`, `kexec_mod.ko` and `kexecctl` must exist and be
  64-bit little-endian aarch64 ELFs;
- remote directory (default `/data/local/tmp/tempboot`, override with
  `--remote-dir`): absolute path of `[A-Za-z0-9_./+-]` with no `..`.

Pushes `Image`, `dtb`, `initramfs`, `kexec_mod_arm64.ko`, `kexec_mod.ko`
and `kexecctl` to that remote directory and sets `kexecctl` executable
(0755). Prints the staged file table and the next-step hint.

### `kexec run [--remote-dir DIR] [--modules-only | --unload | --entry HEX --segment FILE=PHYS ...] [--exec]`

Requires live helper root; all `kexecctl ...` and `cat /proc/modules` calls
go through the payload helper (`helper -c "..."`), not through plain adb
shell. Conflict rules: `--unload` cannot be combined with `--modules-only`,
`--entry`, `--segment` or `--exec`; `--modules-only` cannot be combined
with `--entry`, `--segment` or `--exec`. A load run requires both `--entry`
and at least one `--segment`; hex addresses must be non-zero 64-bit values
and remote segment paths must be valid absolute paths (a bare file name is
resolved under `--remote-dir`).

- Module loading: verifies `kexecctl` and both `.ko` files exist; loads
  `kexec_mod_arm64.ko` first with `detect_el2=1`, then `kexec_mod.ko`,
  skipping modules already in `/proc/modules`. Each load is
  `kexecctl modload <remote>/<ko> [param]` with a 60 s timeout. It then
  checks `/dev/kexec` exists and `kexecctl loaded` prints `0` or `1`.
  `--modules-only` stops here.
- `--unload`: calls `kexecctl unload` and returns its output.
- Load: calls `kexecctl load --entry 0x... <remote>/<file>=0x...` for each
  segment (120 s timeout), then requires `kexecctl loaded` to print `1`.
  Without `--exec`, the image stays staged in RAM and nothing jumps.
- `--exec`: after successful load, prints the warning and calls
  `kexecctl exec`; the device should leave Android at that point.

### `scripts/tempboot-kexecctl.c`

Standalone root helper compiled into static aarch64 `kexecctl` (no libc
runtime surprises on Android; only raw syscalls and ioctls). Commands:

```text
kexecctl modload <module.ko> [param=value ...]   finit_module(fd, params, 0)
kexecctl load --entry HEX <file>=<phys> ...      install kexec image (max 16 segments)
kexecctl unload                                  unload image (ioctl with nr_segs=0)
kexecctl loaded                                  print "0" or "1" from /sys/kernel/kexec_loaded
kexecctl exec                                    jump to loaded image
```

Wire contract with `crosbreaker/kexec` `kernel/kexec_drv.c`:
`/dev/kexec` ioctl `0x45584542` (`LINUX_REBOOT_CMD_KEXEC - 1`) takes
`{ unsigned long entry; unsigned long nr_segs; struct kexec_segment *segs; unsigned long flags; }`
and calls `sys_kexec_load()`; `nr_segs == 0` unloads. ioctl `0x45584543`
(`LINUX_REBOOT_CMD_KEXEC`) calls `kernel_kexec()`. `kexecctl load` opens
each segment read-only, `mmap`s it, checks non-empty regular files, page
alignment of `phys` and rounded size, rejects overlapping physical ranges
and unknown `--` options, and unmaps after the ioctl. It reports
`EPERM` (missing `CAP_SYS_BOOT` or `kexec_load_disabled=1`), `EINVAL`
(segment layout/flags rejected), `EADDRNOTAVAIL` (unaligned/out-of-range
destination) and `EFAULT` (kernel could not read the list) with hints.
`modload` builds one space-joined parameter string capped at 4096 bytes and
calls `finit_module`. Arguments are validated; usage errors exit 2,
runtime failures exit 1.

## `scripts/tempboot-kexec` build helper

Pinned inputs (cloned into gitignored `src/tempboot/` if missing):

| Tree | URL | Commit |
|---|---|---|
| Downstream kernel source (A176B) | `https://github.com/physwizz/A176B.git` | `fa45e27b5c6a40391ff213ef7086495cdbcae732` |
| kexec-mod | `https://github.com/crosbreaker/kexec.git` | `d7dfa9c164dae13c48a7416cde38c2bf6dd3a553` |

Build constants: `KERNEL_VERSION=5.15.180-android13-3-32407857`,
`LOCALVERSION=-android13-3-32407857`,
`DEFCONFIG=s5e8535-a17xxx_defconfig`.

```text
scripts/tempboot-kexec [options]
  --kernel-src DIR   kernel source tree (default src/tempboot/A176B)
  --build-dir DIR    prepared kernel output (Module.symvers and
                     include/generated/autoconf.h); with --build-kernel
                     this is O= (default src/tempboot/A176B-build)
  --kexec-src DIR    crosbreaker/kexec checkout (default src/tempboot/kexec)
  --out DIR          output directory (default firmware/tempboot/kexec;
                     must be gitignored)
  --build-kernel     first run defconfig + Image with O=DIR to produce
                     Module.symvers; needs an arm64 LLVM/clang toolchain
  --jobs N           parallel jobs for --build-kernel (default nproc)
  -h, --help         usage
```

Requirements: `make`, `git`, an arm64 kernel toolchain for
`--build-kernel` (the target kernel is clang-built), and either
`ANDROID_NDK_HOME` with NDK clang (compiled with
`--target=aarch64-linux-android35`) or `aarch64-linux-gnu-gcc` for
`kexecctl` (`-O2 -static -Wall -Wextra -Werror`). Existing trees are reused;
if an existing git checkout is at a different HEAD it warns and continues,
and a non-git directory warns that the pin cannot be verified. Paths with
spaces break Kbuild, so keep source, build dir and out outside such paths.
The output directory is checked with `git check-ignore` when inside the
repo. `LLVM`, `CC`, `CROSS_COMPILE`, `CLANG_TRIPLE`, `HOSTCC`, `HOSTLD`,
`LD`, `AR`, `NM`, `OBJCOPY`, `OBJDUMP`, `STRIP` and `LLVM_IAS` are
propagated to the module make when set; `--build-kernel` defaults to
`LLVM=1` unless `LLVM` or `CC` is set.

The helper builds `KEXEC_SRC/kernel/kexec_mod.ko` and
`KEXEC_SRC/kernel/arch/arm64/kexec_mod_arm64.ko`, refuses if either file
is missing or if either module's `vermagic` does not contain
`5.15.180-android13-3-32407857`, copies them to `OUT/kexec_mod.ko` and
`OUT/kexec_mod_arm64.ko`, compiles `OUT/kexecctl`, and prints sizes and
SHA-256s when `sha256sum` exists. It then warns about the blockers below.

### Known arm64 blockers on this Samsung 5.15 GKI target

These are structural issues in the pinned `crosbreaker/kexec` revision, not
fixed by compiling it. The helper prints the same list after every build.

1. **No exported symbols between the modules.** The arm64 module calls
   `kexec_pa_symbol()` (defined in `kernel/arch/arm64/idmap.c` in the main
   module) from `idmap.c`, `cpu-reset.h` and `machine_kexec_compat.c`, but
   nothing in the pinned tree uses `EXPORT_SYMBOL` for it or any other
   cross-module symbol. Loading one module does not satisfy the other's
   unresolved symbol.
2. **`machine_kexec_post_load()` is never called.** The module's own
   `do_kexec_load()` path calls `machine_kexec_prepare()` and loads
   segments, but never calls `machine_kexec_post_load()`. That function is
   what copies `arm64_relocate_new_kernel` to the control page and sets
   `kimage->arch.kern_reloc`; it stays 0, and `machine_kexec()` passes
   `kern_reloc` to `cpu_soft_restart()`.
3. **`kimage->arch.dtb_mem` is never assigned.** The classic
   `kexec_load` path here never wires a DTB physical address into
   `kimage->arch.dtb_mem`, which `machine_kexec()` passes as the fourth
   argument to `cpu_soft_restart()`.
4. **EL2 / RKP / DEFEX / idmap / hyp shim.** `kexec_mod_arm64.ko` defaults
   to `detect_el2=1` and `shim_hyp=0`. The idmap setup, hyp vector shim and
   EL2 soft-restart path have not been verified on this Samsung 5.15 GKI
   target, where RKP and DEFEX protect privileged surfaces in EL2.
5. **Module load policy.** The A176B defconfig keeps `CONFIG_MODULES=y`,
   `CONFIG_MODVERSIONS=y`, `CONFIG_MODULE_SIG=y` (without
   `MODULE_SIG_FORCE`), `CONFIG_MODULE_SIG_PROTECT=y`, `CONFIG_KPROBES=y`,
   `CONFIG_KALLSYMS_ALL=y`, `CONFIG_PANIC_ON_OOPS=y`,
   `CONFIG_LOCALVERSION_AUTO=y`, clang LTO/CFI, and leaves `CONFIG_KEXEC`
   and `CONFIG_KEXEC_FILE` unset. `finit_module` still checks vermagic,
   modversion CRCs, CFI and the module signature policy, so matching
   `KERNEL_VERSION` alone is not sufficient.

`scripts/tempboot-kexec` only builds; loading is attempted later by
`scripts/tempboot kexec run` under the payload's per-boot root. Until the
blockers are fixed and tested on hardware, treat `kexec run` and
`kexecctl exec` as unverified.

## Runbook (exact SM-A176U1 on `A176U1UES5AZD2` only)

Host side first; device actions are for the owner of a device that matches
the profile.

```sh
scripts/config check
scripts/tempboot profiles
scripts/tempboot doctor          # expect "profile ...: MATCH" on the exact device
scripts/tempboot fetch           # cache under firmware/tempboot/a17x-A176U1UES5AZD2/
scripts/tempboot root            # wait; root is live for this boot only
scripts/tempboot doctor          # helper: ... live temp-root
```

Manual root check through the helper:

```sh
adb shell '/data/local/tmp/cve-2026-43499-root -c "id; getenforce"'
```

Expected: `uid=0(root) ... context=u:r:kernel:s0`, `Permissive`.

kexec path (only after a secondary kernel/DTB/initramfs exists and after
the arm64 blockers above are resolved):

```sh
# Prepare an arm64 prepared kernel build + host toolchain, then:
scripts/tempboot kexec build --build-kernel
# Outputs in firmware/tempboot/kexec: kexec_mod.ko, kexec_mod_arm64.ko, kexecctl

scripts/tempboot kexec stage \
  --kernel Image --dtb exynos1330-a17x.dtb --initramfs initramfs.cpio.gz

# Optional module-load smoke test (no image loaded, nothing jumps):
scripts/tempboot kexec run --modules-only

# Load an image at explicit physical addresses, then optionally jump:
scripts/tempboot kexec run \
  --entry 0x<hex> --segment Image=0x<phys> --segment dtb=0x<phys> ...
scripts/tempboot kexec run --entry 0x<hex> --segment Image=0x<phys> ... --exec

# Undo the load before jumping:
scripts/tempboot kexec run --unload
```

KernelSU late-load comes **last**, after kexec work, because it closes the
payload helper socket:

```sh
scripts/tempboot late-load        # verifies kernelsu in /proc/modules + Enforcing
adb install KernelSU_v3.3.1_32680-release.apk   # versionCode 32680, UAPI 5
adb shell am start -n me.weishu.kernelsu/.ui.MainActivity
```

Then reboot to clear everything. The bootloader remains locked and the
partition table is untouched by any of these commands.

## Failure matrix

| Symptom / error | Meaning | Action |
|---|---|---|
| `device does not match ...` (exit 1) | At least one of model/device/PDA/bootloader/fingerprint/Android/SDK/kernel differs from the pinned profile | Nothing was pushed. Only SM-A176U1 `A176U1UES5AZD2` is supported; SM-A176U has no published payload |
| `device unauthorized` | USB debugging prompt not accepted | Unlock phone, tap Allow (Always allow), retry |
| `device offline` | adb sees a stale/offline device | Reconnect cable, unlock, retry |
| `device rebooted while waiting for root (boot_id changed)` | Payload panicked at PI/MCAST and kernel rebooted | Log tail is printed. Wait about a minute after boot, rerun; nothing was flashed |
| `timed out after ... waiting for temp-root` | No root within timeout and no reboot | Log tail is printed. Reboot to clear state, wait, retry |
| `temp-root is already live on this boot` | Helper already returns `uid=0(root)` | Do not rerun; reboot to clear |
| `fetch ... failed` / artifact problem | HTTP error, wrong size/hash, non-ELF, or non-gitignored cache | Fix the cause; `.part` is removed; rerun `fetch` |
| `late-load ...` errors | No live helper root, `kernelsu` already loaded, helper returned non-zero, or verification (`kernelsu` in `/proc/modules`, `Enforcing`) failed | Only run after `root`; do kexec first; check helper output; reboot and retry if needed |
| `kexec stage` rejects | Kernel magic at 0x38, DTB magic/totalsize, initramfs magic, missing/non-aarch64-ELF tool, or bad remote dir | Supply valid artifacts; build tools with `kexec build` |
| `kexec run` asks for `--entry`/`--segment` | Physical addresses missing | Provide explicit non-zero hex `--entry` and `--segment FILE=PHYS`; never guess addresses |
| `modload ... failed` | `finit_module` rejected the module (vermagic/modversion/CFI/signature, or unresolved cross-module symbols) | Check `dmesg`/logcat; this is expected until the arm64 blockers are fixed; keep the exact `KERNEL_VERSION` build |
| `/dev/kexec is absent` | `kexec_mod` did not initialize | Check module load errors; do not proceed to `kexecctl load` |
| `kexecctl load` ioctl errors | `EPERM` missing `CAP_SYS_BOOT`/`kexec_load_disabled`; `EINVAL` rejected layout/flags; `EADDRNOTAVAIL` unaligned/out-of-range; `EFAULT` unreadable list | Run under helper root; check page alignment and segment ranges; inspect kernel log |
| `kexecctl exec` returns | `kernel_kexec()` returned instead of jumping | The device did not leave Android; treat as unverified/broken; reboot |
| `kexecctl load` local errors | Empty/non-regular file, >16 segments, unaligned phys, overlapping ranges, bad hex | Fix arguments; see usage text |

## Offline tests

`tests/tempboot/test_tempboot.py` has 58 tests and needs no device,
network, or aarch64 toolchain. It runs `scripts/tempboot` against
`tests/tempboot/mock/adb.py`, a stateful fake adb with per-scenario
knobs, and a local HTTP server for `fetch`. Where a host C compiler exists
(Linux/macOS/WSL; skipped on Windows), it compiles
`scripts/tempboot-kexecctl.c` for the host and exercises argument
validation; the Windows skip is that one C-compile test. The suite covers
config/profile values, doctor cases, fetch verification and atomicity,
root launch/poll/reboot/timeout paths, late-load success/failure checks,
kexec staging, module order/idempotence, load/exec/unload rules, and the
kexec build helper option/error paths.

```sh
python3 -I tests/tempboot/test_tempboot.py       # Linux / macOS / WSL
python tests/tempboot/test_tempboot.py           # Windows
python3 -I tests/config/test_config.py
scripts/config check
bash -n scripts/tempboot-kexec
```

What the tests do **not** prove: they use mocks and fake files, never run a
real `make` kernel/module build, never load a module on a device, never
speak to an Android device, and never fetch from GitHub unless a local
server is substituted in a test. Hardware verification claims on this page
are only those reported upstream for SM-A176U1 `A176U1UES5AZD2`.

## Next steps

1. Capture SM-A176U facts (stock firmware, PIT/GPT, DT, `/proc/iomem`, GPL
   source) and find out whether a payload exists for its firmware; do not
   reuse `A176U1UES5AZD2` offsets on another build.
2. Fix the kexec-mod arm64 blockers on the verified SM-A176U1 build, then
   exercise `kexec build -> stage -> run --modules-only` on hardware.
3. Bring up mainline Exynos 1330 (DT, clocks, pinctrl, early UART, storage)
   and produce a secondary `Image` + DTB + initramfs to hand to kexec.

See [PLAN.md](PLAN.md) for phases and blocks, [HARDWARE.md](HARDWARE.md)
for what is known about the hardware, [STATUS.md](STATUS.md) for the
strict per-block status, and [AGENT-HANDOFF.md](AGENT-HANDOFF.md) for the
current working state.
