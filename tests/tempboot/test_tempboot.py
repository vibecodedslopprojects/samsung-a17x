#!/usr/bin/env python3
"""Offline tests for scripts/tempboot, scripts/tempboot-kexec and the
scripts/tempboot-kexecctl.c helper.

    python3 -I tests/tempboot/test_tempboot.py -v

Uses tests/tempboot/mock/adb.py as a stateful fake adb, a local HTTP server
for fetch, and (when a host C compiler exists) compiles kexecctl for the
argument-handling checks. Needs no device, no network and no aarch64
toolchain. Work directory: build/test-tempboot (gitignored).
"""
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
TEMPBOOT = ROOT / "scripts" / "tempboot"
MOCK_ADB = ROOT / "tests" / "tempboot" / "mock" / "adb.py"
WORK = ROOT / "build" / "test-tempboot"
TARGET_PROFILE = "a17x-A176U1UES5AZD2"
TARGET_FINGERPRINT = (
    "samsung/a17xue/a17x:16/BP2A.250605.031.A3/"
    "A176U1UES5AZD2_OYM5AZD2:user/release-keys"
)
TARGET_KERNEL = "5.15.180-android13-3-32407857"
REMOTE_STAGE = "/data/local/tmp/tempboot"
HELPER = "/data/local/tmp/cve-2026-43499-root"


def elf_aarch64(size=64, fill=0x41):
    """A minimal 64-bit little-endian aarch64 ELF header plus fill bytes."""
    head = b"\x7fELF\x02\x01\x01" + b"\x00" * 11 + (183).to_bytes(2, "little")
    if size < len(head):
        raise ValueError("ELF stub must be at least 20 bytes")
    return head + bytes([fill]) * (size - len(head))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class ArtifactServer:
    """Local HTTP server for fetch tests: path -> body bytes."""

    def __init__(self, files):
        self.files = dict(files)
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.requests.append(self.path)
                body = outer.files.get(self.path)
                if body is None:
                    msg = b"not found\n"
                    self.send_response(404)
                    self.send_header("Content-Length", str(len(msg)))
                    self.end_headers()
                    self.wfile.write(msg)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self):
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=10)


class TempbootCase(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(prefix="t-", dir=WORK))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.log = self.tmp / "adb.log"
        self.fw_rel = (self.tmp / "fw").relative_to(ROOT).as_posix()
        self.config = self.write_config()

    # --- environment ---------------------------------------------------
    def write_config(self, firmware_rel=None, name="config.toml"):
        text = (ROOT / "config.toml").read_text(encoding="utf-8")
        old = 'dir = "firmware"'
        self.assertEqual(text.count(old), 1)
        text = text.replace(old, f'dir = "{firmware_rel or self.fw_rel}"')
        p = self.tmp / name
        p.write_text(text, encoding="utf-8")
        return p

    @property
    def cache(self):
        return ROOT / self.fw_rel / "tempboot"

    def cli(self, *args, env=None, config=None, timeout=90, cwd=None):
        e = {
            k: v for k, v in os.environ.items()
            if not k.startswith("MOCK_") and k not in ("CONFIG", "ADB")
        }
        e.update({
            "ADB": str(MOCK_ADB),
            "MOCK_STATE_DIR": str(self.state),
            "MOCK_LOG": str(self.log),
            "CONFIG": str(config or self.config),
            "PYTHONIOENCODING": "utf-8",
        })
        if env:
            e.update(env)
        return subprocess.run(
            [sys.executable, str(TEMPBOOT), *args],
            cwd=str(cwd or ROOT), env=e, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )

    def load_tempboot(self):
        loader = importlib.machinery.SourceFileLoader("tempboot_under_test", str(TEMPBOOT))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        self.addCleanup(lambda: sys.modules.pop(spec.name, None))
        loader.exec_module(mod)
        mod.ADB = str(MOCK_ADB)
        return mod

    def main(self, tb, args, env=None):
        base = {
            "ADB": str(MOCK_ADB),
            "MOCK_STATE_DIR": str(self.state),
            "MOCK_LOG": str(self.log),
            "CONFIG": str(self.config),
        }
        base.update(env or {})
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, base, clear=False):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = tb.main(args)
        return rc, out.getvalue(), err.getvalue()

    def seed_state(self, name, text=""):
        (self.state / name).write_text(text, encoding="utf-8")

    def remote_path(self, remote, mock_root=None):
        return (mock_root or self.state) / "remote" / remote.lstrip("/")

    def log_text(self):
        return self.log.read_text(encoding="utf-8", errors="replace") if self.log.exists() else ""

    # --- profiles and artifacts ---------------------------------------
    def synthetic_profile(self, artifacts, **over):
        p = {
            "model": "SM-A176U1",
            "device": "a17x",
            "firmware": "A176U1UES5AZD2",
            "bootloader": "A176USQS5AZD2",
            "kernel": TARGET_KERNEL,
            "fingerprint": TARGET_FINGERPRINT,
            "android": "16",
            "sdk": "36",
            "verified": "synthetic test profile",
            "note": "synthetic test profile",
            "artifacts": artifacts,
        }
        p.update(over)
        return p

    def make_spec(self, name, data, prefix="artifacts"):
        return {"path": f"{prefix}/{name}", "size": len(data), "sha256": sha256(data)}

    def place(self, cache, spec, data):
        cache.mkdir(parents=True, exist_ok=True)
        dest = cache / spec["path"].rsplit("/", 1)[-1]
        dest.write_bytes(data)
        return dest

    # --- kexec fixtures ------------------------------------------------
    def stage_files(self):
        d = self.tmp / "boot"
        d.mkdir(exist_ok=True)
        image = d / "Image"
        image.write_bytes(
            b"\x00" * 0x38 + (0x644D5241).to_bytes(4, "little") + b"\x00" * 0x24
        )
        dtb = d / "dtb"
        dtb.write_bytes(b"\xd0\x0d\xfe\xed" + (40).to_bytes(4, "big") + b"\x00" * 56)
        initramfs = d / "initramfs"
        initramfs.write_bytes(b"\x1f\x8b\x08\x00" + b"mock initramfs")
        tools = d / "tools"
        tools.mkdir(exist_ok=True)
        (tools / "kexec_mod_arm64.ko").write_bytes(elf_aarch64(80, 0x41))
        (tools / "kexec_mod.ko").write_bytes(elf_aarch64(80, 0x42))
        (tools / "kexecctl").write_bytes(elf_aarch64(80, 0x43))
        return {"image": image, "dtb": dtb, "initramfs": initramfs,
                "tools": tools, "dir": d}

    def stage_args(self, files, *extra, remote=None):
        args = [
            "kexec", "stage",
            "--kernel", str(files["image"]),
            "--dtb", str(files["dtb"]),
            "--initramfs", str(files["initramfs"]),
            "--tools-dir", str(files["tools"]),
        ]
        if remote is not None:
            args += ["--remote-dir", remote]
        return args + list(extra)

    def stage_now(self, remote=None):
        files = self.stage_files()
        r = self.cli(*self.stage_args(files, remote=remote))
        self.assertEqual(r.returncode, 0, r.stderr)
        return files


