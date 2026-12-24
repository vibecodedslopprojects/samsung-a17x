# postmarketOS Duranium on the Samsung Galaxy A17 5G (SM-A176U)

Part of [exynos-linux](https://exynos-linux.github.io): upstream Linux on
Samsung Exynos devices, with [postmarketOS](https://postmarketos.org)
Duranium on top. Not an official postmarketOS or Samsung project.

| | |
|---|---|
| Device | Samsung Galaxy A17 5G (SM-A176U), Exynos 1330 |
| Status | bring-up: no bootable image yet ([docs/STATUS.md](docs/STATUS.md)) |
| Temp-root route | per-boot helper, hardware-verified only on sister `SM-A176U1` / `A176U1UES5AZD2` ([docs/TEMPBOOT.md](docs/TEMPBOOT.md)) |
| Community | [Discord](https://discord.gg/exynos-linux) |

## Status

There is **no installable postmarketOS Duranium image** for this device:
no bootable kernel/DTB, no boot chain and no verified installer path.
`./setup.sh` is the template installer and its device values/hooks are not
validated for this port; do not run it expecting a working install. The
device and kernel aports are work-in-progress placeholders, and no images
have been built or published.

What does exist today:

- `scripts/tempboot` and `scripts/tempboot-kexec`: host tooling for a
  per-boot temp-root chain (CVE-2026-43499 payload from Root My Galaxy
  PR #426), optional KernelSU v3.3.1 late-load, and kexec-mod arm64
  build/stage/run. It never flashes a partition, never unlocks the
  bootloader and never writes outside gitignored `firmware/` and the
  phone's `/data/local/tmp`.
- Hardware verification is external and limited to the **sister model
  SM-A176U1 on exact firmware `A176U1UES5AZD2`** (Android 16, kernel
  `5.15.180-android13-3-32407857`): temp root (attempt 2; attempt 1
  panicked and rebooted) and KernelSU late-load were reported working,
  per boot, with the bootloader unchanged. The target **SM-A176U has no
  published payload**, and no kexec-mod load, kexec jump or bootable
  kernel has been verified on hardware. See
  [docs/TEMPBOOT.md](docs/TEMPBOOT.md) for the chain, pinned SHA-256s, CLI,
  kexec-mod blockers and failure matrix.

CI and release plumbing from the device template is still in the tree
(`docs/RELEASES.md`), but nothing is published: `[update] fingerprint` is
empty and no release channel has a device-verified export.

## Development

- What works and what is not built: [docs/STATUS.md](docs/STATUS.md);
  hardware map: [docs/HARDWARE.md](docs/HARDWARE.md); plan and starting
  trees: [docs/PLAN.md](docs/PLAN.md); temp-root/kexec path:
  [docs/TEMPBOOT.md](docs/TEMPBOOT.md); tests:
  [docs/TESTPLAN.md](docs/TESTPLAN.md)
- Layout: [docs/STRUCTURE.md](docs/STRUCTURE.md), configuration:
  [config.toml](config.toml) / [docs/CONFIG.md](docs/CONFIG.md)
- Offline checks that run today:

  ```sh
  scripts/config check
  python3 -I tests/config/test_config.py
  python3 -I tests/tempboot/test_tempboot.py
  bash -n scripts/tempboot-kexec
  ```

- A local image build with `scripts/build-image` cannot produce a working
  image until a mainline kernel/DTB exists for Exynos 1330.
- Agents: [CLAUDE.md](CLAUDE.md), current state:
  [docs/AGENT-HANDOFF.md](docs/AGENT-HANDOFF.md)

## License

Our code: GPL-2.0 (see [LICENSE](LICENSE)) unless a file says otherwise.
postmarketOS, its packages and the upstream projects keep their own
licenses. Samsung's firmware is Samsung's and is never distributed here.
