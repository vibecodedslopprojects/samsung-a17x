#!/usr/bin/env python3
"""Stateful fake adb for tests/tempboot/test_tempboot.py.

Run as `python adb.py ...` (the CLI detects a *.py ADB path and uses the
current interpreter). State lives under $MOCK_STATE_DIR:

  remote/         pushed files, mirrored from device paths
                  (/data/local/tmp/a17x.so -> $MOCK_STATE_DIR/remote/data/local/tmp/a17x.so)
  live            present while the payload temp-root helper socket is live
  boot_id         current boot id (default 11111111-2222-3333-4444-555555555555)
  modules         loaded module names, one per line (kexec_mod_arm64, kexec_mod)
  loaded          /sys/kernel/kexec_loaded value, 0 or 1
  late_loaded     present after a successful KernelSU --late-load
                  (prints kernelsu in /proc/modules and Enforcing)

Env knobs:
  MOCK_STATE            adb state, default "device"; "unauthorized"/"offline" fail get-state
  MOCK_MODEL, MOCK_DEVICE, MOCK_FIRMWARE, MOCK_BOOTLOADER, MOCK_FINGERPRINT,
  MOCK_RELEASE, MOCK_SDK, MOCK_WARRANTY, MOCK_LOCKED, MOCK_VBSTATE
  MOCK_KERNEL           uname -r, default 5.15.180-android13-3-32407857
  MOCK_EXPLOIT          ok (default) | panic (reboot: new boot_id, no root) |
                        hang (log only, never roots)
  MOCK_PUSH_FAIL        comma separated remote basenames (or "all") whose push fails
  MOCK_NO_HELPER        helper binary does not exist
  MOCK_LATE_LOAD_BAD    --late-load prints "Killed" and exits 1
  MOCK_LATE_LOAD_VERIFY_BAD  --late-load exits 0 silently but sets nothing
  MOCK_NO_DEV_KEXEC     /dev/kexec never appears (module verification failure)
  MOCK_LOADED_BAD       kexecctl loaded prints 2
  MOCK_ENFORCING=1      getenforce prints Enforcing without KernelSU
  MOCK_LOG              append every adb argv line here
"""
import os
import shlex
import sys
import uuid
from pathlib import Path

HELPER = "/data/local/tmp/cve-2026-43499-root"
KSUD = "/data/local/tmp/ksud-s25u-kdp"
KEXECCTL_SUFFIX = "/kexecctl"
DEFAULT_BOOT_ID = "11111111-2222-3333-4444-555555555555"
REBOOT_BOOT_ID = "22222222-3333-4444-5555-666666666666"
TARGET_KERNEL = "5.15.180-android13-3-32407857"

DEFAULT_PROPS = {
    "ro.product.model": "SM-A176U1",
    "ro.product.device": "a17x",
    "ro.build.PDA": "A176U1UES5AZD2",
    "ro.bootloader": "A176USQS5AZD2",
    "ro.build.fingerprint": (
        "samsung/a17xue/a17x:16/BP2A.250605.031.A3/"
        "A176U1UES5AZD2_OYM5AZD2:user/release-keys"
    ),
    "ro.build.version.release": "16",
    "ro.build.version.sdk": "36",
    "ro.boot.warranty_bit": "0",
    "ro.boot.flash.locked": "1",
    "ro.boot.verifiedbootstate": "green",
}
ENV_PROPS = {
    "ro.product.model": "MOCK_MODEL",
    "ro.product.device": "MOCK_DEVICE",
    "ro.build.PDA": "MOCK_FIRMWARE",
    "ro.bootloader": "MOCK_BOOTLOADER",
    "ro.build.fingerprint": "MOCK_FINGERPRINT",
    "ro.build.version.release": "MOCK_RELEASE",
    "ro.build.version.sdk": "MOCK_SDK",
    "ro.boot.warranty_bit": "MOCK_WARRANTY",
    "ro.boot.flash.locked": "MOCK_LOCKED",
    "ro.boot.verifiedbootstate": "MOCK_VBSTATE",
}


def truthy(name):
    return os.environ.get(name, "").lower() in ("1", "true", "yes")