class ConfigAndProfiles(TempbootCase):
    def config_get(self, key):
        env = {k: v for k, v in os.environ.items() if k != "CONFIG"}
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "config"), "get", key],
            cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip().splitlines()

    def test_verified_config_values(self):
        self.assertEqual(
            self.config_get("android.firmware_pattern"),
            [r"(A176U1|A176U|A176B|A176W|A1760|S176V)[A-Z0-9]{8}"],
        )
        self.assertEqual(self.config_get("installer.backup_readonly"), ["sec_efs"])
        protected = self.config_get("installer.protected")
        for name in ("init_boot", "vendor_boot", "vbmeta_system", "sec_efs", "efs",
                     "bootloader", "vbmeta_samsung", "dtbo"):
            self.assertIn(name, protected)
        self.assertEqual(len(protected), len(set(protected)), "duplicate protected entry")

    def test_config_check_ok(self):
        env = {k: v for k, v in os.environ.items() if k != "CONFIG"}
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "config"), "check"],
            cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_profiles_lists_pinned_manifest(self):
        r = self.cli("profiles")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertIn(f"{TARGET_PROFILE}: SM-A176U1 / A176U1UES5AZD2", out)
        self.assertIn("verified: 2026-10-23", out)
        self.assertIn("5.15.180-android13-3-32407857", out)
        self.assertIn("A176USQS5AZD2", out)
        self.assertIn(TARGET_FINGERPRINT, out)
        self.assertIn("caa212486386ef1f933214c65bb7c533ba5d3f9d", out)
        for key, path, size, sha in (
            ("app", "artifacts/a17x-A176U1UES5AZD2/cve-2026-43499-app.so", 130224,
             "258b4ecb6b6f317a7282e1030b44185ba3807c7e9c699ff81204bf786058616b"),
            ("root", "artifacts/a17x-A176U1UES5AZD2/cve-2026-43499-root", 27072,
             "be5a00fbf1dcce576fa5f18df99cdada9aa6918ef6cab0807495923b60e23b5d"),
            ("ksud", "kernelsu/ksud-a17x-A176U1UES5AZD2-ksu331", 5133632,
             "cf0d0ae003640b509f605b8e290bd02902ac1dfdb5053dc58fb74b7a7c9d56a5"),
            ("ksu_ko", "kernelsu/android13-5.15_kernelsu-a17x-A176U1UES5AZD2-ksu331.ko", 390712,
             "97cda22acd04989ab677031f562e3bb80be0732191e6b944942728022bcef7c1"),
        ):
            self.assertIn(key, out)
            self.assertIn(path, out)
            self.assertIn(f"{size} bytes", out)
            self.assertIn(sha, out)
        self.assertIn("SM-A176U has no published payload; only the verified SM-A176U1 firmware is profiled.", out)


class DoctorTests(TempbootCase):
    def test_doctor_match_default_device(self):
        r = self.cli("doctor")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertIn("device: model=SM-A176U1 device=a17x android=16 sdk=36", out)
        self.assertIn("firmware: PDA=A176U1UES5AZD2 bootloader=A176USQS5AZD2", out)
        self.assertIn(f"fingerprint: {TARGET_FINGERPRINT}", out)
        self.assertIn(f"kernel: {TARGET_KERNEL}", out)
        self.assertIn("boot: warranty_bit=0 flash.locked=1 verifiedbootstate=green", out)
        self.assertIn(f"profile {TARGET_PROFILE}: MATCH (SM-A176U1 / A176U1UES5AZD2)", out)
        self.assertIn(f"helper: {HELPER} present, not live", out)
        self.assertIn("selinux: getenforce=Permissive; kernelsu=not loaded", out)
        self.assertIn("kexec: /dev/kexec absent", out)
        self.assertIn(
            f"cache {self.fw_rel}/tempboot/{TARGET_PROFILE}: "
            "app=missing, root=missing, ksud=missing, ksu_ko=missing",
            out,
        )
        self.assertIn("next: scripts/tempboot fetch -> root [-> late-load] | kexec build -> kexec stage -> kexec run", out)

    def test_doctor_sees_live_helper_and_kernelsu(self):
        self.seed_state("live", "socket\n")
        self.seed_state("late_loaded", "1\n")
        r = self.cli("doctor")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(
            "helper: /data/local/tmp/cve-2026-43499-root present, live temp-root "
            "(uid=0(root), getenforce=Enforcing)",
            r.stdout,
        )
        self.assertIn("selinux: getenforce=Enforcing; kernelsu=loaded", r.stdout)
        self.assertIn("kexec: /dev/kexec absent", r.stdout)

    def test_doctor_helper_absent(self):
        r = self.cli("doctor", env={"MOCK_NO_HELPER": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"helper: {HELPER} absent", r.stdout)

    def test_doctor_sm_a176u_has_no_payload(self):
        r = self.cli("doctor", env={"MOCK_MODEL": "SM-A176U"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("profile a17x-A176U1UES5AZD2: mismatch (1 field(s))", r.stdout)
        self.assertIn("model (ro.product.model): device 'SM-A176U', profile needs 'SM-A176U1'", r.stdout)
        self.assertIn("SM-A176U has no published temp-root payload.", r.stdout)
        self.assertNotIn("MATCH", r.stdout)
        self.assertIn("no profile matches this device; nothing was pushed", r.stderr)

    def test_doctor_sm_a176b_not_wired(self):
        r = self.cli("doctor", env={"MOCK_MODEL": "SM-A176B"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SM-A176B (Root My Galaxy PR #188) is not hardware-verified", r.stdout)
        self.assertIn("profile a17x-A176U1UES5AZD2: mismatch (1 field(s))", r.stdout)
        self.assertNotIn("MATCH", r.stdout)

    def test_doctor_wrong_firmware_same_model(self):
        r = self.cli("doctor", env={"MOCK_FIRMWARE": "A176U1UES5AZD1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(
            "firmware (ro.build.PDA): device 'A176U1UES5AZD1', profile needs 'A176U1UES5AZD2'",
            r.stdout,
        )
        self.assertIn(
            "SM-A176U1 on A176U1UES5AZD1: no published payload for this firmware.", r.stdout
        )
        self.assertNotIn("MATCH", r.stdout)

    def test_doctor_unauthorized_offline_and_missing(self):
        r = self.cli("doctor", env={"MOCK_STATE": "unauthorized"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("device unauthorized", r.stderr)
        self.assertIn("Allow", r.stderr)

        r = self.cli("doctor", env={"MOCK_STATE": "offline"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("device offline", r.stderr)
        self.assertIn("reconnect the USB cable", r.stderr)

        r = self.cli("doctor", env={"MOCK_STATE": "emulator"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("adb cannot reach the device", r.stderr)
        self.assertIn("device emulator", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_doctor_cache_ok_with_patched_profiles(self):
        tb = self.load_tempboot()
        app = elf_aarch64(64, 0x11)
        root = elf_aarch64(48, 0x22)
        arts = {"app": self.make_spec("app.so", app), "root": self.make_spec("root", root)}
        tb.PROFILES = {"a17x-test": self.synthetic_profile(arts)}
        cache = self.cache / "a17x-test"
        self.place(cache, arts["app"], app)
        self.place(cache, arts["root"], root)
        rc, out, err = self.main(tb, ["doctor"])
        self.assertEqual(rc, 0, err)
        self.assertIn("profile a17x-test: MATCH (SM-A176U1 / A176U1UES5AZD2)", out)
        self.assertIn("cache build/test-tempboot/", out)
        self.assertRegex(out, r"cache \S+: app=ok, root=ok")

    def test_doctor_bad_profile_choice(self):
        r = self.cli("doctor", "--profile", "nope")
        self.assertEqual(r.returncode, 2)
        self.assertIn("invalid choice", r.stderr)


class FetchTests(TempbootCase):
    def setUp(self):
        super().setUp()
        self.app_data = elf_aarch64(64, 0x11)
        self.root_data = elf_aarch64(48, 0x22)
        self.arts = {
            "app": self.make_spec("app.so", self.app_data),
            "root": self.make_spec("root", self.root_data),
        }
        self.profile = self.synthetic_profile(self.arts)
        self.files = {"/artifacts/app.so": self.app_data, "/artifacts/root": self.root_data}

    def use_server(self, tb, srv, profile=None):
        tb.PROFILES = {"a17x-test": profile or self.profile}
        tb.BASE_URL = srv.base_url
        return self.cache / "a17x-test"

    def test_fetch_downloads_verifies_and_caches(self):
        tb = self.load_tempboot()
        with ArtifactServer(self.files) as srv:
            cache = self.use_server(tb, srv)
            rc, out, err = self.main(tb, ["fetch", "--profile", "a17x-test"])
            self.assertEqual(rc, 0, err)
            self.assertEqual((cache / "app.so").read_bytes(), self.app_data)
            self.assertEqual((cache / "root").read_bytes(), self.root_data)
            self.assertIn(f"ok app.so (64 bytes, sha256 {sha256(self.app_data)})", out)
            self.assertIn(f"ok root (48 bytes, sha256 {sha256(self.root_data)})", out)
            self.assertIn("gitignored; never commit", out)
            self.assertEqual(srv.requests, ["/artifacts/app.so", "/artifacts/root"])
            self.assertEqual(list(cache.glob("*.part")), [])

            rc, out, err = self.main(tb, ["fetch", "--profile", "a17x-test"])
            self.assertEqual(rc, 0, err)
            self.assertIn(f"cached app.so (64 bytes, sha256 {sha256(self.app_data)})", out)
            self.assertIn("cached root (48 bytes", out)
            self.assertEqual(len(srv.requests), 2, "cache hit must not hit the network")

    def test_fetch_replaces_corrupt_cache(self):
        tb = self.load_tempboot()
        with ArtifactServer(self.files) as srv:
            cache = self.use_server(tb, srv)
            rc, _, err = self.main(tb, ["fetch", "--profile", "a17x-test"])
            self.assertEqual(rc, 0, err)
            (cache / "app.so").write_bytes(b"\x00" * 64)
            srv.requests.clear()
            rc, out, err = self.main(tb, ["fetch", "--profile", "a17x-test"])
            self.assertEqual(rc, 0, err)
            self.assertIn("re-fetch app.so: sha256", out)
            self.assertEqual(srv.requests, ["/artifacts/app.so"])
            self.assertEqual((cache / "app.so").read_bytes(), self.app_data)
            self.assertIn("cached root (48 bytes", out)

    def test_fetch_404_leaves_no_partial(self):
        tb = self.load_tempboot()
        files = {"/artifacts/root": self.root_data}  # app.so is 404
        with ArtifactServer(files) as srv:
            cache = self.use_server(tb, srv)
            rc, out, err = self.main(tb, ["fetch", "--profile", "a17x-test"])
            self.assertEqual(rc, 1)
            self.assertIn("failed: HTTP Error 404", err)
            self.assertIn("/artifacts/app.so", err)
            self.assertEqual(list(cache.iterdir()), [], "404 must leave nothing behind")
            self.assertEqual(srv.requests, ["/artifacts/app.so"])

    def test_fetch_hash_mismatch_leaves_no_partial(self):
        tb = self.load_tempboot()
        bad = elf_aarch64(64, 0x99)
        with ArtifactServer({"/artifacts/app.so": bad, "/artifacts/root": self.root_data}) as srv:
            cache = self.use_server(tb, srv)
            rc, out, err = self.main(tb, ["fetch", "--profile", "a17x-test"])
            self.assertEqual(rc, 1)
            self.assertIn("failed verification: sha256", err)
            self.assertIn(f"want 64 bytes, sha256 {sha256(self.app_data)}", err)
            self.assertEqual(list(cache.iterdir()), [])
            self.assertEqual(srv.requests, ["/artifacts/app.so"])

    def test_fetch_size_mismatch_leaves_no_partial(self):
        tb = self.load_tempboot()
        cases = [
            (elf_aarch64(74, 0x11), "download larger than the expected 64 bytes"),
            (elf_aarch64(40, 0x11), "failed verification: size 40 != expected 64"),
        ]
        for body, needle in cases:
            with self.subTest(needle=needle):
                with ArtifactServer({"/artifacts/app.so": body, "/artifacts/root": self.root_data}) as srv:
                    cache = self.use_server(tb, srv)
                    if cache.exists():
                        shutil.rmtree(cache)
                    rc, out, err = self.main(tb, ["fetch", "--profile", "a17x-test"])
                    self.assertEqual(rc, 1)
                    self.assertIn(needle, err)
                    self.assertEqual(list(cache.glob("*.part")), [])
                    self.assertFalse((cache / "app.so").exists())
                    self.assertFalse((cache / "root").exists())

    def test_fetch_rejects_non_elf_even_with_matching_sha(self):
        tb = self.load_tempboot()
        bad = b"\x00" * 64
        spec = self.make_spec("app.so", bad)
        profile = self.synthetic_profile({"app": spec})
        with ArtifactServer({"/artifacts/app.so": bad}) as srv:
            cache = self.use_server(tb, srv, profile)
            rc, out, err = self.main(tb, ["fetch", "--profile", "a17x-test"])
            self.assertEqual(rc, 1)
            self.assertIn("failed verification: not a 64-bit little-endian aarch64 ELF", err)
            self.assertEqual(list(cache.iterdir()), [])

    def test_fetch_refuses_non_gitignored_cache(self):
        tb = self.load_tempboot()
        cfg = self.write_config(firmware_rel="docs/tempboot-not-ignored", name="config-bad.toml")
        with ArtifactServer(self.files) as srv:
            self.use_server(tb, srv)
            rc, out, err = self.main(
                tb, ["fetch", "--profile", "a17x-test"], env={"CONFIG": str(cfg)}
            )
            self.assertEqual(rc, 1)
            self.assertIn("not gitignored", err)
            self.assertIn("refusing to write payloads where git could commit them", err)
            self.assertEqual(srv.requests, [], "gitignore guard must run before the network")
        self.assertFalse((ROOT / "docs" / "tempboot-not-ignored").exists())

    def test_fetch_unknown_profile_cli(self):
        r = self.cli("fetch", "--profile", "nope")
        self.assertEqual(r.returncode, 2)
        self.assertIn("invalid choice", r.stderr)


class RootTests(TempbootCase):
    def prepare_root(self, place=True):
        tb = self.load_tempboot()
        app_data = elf_aarch64(64, 0x11)
        root_data = elf_aarch64(48, 0x22)
        arts = {
            "app": self.make_spec("app.so", app_data),
            "root": self.make_spec("cve-root", root_data),
        }
        tb.PROFILES = {"a17x-test": self.synthetic_profile(arts)}
        cache = self.cache / "a17x-test"
        if place:
            self.place(cache, arts["app"], app_data)
            self.place(cache, arts["root"], root_data)
        return tb, cache, app_data, root_data

    def test_root_success_and_boot_state(self):
        tb, cache, app_data, root_data = self.prepare_root()
        rc, out, err = self.main(tb, ["root", "--timeout", "20", "--interval", "0.05"])
        self.assertEqual(rc, 0, err)
        self.assertIn(
            f"a17x-test: exact target matched (SM-A176U1, A176U1UES5AZD2, {TARGET_KERNEL}); pushing payload",
            out,
        )
        self.assertIn("payload launched (tracefs slide, 1 attempt, P0 timeout 115s); polling up to 20s", out)
        self.assertIn("temp-root live (per boot; bootloader and partitions untouched):", out)
        self.assertIn("uid=0(root) gid=0(root) groups=0(root) context=u:r:kernel:s0", out)
        self.assertIn("Permissive", out)
        self.assertIn("boot: warranty_bit=0 flash.locked=1 verifiedbootstate=green", out)
        self.assertTrue((self.state / "live").exists())
        self.assertEqual(self.remote_path("/data/local/tmp/a17x.so").read_bytes(), app_data)
        self.assertEqual(self.remote_path(HELPER).read_bytes(), root_data)
        log = self.log_text()
        self.assertIn("shell chmod 644 /data/local/tmp/a17x.so", log)
        self.assertIn(f"shell chmod 755 {HELPER}", log)
        self.assertIn(
            "nohup env SLIDE_SOURCE=tracefs EXPLOIT_ATTEMPTS=1 P0_ATTEMPT_TIMEOUT_SEC=115 "
            f"EXPLOIT_ATTEMPT_TIMEOUT_SEC=5400 {HELPER} --run-payload /data/local/tmp/a17x.so "
            f"{HELPER} /data/local/tmp/a17x.log >/dev/null 2>&1 &",
            log,
        )

    def test_root_refuses_when_already_live(self):
        tb, _, _, _ = self.prepare_root()
        self.seed_state("live", "socket\n")
        rc, out, err = self.main(tb, ["root", "--timeout", "5", "--interval", "0.05"])
        self.assertEqual(rc, 1)
        self.assertIn("temp-root is already live on this boot", err)
        self.assertIn("do not rerun the exploit", err)
        self.assertIn("reboot to clear it", err)
        log = self.log_text()
        self.assertNotIn("push ", log)
        self.assertNotIn("nohup", log)
        self.assertTrue((self.state / "live").exists())

    def test_root_refuses_mismatched_device(self):
        tb, _, _, _ = self.prepare_root()
        cases = [
            ({"MOCK_FIRMWARE": "A176U1UES5AZD1"}, "firmware (ro.build.PDA): device 'A176U1UES5AZD1', profile needs 'A176U1UES5AZD2'"),
            ({"MOCK_KERNEL": TARGET_KERNEL + "-dirty"}, "kernel (uname -r): device '5.15.180-android13-3-32407857-dirty'"),
            ({"MOCK_DEVICE": "a17xue"}, "device (ro.product.device): device 'a17xue', profile needs 'a17x'"),
            ({"MOCK_MODEL": "SM-A176U"}, "model (ro.product.model): device 'SM-A176U', profile needs 'SM-A176U1'"),
        ]
        for env, needle in cases:
            with self.subTest(env=env):
                rc, out, err = self.main(tb, ["root", "--timeout", "5", "--interval", "0.05"], env=env)
                self.assertEqual(rc, 1)
                self.assertIn("device does not match the exact tested target for profile a17x-test", err)
                self.assertIn(needle, err)
                self.assertIn("Nothing was pushed; the payload is exact-firmware bound.", err)
        self.assertNotIn("push ", self.log_text())
        self.assertFalse((self.state / "live").exists())
        self.assertFalse(self.remote_path("/data/local/tmp/a17x.so").exists())

    def test_root_mismatch_notes_sm_a176u(self):
        tb, _, _, _ = self.prepare_root()
        rc, out, err = self.main(
            tb, ["root", "--timeout", "5", "--interval", "0.05"], env={"MOCK_MODEL": "SM-A176U"}
        )
        self.assertEqual(rc, 1)
        self.assertIn("SM-A176U has no published temp-root payload.", err)

    def test_root_requires_cached_artifacts(self):
        tb, _, _, _ = self.prepare_root(place=False)
        rc, out, err = self.main(tb, ["root", "--timeout", "5", "--interval", "0.05"])
        self.assertEqual(rc, 1)
        self.assertIn(
            "cached app artifact is missing: run scripts/tempboot fetch --profile a17x-test", err
        )
        self.assertNotIn("push ", self.log_text())
        self.assertFalse((self.state / "live").exists())

        # Only app present: the runner artifact must be reported by name.
        tb2, cache, app_data, _ = self.prepare_root()
        for p in cache.iterdir():
            if p.name == "cve-root":
                p.unlink()
        rc, out, err = self.main(tb2, ["root", "--timeout", "5", "--interval", "0.05"])
        self.assertEqual(rc, 1)
        self.assertIn(
            "cached root artifact is missing: run scripts/tempboot fetch --profile a17x-test", err
        )
        self.assertNotIn("push ", self.log_text())

    def test_root_detects_panic_reboot_and_shows_log(self):
        tb, _, _, _ = self.prepare_root()
        rc, out, err = self.main(
            tb, ["root", "--timeout", "20", "--interval", "0.05"],
            env={"MOCK_EXPLOIT": "panic"},
        )
        self.assertEqual(rc, 1)
        self.assertIn("device rebooted while waiting for root (boot_id changed)", err)
        self.assertIn("most likely panicked at PI/MCAST", err)
        self.assertIn("Nothing was written to any partition.", err)
        self.assertIn("/data/local/tmp/a17x.log tail:", err)
        self.assertIn("panic at PI/MCAST, rebooting", err)
        self.assertFalse((self.state / "live").exists())
        self.assertIn("22222222-3333-4444-5555-666666666666",
                      (self.state / "boot_id").read_text().strip())

    def test_root_timeout_shows_log(self):
        tb, _, _, _ = self.prepare_root()
        rc, out, err = self.main(
            tb, ["root", "--timeout", "0.25", "--interval", "0.02"],
            env={"MOCK_EXPLOIT": "hang"},
        )
        self.assertEqual(rc, 1)
        self.assertIn("timed out after 0.25s waiting for temp-root (no reboot detected)", err)
        self.assertIn("/data/local/tmp/a17x.log tail:", err)
        self.assertIn("still exploiting, no root yet", err)
        self.assertFalse((self.state / "live").exists())

    def test_root_rejects_bad_timing_args(self):
        tb, _, _, _ = self.prepare_root()
        rc, out, err = self.main(tb, ["root", "--timeout", "0"])
        self.assertEqual(rc, 2)
        self.assertIn("--timeout must be > 0", err)
        rc, out, err = self.main(tb, ["root", "--interval", "-1"])
        self.assertEqual(rc, 2)
        self.assertIn("--interval must be >= 0", err)
        self.assertEqual(self.log_text(), "", "argument errors must not touch adb")

    def test_root_push_failures_report_path(self):
        tb, _, _, _ = self.prepare_root()
        rc, out, err = self.main(
            tb, ["root", "--timeout", "5", "--interval", "0.05"],
            env={"MOCK_PUSH_FAIL": "a17x.so"},
        )
        self.assertEqual(rc, 1)
        self.assertIn("adb push", err)
        self.assertIn("-> /data/local/tmp/a17x.so failed", err)
        self.assertIn("failed to copy", err)
        self.assertFalse((self.state / "live").exists())

        self.log.write_text("", encoding="utf-8")
        rc, out, err = self.main(
            tb, ["root", "--timeout", "5", "--interval", "0.05"],
            env={"MOCK_PUSH_FAIL": "cve-2026-43499-root"},
        )
        self.assertEqual(rc, 1)
        self.assertIn(f"-> {HELPER} failed", err)
        self.assertIn("failed to copy", err)
        self.assertNotIn("nohup", self.log_text())


class LateLoadTests(TempbootCase):
    def prepare_late(self, place=True):
        tb = self.load_tempboot()
        ksud_data = elf_aarch64(96, 0x33)
        arts = {"ksud": self.make_spec("ksud-a17x-test", ksud_data)}
        tb.PROFILES = {"a17x-test": self.synthetic_profile(arts)}
        cache = self.cache / "a17x-test"
        if place:
            self.place(cache, arts["ksud"], ksud_data)
        return tb, cache, ksud_data

    def test_late_load_requires_live_helper(self):
        tb, _, _ = self.prepare_late()
        rc, out, err = self.main(tb, ["late-load"])
        self.assertEqual(rc, 1)
        self.assertIn("no live helper root", err)
        self.assertIn("run scripts/tempboot root first", err)
        self.assertNotIn("push ", self.log_text())

    def test_late_load_requires_cached_ksud(self):
        tb, _, _ = self.prepare_late(place=False)
        self.seed_state("live", "socket\n")
        rc, out, err = self.main(tb, ["late-load"])
        self.assertEqual(rc, 1)
        self.assertIn(
            "cached ksud artifact is missing: run scripts/tempboot fetch --profile a17x-test", err
        )
        self.assertNotIn("push ", self.log_text())

    def test_late_load_success_then_helper_closed(self):
        tb, cache, ksud_data = self.prepare_late()
        self.seed_state("live", "socket\n")
        rc, out, err = self.main(tb, ["late-load"])
        self.assertEqual(rc, 0, err)
        self.assertIn("KernelSU late-load verified: kernelsu in /proc/modules, SELinux Enforcing", out)
        self.assertIn("per boot only; the payload helper socket is closed now", out)
        self.assertIn("matching KernelSU Manager v3.3.1 (32680, UAPI 5)", out)
        self.assertTrue((self.state / "late_loaded").exists())
        self.assertFalse((self.state / "live").exists())
        self.assertEqual(self.remote_path("/data/local/tmp/ksud-s25u-kdp").read_bytes(), ksud_data)
        log = self.log_text()
        self.assertIn("push ", log)
        self.assertIn("/data/local/tmp/ksud-s25u-kdp", log)
        self.assertIn("shell chmod 755 /data/local/tmp/ksud-s25u-kdp", log)
        self.assertIn(f"shell {HELPER} --late-load", log)

        # The helper socket is gone after late-load: a second root-helper step must refuse.
        rc, out, err = self.main(tb, ["kexec", "run", "--modules-only"])
        self.assertEqual(rc, 1)
        self.assertIn("no live helper root", err)
        self.assertNotIn("modload", self.log_text())

    def test_late_load_failure_killed(self):
        tb, cache, _ = self.prepare_late()
        self.seed_state("live", "socket\n")
        rc, out, err = self.main(tb, ["late-load"], env={"MOCK_LATE_LOAD_BAD": "1"})
        self.assertEqual(rc, 1)
        self.assertIn("late-load failed (helper rc=1): Killed", err)
        self.assertTrue((self.state / "live").exists())
        self.assertFalse((self.state / "late_loaded").exists())
        self.assertTrue(self.remote_path("/data/local/tmp/ksud-s25u-kdp").exists())

    def test_late_load_verification_failed(self):
        tb, cache, _ = self.prepare_late()
        self.seed_state("live", "socket\n")
        rc, out, err = self.main(tb, ["late-load"], env={"MOCK_LATE_LOAD_VERIFY_BAD": "1"})
        self.assertEqual(rc, 1)
        self.assertIn("late-load verification failed: kernelsu is not in /proc/modules", err)
        self.assertIn("helper returned 0", err)
        self.assertFalse((self.state / "late_loaded").exists())
        self.assertFalse((self.state / "live").exists(), "mock closes the socket when --late-load exits 0")

    def test_late_load_refuses_already_loaded(self):
        tb, _, _ = self.prepare_late()
        self.seed_state("live", "socket\n")
        self.seed_state("late_loaded", "1\n")
        rc, out, err = self.main(tb, ["late-load"])
        self.assertEqual(rc, 1)
        self.assertIn("kernelsu is already loaded on this boot", err)
        self.assertNotIn("push ", self.log_text())
        self.assertTrue((self.state / "live").exists())


class KexecStageTests(TempbootCase):
    def assert_no_push(self, r):
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("push", self.log_text() if self.log.exists() else "")
        self.assertNotIn("staged", r.stdout)

    def test_stage_pushes_all_six(self):
        files = self.stage_files()
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"staged 6 files to {REMOTE_STAGE}/:", r.stdout)
        for name in ("Image", "dtb", "initramfs", "kexec_mod_arm64.ko", "kexec_mod.ko", "kexecctl"):
            self.assertIn(name, r.stdout)
        remote = self.remote_path(REMOTE_STAGE)
        self.assertEqual(
            sorted(p.name for p in remote.iterdir()),
            sorted(["Image", "dtb", "initramfs", "kexec_mod_arm64.ko", "kexec_mod.ko", "kexecctl"]),
        )
        self.assertEqual((remote / "Image").read_bytes(), files["image"].read_bytes())
        self.assertEqual((remote / "dtb").read_bytes(), files["dtb"].read_bytes())
        self.assertEqual((remote / "initramfs").read_bytes(), files["initramfs"].read_bytes())
        self.assertEqual((remote / "kexecctl").read_bytes(), (files["tools"] / "kexecctl").read_bytes())
        self.assertIn(f"shell chmod 755 {REMOTE_STAGE}/kexecctl", self.log_text())
        self.assertIn("physical addresses are never guessed", r.stdout)

    def test_stage_custom_remote_dir(self):
        files = self.stage_files()
        r = self.cli(*self.stage_args(files, remote="/data/local/tmp/stage2/"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("staged 6 files to /data/local/tmp/stage2/:", r.stdout)
        self.assertTrue((self.remote_path("/data/local/tmp/stage2") / "kexecctl").is_file())
        self.assertFalse(self.remote_path(REMOTE_STAGE).exists())

    def test_stage_rejects_bad_kernel(self):
        files = self.stage_files()
        files["image"].write_bytes(b"\x00" * 32)
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("too small for an arm64 Linux Image", r.stderr)
        self.assert_no_push(r)

        files["image"].write_bytes(b"\x00" * 0x40)
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn(
            "not an arm64 Linux Image (magic at 0x38 is 0x00000000, want 0x644d5241)", r.stderr
        )
        self.assert_no_push(r)

        files["image"].unlink()
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("kernel Image missing", r.stderr)
        self.assert_no_push(r)

    def test_stage_rejects_bad_dtb(self):
        files = self.stage_files()
        files["dtb"].write_bytes(b"\x00" * 64)
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a flattened device tree", r.stderr)
        self.assert_no_push(r)

        files["dtb"].write_bytes(b"\xd0\x0d\xfe\xed")
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("too small for a flattened device tree", r.stderr)
        self.assert_no_push(r)

        files["dtb"].write_bytes(b"\xd0\x0d\xfe\xed" + (200).to_bytes(4, "big") + b"\x00" * 56)
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("DTB totalsize 200 is invalid for a 64-byte file", r.stderr)
        self.assert_no_push(r)

        files["dtb"].unlink()
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("DTB missing", r.stderr)

    def test_stage_rejects_bad_initramfs(self):
        files = self.stage_files()
        files["initramfs"].write_bytes(b"")
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("initramfs is empty", r.stderr)
        self.assert_no_push(r)

        files["initramfs"].write_bytes(b"hello, not an archive")
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a recognizable initramfs archive", r.stderr)
        self.assert_no_push(r)

        files["initramfs"].unlink()
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("initramfs missing", r.stderr)

    def test_stage_accepts_supported_initramfs_magics(self):
        files = self.stage_files()
        for magic in (b"\x1f\x8b\x08\x00", b"\xfd7zXZ\x00", b"\x28\xb5\x2f\xfd",
                      b"\x04\x22\x4d\x18", b"070701", b"070702"):
            with self.subTest(magic=magic):
                files["initramfs"].write_bytes(magic + b"payload")
                r = self.cli(*self.stage_args(files, remote="/data/local/tmp/magic-test"))
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_stage_rejects_bad_tools(self):
        files = self.stage_files()
        (files["tools"] / "kexecctl").unlink()
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing tool", r.stderr)
        self.assertIn("kexecctl", r.stderr)
        self.assertIn("build it with scripts/tempboot kexec build", r.stderr)
        self.assert_no_push(r)

        (files["tools"] / "kexecctl").write_bytes(b"#!/bin/sh\necho nope\n")
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a 64-bit little-endian aarch64 ELF", r.stderr)
        self.assert_no_push(r)

        x86 = bytearray(elf_aarch64(80, 0x43))
        x86[18:20] = (62).to_bytes(2, "little")  # EM_X86_64
        (files["tools"] / "kexecctl").write_bytes(bytes(x86))
        r = self.cli(*self.stage_args(files))
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a 64-bit little-endian aarch64 ELF", r.stderr)
        self.assert_no_push(r)

    def test_stage_rejects_bad_remote_dir(self):
        files = self.stage_files()
        for remote in ("data/local/tmp/x", "/data/../tmp/x", "/data/local/tmp/$(id)", "/"):
            with self.subTest(remote=remote):
                r = self.cli(*self.stage_args(files, remote=remote))
                self.assertEqual(r.returncode, 2)
                self.assertIn("bad --remote-dir", r.stderr)
                self.assert_no_push(r)


class KexecRunTests(TempbootCase):
    def load_args(self, entry="0x8008A000"):
        return [
            "kexec", "run", "--entry", entry,
            "--segment", "Image=0x80080000",
            "--segment", f"{REMOTE_STAGE}/dtb=0x81f00000",
            "--segment", "initramfs=0x82000000",
        ]

    def test_run_requires_live_helper(self):
        self.stage_now()
        for args in (["--modules-only"], ["--unload"]):
            with self.subTest(args=args):
                r = self.cli("kexec", "run", *args)
                self.assertEqual(r.returncode, 1)
                self.assertIn("no live helper root", r.stderr)
                self.assertNotIn("modload", self.log_text())
                self.assertNotIn("unload: ok", r.stdout)

    def test_run_missing_staged_files_hints_stage(self):
        self.seed_state("live", "socket\n")
        r = self.cli("kexec", "run", "--modules-only", "--remote-dir", "/data/local/tmp/nothing-here")
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing staged files under /data/local/tmp/nothing-here", r.stderr)
        self.assertIn("run scripts/tempboot kexec stage", r.stderr)
        self.assertNotIn("modload", self.log_text())

    def test_run_modules_only_loads_in_order(self):
        self.stage_now()
        self.seed_state("live", "socket\n")
        r = self.cli("kexec", "run", "--modules-only")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(
            "modules: kexec_mod_arm64 + kexec_mod loaded, /dev/kexec present, kexec_loaded=0", r.stdout
        )
        self.assertEqual(
            (self.state / "modules").read_text().split(), ["kexec_mod_arm64", "kexec_mod"]
        )
        log = self.log_text()
        self.assertIn(f"modload {REMOTE_STAGE}/kexec_mod_arm64.ko detect_el2=1", log)
        self.assertIn(f"modload {REMOTE_STAGE}/kexec_mod.ko", log)
        self.assertLess(log.index("kexec_mod_arm64.ko"), log.index("kexec_mod.ko"))
        self.assertNotIn("kexecctl load --entry", log)
        self.assertFalse((self.state / "loaded").exists(), "modules-only must not touch the image slots")

    def test_run_modules_only_is_idempotent(self):
        self.stage_now()
        self.seed_state("live", "socket\n")
        r = self.cli("kexec", "run", "--modules-only")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.log.write_text("", encoding="utf-8")
        r = self.cli("kexec", "run", "--modules-only")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("module kexec_mod_arm64: already loaded", r.stdout)
        self.assertIn("module kexec_mod: already loaded", r.stdout)
        self.assertNotIn("modload", self.log_text())
        self.assertEqual(
            (self.state / "modules").read_text().split(), ["kexec_mod_arm64", "kexec_mod"]
        )

    def test_run_rejects_argument_conflicts_and_bad_addresses(self):
        self.stage_now()
        self.seed_state("live", "socket\n")
        cases = [
            (["--unload", "--modules-only"], "--unload cannot be combined"),
            (["--unload", "--exec"], "--unload cannot be combined"),
            (["--unload", "--entry", "0x1000"], "--unload cannot be combined"),
            (["--modules-only", "--entry", "0x1000"], "--modules-only cannot be combined"),
            (["--modules-only", "--segment", "Image=0x1000"], "--modules-only cannot be combined"),
            (["--modules-only", "--exec"], "--modules-only cannot be combined"),
            (["--entry", "0x80080000"], "at least one explicit --segment"),
            ([], "needs an explicit --entry HEX"),
            (["--entry", "0x80080000", "--segment", "Image"], "--segment must be FILE=PHYS"),
            (["--entry", "0x80080000", "--segment", "=0x1000"], "--segment must be FILE=PHYS"),
            (["--entry", "0x80080000", "--segment", "Image=0x0"], "is out of range"),
            (["--entry", "0x80080000", "--segment", "Image=zz"], "must be a hex address"),
            (["--entry", "nothex", "--segment", "Image=0x1000"], "--entry must be a hex address"),
            (["--entry", "0x80080000", "--segment", "/data/../tmp/Image=0x1000"], "bad --segment path"),
            (["--remote-dir", "relative/dir", "--modules-only"], "bad --remote-dir"),
            (["--remote-dir", "/data/../tmp/x", "--modules-only"], "bad --remote-dir"),
        ]
        for args, needle in cases:
            with self.subTest(args=args):
                self.log.write_text("", encoding="utf-8")
                r = self.cli("kexec", "run", *args)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(needle, r.stderr)
                self.assertEqual(self.log_text(), "", "argument errors must not touch adb")

    def test_run_load_explicit_segments_and_exec(self):
        self.stage_now()
        self.seed_state("live", "socket\n")
        r = self.cli(*self.load_args(), "--exec")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("load: entry 0x8008a000, 3 segment(s) ok", r.stdout)
        self.assertIn("image staged in kernel memory; nothing jumps until kexecctl exec", r.stdout)
        self.assertIn("exec: jumping to the loaded image now (the device should leave Android)...", r.stdout)
        self.assertIn("exec: kernel_kexec returned (the kernel did not jump)", r.stdout)
        self.assertEqual((self.state / "loaded").read_text().strip(), "1")
        log = self.log_text()
        self.assertLess(log.index("kexec_mod.ko"), log.index("kexecctl load"))
        self.assertLess(log.index("kexecctl load"), log.index("kexecctl exec"))
        self.assertIn(
            f"kexecctl load --entry 0x8008a000 {REMOTE_STAGE}/Image=0x80080000 "
            f"{REMOTE_STAGE}/dtb=0x81f00000 {REMOTE_STAGE}/initramfs=0x82000000",
            log,
        )

    def test_run_load_without_exec_does_not_jump(self):
        self.stage_now()
        self.seed_state("live", "socket\n")
        r = self.cli(*self.load_args("0x80080000"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("load: entry 0x80080000, 3 segment(s) ok", r.stdout)
        self.assertNotIn("exec:", r.stdout)
        self.assertNotIn("kexecctl exec", self.log_text())
        self.assertEqual((self.state / "loaded").read_text().strip(), "1")

    def test_run_unload(self):
        self.stage_now()
        self.seed_state("live", "socket\n")
        (self.state / "modules").write_text("kexec_mod_arm64\nkexec_mod\n", encoding="utf-8")
        (self.state / "loaded").write_text("1\n", encoding="utf-8")
        r = self.cli("kexec", "run", "--unload")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("unload: ok", r.stdout)
        self.assertEqual((self.state / "loaded").read_text().strip(), "0")
        log = self.log_text()
        self.assertIn(f"kexecctl unload", log)
        self.assertNotIn("modload", log)

    def test_run_custom_remote_dir(self):
        self.stage_now(remote="/data/local/tmp/stage2")
        self.seed_state("live", "socket\n")
        r = self.cli(
            "kexec", "run", "--remote-dir", "/data/local/tmp/stage2",
            "--entry", "0x40080000", "--segment", "Image=0x40080000",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("load: entry 0x40080000, 1 segment(s) ok", r.stdout)
        self.assertEqual((self.state / "loaded").read_text().strip(), "1")
        log = self.log_text()
        self.assertIn("kexecctl modload /data/local/tmp/stage2/kexec_mod_arm64.ko detect_el2=1", log)
        self.assertIn("/data/local/tmp/stage2/Image=0x40080000", log)

    def test_run_verification_failures(self):
        self.stage_now()
        self.seed_state("live", "socket\n")
        r = self.cli("kexec", "run", "--modules-only", env={"MOCK_NO_DEV_KEXEC": "1"})
        self.assertEqual(r.returncode, 1)
        self.assertIn(
            "module verification failed: /dev/kexec is absent after loading kexec_mod_arm64 and kexec_mod",
            r.stderr,
        )

        r = self.cli("kexec", "run", "--modules-only", env={"MOCK_LOADED_BAD": "1"})
        self.assertEqual(r.returncode, 1)
        self.assertIn(
            "module verification failed: kexecctl loaded returned rc=0, output '2' (want 0 or 1)",
            r.stderr,
        )


class KexecBuildTests(TempbootCase):
    def fake_sources(self):
        base = self.tmp / "kbuild"
        kernel = base / "kernel"
        (kernel / "arch" / "arm64" / "configs").mkdir(parents=True)
        (kernel / "arch" / "arm64" / "configs" / "s5e8535-a17xxx_defconfig").write_text(
            "CONFIG_ARM64=y\n", encoding="utf-8"
        )
        kexec_src = base / "kexec"
        (kexec_src / "kernel").mkdir(parents=True)
        build = base / "build"
        build.mkdir()
        out = base / "out"
        return base, kernel, kexec_src, build, out

    def rel(self, p):
        return Path(p).resolve().relative_to(ROOT).as_posix()

    def build_args(self, kernel, kexec_src, build, out, *extra):
        # Relative POSIX paths: bash may be Git Bash or WSL bash on Windows.
        return [
            "kexec", "build",
            "--kernel-src", self.rel(kernel),
            "--kexec-src", self.rel(kexec_src),
            "--build-dir", self.rel(build),
            "--out", self.rel(out) if isinstance(out, Path) else out,
            *extra,
        ]

    def test_build_help_forwarded(self):
        r = self.cli("kexec", "build", "--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertIn("scripts/tempboot-kexec", out)
        for needle in (
            "--kernel-src", "--build-dir", "--kexec-src", "--out", "--build-kernel", "--jobs",
            "physwizz/A176B", "fa45e27b5c6a40391ff213ef7086495cdbcae732",
            "crosbreaker/kexec", "d7dfa9c164dae13c48a7416cde38c2bf6dd3a553",
            TARGET_KERNEL, "arm64 blockers", "machine_kexec_post_load",
            "ANDROID_NDK_HOME", "aarch64-linux-gnu-gcc",
        ):
            self.assertIn(needle, out)

    def test_build_missing_prepared_kernel(self):
        base, kernel, kexec_src, build, out = self.fake_sources()
        r = self.cli(*self.build_args(kernel, kexec_src, build, out))
        self.assertEqual(r.returncode, 1)
        self.assertIn("prepared kernel build missing", r.stderr)
        self.assertIn("Module.symvers", r.stderr)
        self.assertIn("--build-kernel", r.stderr)
        self.assertIn("pinned fa45e27b5c6a40391ff213ef7086495cdbcae732: continuing with the existing tree", r.stderr)
        self.assertIn("pinned d7dfa9c164dae13c48a7416cde38c2bf6dd3a553: continuing with the existing tree", r.stderr)
        self.assertFalse((out / "kexecctl").exists())

        (build / "Module.symvers").write_text(
            "0x00000000\tfoo\tbar\tvmlinux\tEXPORT_SYMBOL\t\n", encoding="utf-8"
        )
        r = self.cli(*self.build_args(kernel, kexec_src, build, out))
        self.assertEqual(r.returncode, 1)
        self.assertIn("prepared kernel build missing", r.stderr)
        self.assertIn("autoconf.h", r.stderr)

    def test_build_rejects_bad_options(self):
        r = self.cli("kexec", "build", "--jobs", "0")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--jobs must be a positive integer: 0", r.stderr)

        r = self.cli("kexec", "build", "--bogus")
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown option --bogus (try --help)", r.stderr)

    def test_build_refuses_non_gitignored_out(self):
        base, kernel, kexec_src, build, _ = self.fake_sources()
        before = sorted(p.name for p in (ROOT / "scripts").iterdir())
        r = self.cli(*self.build_args(kernel, kexec_src, build, "scripts"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("is not gitignored", r.stderr)
        self.assertIn("scripts is not gitignored", r.stderr)
        self.assertEqual(before, sorted(p.name for p in (ROOT / "scripts").iterdir()))


class HelperCompileTests(TempbootCase):
    def test_kexecctl_compiles_clean_and_validates(self):
        cc = shutil.which("gcc") or shutil.which("cc")
        if not cc:
            self.skipTest("no host C compiler (gcc/cc); kexecctl compile not checked")
        out = self.tmp / "kexecctl"
        r = subprocess.run(
            [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-o", str(out),
             str(ROOT / "scripts" / "tempboot-kexecctl.c")],
            cwd=str(self.tmp), capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, f"compile failed:\n{r.stderr}")
        self.assertEqual(r.stderr, "", "kexecctl must compile warning-free")

        def run(*args):
            return subprocess.run([str(out), *args], cwd=str(self.tmp),
                                  capture_output=True, text=True)

        r = run("--help")
        self.assertEqual(r.returncode, 0)
        for needle in ("modload", "load --entry HEX", "unload", "loaded", "exec", "max 16 segments"):
            self.assertIn(needle, r.stdout)

        r = run()
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage:", r.stderr)

        r = run("bogus")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown command bogus", r.stderr)

        r = run("modload")
        self.assertEqual(r.returncode, 2)
        self.assertIn("modload needs a module path", r.stderr)

        r = run("load", "--entry", "0x80080000")
        self.assertEqual(r.returncode, 2)
        self.assertIn("load needs at least one <file>=<phys> segment", r.stderr)

        r = run("load", "--entry", "0", "f=0x1000")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--entry needs a non-zero hex address", r.stderr)

        r = run("load", "f=0x1000", "--entry", "0x80080000")
        self.assertEqual(r.returncode, 1)
        self.assertIn("open f: No such file or directory", r.stderr)

        r = run("load", "--entry", "0x80080000", "f=0x1000")
        self.assertEqual(r.returncode, 1)
        self.assertIn("open f: No such file or directory", r.stderr)

        for cmd, msg in (("unload", "unload takes no arguments"),
                         ("loaded", "loaded takes no arguments"),
                         ("exec", "exec takes no arguments")):
            r = run(cmd, "extra")
            self.assertEqual(r.returncode, 2)
            self.assertIn(msg, r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