class Mock:
    def __init__(self, state_dir):
        self.dir = Path(state_dir)
        self.remote_root = self.dir / "remote"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.remote_root.mkdir(parents=True, exist_ok=True)

    # --- state files ---
    def live(self):
        return (self.dir / "live").exists()

    def set_live(self, on):
        p = self.dir / "live"
        if on:
            p.write_text("socket\n")
        else:
            p.unlink(missing_ok=True)

    def boot_id(self):
        p = self.dir / "boot_id"
        if p.exists() and p.read_text().strip():
            return p.read_text().strip()
        return DEFAULT_BOOT_ID

    def reboot(self):
        (self.dir / "boot_id").write_text(REBOOT_BOOT_ID + "\n")

    def modules(self):
        p = self.dir / "modules"
        mods = [ln.strip() for ln in p.read_text().splitlines() if ln.strip()] if p.exists() else []
        if (self.dir / "late_loaded").exists() and "kernelsu" not in mods:
            mods.append("kernelsu")
        return mods

    def set_modules(self, mods):
        (self.dir / "modules").write_text("".join(m + "\n" for m in mods))

    def add_module(self, mod):
        mods = self.modules()
        if mod not in mods:
            mods.append(mod)
        self.set_modules(mods)

    def modules_loaded(self):
        mods = self.modules()
        return "kexec_mod_arm64" in mods and "kexec_mod" in mods

    def dev_kexec(self):
        return self.modules_loaded() and not truthy("MOCK_NO_DEV_KEXEC")

    def loaded(self):
        p = self.dir / "loaded"
        if p.exists() and p.read_text().strip():
            return p.read_text().strip()
        return "0"

    def set_loaded(self, val):
        (self.dir / "loaded").write_text(f"{val}\n")

    def remote(self, remote_path):
        if not remote_path.startswith("/"):
            raise ValueError(f"remote path must be absolute: {remote_path}")
        rel = remote_path.lstrip("/")
        if ".." in Path(rel).parts:
            raise ValueError(f"remote path has ..: {remote_path}")
        return self.remote_root / rel

    def exists(self, remote_path):
        if remote_path == HELPER:
            return not truthy("MOCK_NO_HELPER")
        if remote_path == "/dev/kexec":
            return self.dev_kexec()
        try:
            return self.remote(remote_path).exists()
        except ValueError:
            return False

    # --- props ---
    def props(self):
        out = dict(DEFAULT_PROPS)
        for key, env in ENV_PROPS.items():
            if env in os.environ:
                out[key] = os.environ[env]
        return out

    def kernel(self):
        return os.environ.get("MOCK_KERNEL", TARGET_KERNEL)

    def enforcing(self):
        return (self.dir / "late_loaded").exists() or truthy("MOCK_ENFORCING")

    def module_lines(self):
        lines = []
        for m in self.modules():
            if m == "kernelsu":
                lines.append("kernelsu 241664 0 - Live 0x0000000000000000 (OE)")
            else:
                lines.append(f"{m} 16384 0 - Live 0x0000000000000000 (O)")
        return lines

    # --- helpers ---
    def write_log(self, remote_path, lines):
        p = self.remote(remote_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("".join(line.rstrip("\n") + "\n" for line in lines))

    def run_payload(self, app, runner, log):
        if self.live():
            return 1, "", "payload already running (mock)\n"
        if not self.remote(app).is_file() or not self.remote(runner).is_file():
            return 1, "", "payload/runner missing on device (mock)\n"
        mode = os.environ.get("MOCK_EXPLOIT", "ok")
        if mode == "ok":
            self.write_log(log, [
                "[*] starting attempt 1/1 (mock)",
                "[+] slide-kaslr-ok source=tracefs",
                "[*] mm leaked=ffffff804576fc00 base=ffffff8045768000 object_index=32",
                "[*] root umh result wake=1 complete=1 retval=0 socket=1",
                "[+] exploit completed attempt=1/1",
            ])
            self.set_live(True)
        elif mode == "panic":
            self.reboot()
            self.set_live(False)
            self.write_log(log, [
                "[*] starting attempt 1/1 (mock)",
                "[!] panic at PI/MCAST, rebooting (mock)",
            ])
        elif mode == "hang":
            self.set_live(False)
            self.write_log(log, [
                "[*] starting attempt 1/1 (mock)",
                "[..] still exploiting, no root yet (mock)",
            ])
        else:
            return 1, "", f"unknown MOCK_EXPLOIT={mode!r}\n"
        return 0, "", ""

    def late_load(self):
        if not self.live():
            return 1, "", "late-load: no temp-root helper socket (mock)\n"
        if not self.remote(KSUD).is_file():
            return 1, "", f"late-load: {KSUD}: No such file or directory (mock)\n"
        if truthy("MOCK_LATE_LOAD_BAD"):
            return 1, "", "Killed\n"
        self.set_live(False)
        if truthy("MOCK_LATE_LOAD_VERIFY_BAD"):
            return 0, "", ""
        (self.dir / "late_loaded").write_text("1\n")
        return 0, "", ""

    def kexecctl(self, argv):
        sub = argv[0] if argv else ""
        if sub == "modload":
            if len(argv) < 2:
                return 2, "", "kexecctl: modload needs a module path\n"
            mod_path = argv[1]
            if not self.remote(mod_path).is_file():
                return 1, "", f"kexecctl: open {mod_path}: No such file or directory\n"
            base = Path(mod_path).name
            if base == "kexec_mod_arm64.ko":
                mod = "kexec_mod_arm64"
            elif base == "kexec_mod.ko":
                mod = "kexec_mod"
            else:
                return 1, "", f"kexecctl: finit_module {mod_path}: Invalid argument (22)\n"
            if mod in self.modules():
                return 1, "", f"kexecctl: finit_module {mod_path}: File exists (17)\n"
            self.add_module(mod)
            return 0, f"modload: {mod_path} ok\n", ""
        if sub == "loaded":
            if not self.modules_loaded() or not self.dev_kexec():
                return 1, "", "kexecctl: open /sys/kernel/kexec_loaded: No such file or directory\n"
            if truthy("MOCK_LOADED_BAD"):
                return 0, "2\n", ""
            return 0, self.loaded() + "\n", ""
        if sub == "load":
            if not self.dev_kexec():
                return 1, "", "kexecctl: open /dev/kexec: No such file or directory\n"
            entry = None
            segs = []
            i = 1
            while i < len(argv):
                if argv[i] == "--entry":
                    if i + 1 >= len(argv):
                        return 2, "", "kexecctl: --entry needs a non-zero hex address\n"
                    entry = argv[i + 1]
                    i += 2
                    continue
                segs.append(argv[i])
                i += 1
            if entry is None:
                return 2, "", "kexecctl: load needs --entry <hex>\n"
            try:
                entry_val = int(entry, 16)
            except ValueError:
                return 2, "", "kexecctl: --entry needs a non-zero hex address\n"
            if entry_val <= 0:
                return 2, "", "kexecctl: --entry needs a non-zero hex address\n"
            if not segs:
                return 2, "", "kexecctl: load needs at least one <file>=<phys> segment\n"
            for seg in segs:
                if "=" not in seg:
                    return 2, "", f"kexecctl: segment must be <file>=<phys>: {seg}\n"
                path_part, _, phys = seg.partition("=")
                try:
                    phys_val = int(phys, 16)
                except ValueError:
                    return 2, "", f"kexecctl: {path_part}: bad physical address {phys}\n"
                if phys_val <= 0:
                    return 2, "", f"kexecctl: {path_part}: bad physical address {phys}\n"
                if not self.remote(path_part).is_file():
                    return 1, "", f"kexecctl: open {path_part}: No such file or directory\n"
            self.set_loaded("1")
            return 0, f"load: entry 0x{entry_val:x}, {len(segs)} segment(s) ok\n", ""
        if sub == "unload":
            if len(argv) != 1:
                return 2, "", "kexecctl: unload takes no arguments\n"
            if not self.dev_kexec():
                return 1, "", "kexecctl: open /dev/kexec: No such file or directory\n"
            self.set_loaded("0")
            return 0, "unload: ok\n", ""
        if sub == "exec":
            if len(argv) != 1:
                return 2, "", "kexecctl: exec takes no arguments\n"
            if not self.dev_kexec():
                return 1, "", "kexecctl: open /dev/kexec: No such file or directory\n"
            if self.loaded() != "1":
                return 1, "", "kexecctl: ioctl KEXEC_EXEC failed: Invalid argument (22)\n"
            return 0, "exec: kernel_kexec returned (the kernel did not jump)\n", ""
        return 2, "", f"kexecctl: unknown command {sub}\n"

    def pseudo(self, argv):
        if not self.live():
            return 1, "", "helper: no live root daemon socket (mock)\n"
        name = argv[0] if argv else ""
        if name == "id":
            return 0, "uid=0(root) gid=0(root) groups=0(root) context=u:r:kernel:s0\n", ""
        if name == "getenforce":
            return 0, ("Enforcing\n" if self.enforcing() else "Permissive\n"), ""
        if name == "cat" and len(argv) == 2 and argv[1] == "/proc/modules":
            lines = self.module_lines()
            return 0, ("".join(ln + "\n" for ln in lines) if lines else ""), ""
        if name in ("test", "["):
            args = argv[1:]
            if name == "[" and args and args[-1] == "]":
                args = args[:-1]
            if len(args) == 2 and args[0] in ("-e", "-f", "-x"):
                return (0 if self.exists(args[1]) else 1), "", ""
            return 2, "", f"{name}: unsupported test form (mock)\n"
        if name.endswith(KEXECCTL_SUFFIX):
            if not self.remote(name).is_file():
                return 127, "", f"sh: {name}: not found\n"
            return self.kexecctl(argv[1:])
        return 127, "", f"sh: {name}: not found\n"

    def pseudo_script(self, script):
        # Supports `cmd1; cmd2` and short-circuiting `cmd1 && cmd2`.
        out, err = [], []
        last_rc = 0
        for group in script.split(";"):
            group = group.strip()
            if not group:
                continue
            for cmd in group.split("&&"):
                cmd = cmd.strip()
                if not cmd:
                    continue
                try:
                    argv = shlex.split(cmd)
                except ValueError as x:
                    out.append("")
                    err.append(f"sh: syntax error: {x}\n")
                    last_rc = 2
                    break
                rc, o, e = self.pseudo(argv)
                out.append(o)
                err.append(e)
                last_rc = rc
                if rc != 0:
                    break
        return last_rc, "".join(out), "".join(err)

    def helper(self, argv):
        if truthy("MOCK_NO_HELPER"):
            return 127, "", f"sh: {HELPER}: not found\n"
        if not argv:
            return 2, "", "usage: cve-2026-43499-root [-c CMD | --run-payload APP RUNNER LOG | --late-load]\n"
        if argv[0] == "--run-payload":
            if len(argv) != 4:
                return 2, "", "usage: --run-payload APP RUNNER LOG\n"
            return self.run_payload(*argv[1:4])
        if argv[0] == "--late-load":
            return self.late_load()
        if argv[0] == "-c":
            if len(argv) != 2:
                return 2, "", "usage: -c CMD\n"
            return self.pseudo_script(argv[1])
        return 2, "", f"unknown helper option {argv[0]}\n"

    # --- adb verbs ---
    def shell(self, cmd):
        if cmd == "getprop":
            out = "".join(f"[{k}]: [{v}]\n" for k, v in self.props().items())
            return 0, out, ""
        if cmd.startswith("getprop "):
            key = cmd.split(" ", 1)[1].strip()
            return 0, self.props().get(key, "") + "\n", ""
        if cmd == "uname -r":
            return 0, self.kernel() + "\n", ""
        if cmd == "cat /proc/version":
            return 0, f"Linux version {self.kernel()} (mock) (clang version 17.0.0) #1 SMP PREEMPT\n", ""
        if cmd == "cat /proc/sys/kernel/random/boot_id":
            return 0, self.boot_id() + "\n", ""
        if cmd == "cat /proc/modules":
            lines = self.module_lines()
            return 0, ("".join(ln + "\n" for ln in lines) if lines else ""), ""
        if cmd == "grep kernelsu /proc/modules":
            for ln in self.module_lines():
                if ln.split()[0] == "kernelsu":
                    return 0, ln + "\n", ""
            return 1, "", ""
        if cmd == "getenforce":
            return 0, ("Enforcing\n" if self.enforcing() else "Permissive\n"), ""
        if cmd.startswith("chmod "):
            parts = cmd.split()
            if len(parts) != 3:
                return 2, "", "chmod: usage (mock)\n"
            if not self.exists(parts[2]):
                return 1, "", f"chmod: {parts[2]}: No such file or directory\n"
            return 0, "", ""
        if cmd.startswith("tail "):
            parts = cmd.split()
            try:
                if parts[1] == "-n":
                    n = int(parts[2])
                    path = parts[3]
                else:
                    return 127, "", f"mock adb: unsupported shell command: {cmd}\n"
            except (IndexError, ValueError):
                return 127, "", f"mock adb: unsupported shell command: {cmd}\n"
            p = self.remote(path)
            if not p.is_file():
                return 1, "", ""
            lines = p.read_text(errors="replace").splitlines()
            return 0, "".join(ln + "\n" for ln in lines[-n:]), ""
        if cmd.startswith("["):
            try:
                argv = shlex.split(cmd)
            except ValueError:
                return 127, "", "mock adb: bad test syntax\n"
            if argv and argv[0] == "[" and argv[-1] == "]":
                argv = argv[:-1]
                if len(argv) == 3 and argv[1] in ("-e", "-f", "-x"):
                    return (0 if self.exists(argv[2]) else 1), "", ""
            return 127, "", f"mock adb: unsupported shell command: {cmd}\n"
        if cmd.startswith("test "):
            try:
                argv = shlex.split(cmd)
            except ValueError:
                return 127, "", "mock adb: bad test syntax\n"
            if len(argv) == 3 and argv[1] in ("-e", "-f", "-x"):
                return (0 if self.exists(argv[2]) else 1), "", ""
            return 127, "", f"mock adb: unsupported shell command: {cmd}\n"
        if cmd.startswith("nohup "):
            return self.shell_nohup(cmd)
        if cmd.startswith(HELPER + " ") or cmd == HELPER:
            try:
                argv = shlex.split(cmd)
            except ValueError as x:
                return 2, "", f"helper: bad quoting: {x}\n"
            return self.helper(argv[1:])
        if cmd.startswith("sh -c "):
            try:
                argv = shlex.split(cmd)
            except ValueError as x:
                return 2, "", f"sh: {x}\n"
            return self.pseudo_script(argv[2]) if len(argv) == 3 else (2, "", "sh: bad -c\n")
        return 127, "", f"mock adb: unsupported shell command: {cmd}\n"

    def shell_nohup(self, cmd):
        try:
            tokens = shlex.split(cmd)
        except ValueError as x:
            return 2, "", f"nohup: bad quoting: {x}\n"
        if tokens[0] != "nohup" or tokens[1:2] != ["env"]:
            return 2, "", "mock adb: nohup launch must be `nohup env ...`\n"
        try:
            idx = tokens.index(HELPER)
        except ValueError:
            return 2, "", "mock adb: nohup launch missing the payload runner\n"
        env_tokens = tokens[2:idx]
        tail = tokens[idx + 1:]
        # Drop shell redirections / background operator from shlex tokens.
        clean = []
        for t in tail:
            if t in ("&",) or t.startswith(">") or t.startswith("2>"):
                break
            clean.append(t)
        required = {
            "SLIDE_SOURCE=tracefs",
            "EXPLOIT_ATTEMPTS=1",
            "P0_ATTEMPT_TIMEOUT_SEC=115",
            "EXPLOIT_ATTEMPT_TIMEOUT_SEC=5400",
        }
        missing = required - set(env_tokens)
        if missing:
            return 2, "", f"mock adb: launch env missing {sorted(missing)}\n"
        if "&" not in tokens:
            return 2, "", "mock adb: launch must be backgrounded with &\n"
        return self.helper(clean)

    def run(self, argv):
        if not argv:
            print("mock adb: no arguments", file=sys.stderr)
            return 2
        cmd = argv[0]
        rest = argv[1:]
        if cmd == "version":
            print("Android Debug Bridge version 1.0.41 (mock tempboot)")
            return 0
        if cmd == "get-state":
            state = os.environ.get("MOCK_STATE", "device")
            if state == "device":
                print("device")
                return 0
            if state == "unauthorized":
                print("error: device unauthorized.\nThis adb server's $ADB_VENDOR_KEYS is not set\n"
                      "Try 'adb kill-server' if that seems wrong.", file=sys.stderr)
            else:
                print(f"error: device {state}", file=sys.stderr)
            return 1
        if cmd == "get-serialno":
            print("R58MOCKTEMPBOOT")
            return 0
        if cmd == "push":
            if len(rest) != 2:
                print("adb: usage: adb push LOCAL REMOTE", file=sys.stderr)
                return 2
            local, remote = rest
            fail_list = [x.strip() for x in os.environ.get("MOCK_PUSH_FAIL", "").split(",") if x.strip()]
            if "all" in fail_list or Path(remote).name in fail_list:
                print(f"adb: error: failed to copy '{local}' to '{remote}': remote write failed", file=sys.stderr)
                return 1
            lp = Path(local)
            if not lp.is_file():
                print(f"adb: error: cannot stat '{local}': No such file or directory", file=sys.stderr)
                return 1
            dst = self.remote(remote)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(lp.read_bytes())
            print(f"{local}: 1 file pushed, 0 skipped. (mock)")
            return 0
        if cmd == "shell":
            script = " ".join(rest)
            rc, out, err = self.shell(script)
            sys.stdout.write(out)
            sys.stderr.write(err)
            return rc
        print(f"mock adb: unsupported command: {' '.join(argv)}", file=sys.stderr)
        return 1


def main():
    log = os.environ.get("MOCK_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(" ".join(sys.argv[1:]) + "\n")
    state_dir = os.environ.get("MOCK_STATE_DIR")
    if not state_dir:
        print("mock adb: MOCK_STATE_DIR is not set", file=sys.stderr)
        return 2
    return Mock(state_dir).run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
