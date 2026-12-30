"""Offline unit tests for src/core/updater.py and update config persistence."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from src.core.config_store import load_user_config, save_config_section
from src.core.settings import PlotterSettings
from src.core.updater import (
    build_swap_script,
    can_git_fast_forward,
    download_asset,
    fetch_latest_release,
    is_newer_version,
    parse_version,
    safe_extract_archive,
    select_release_asset,
)


class _FakeResponse:
    """Minimal urllib response mock supporting context manager and read()."""

    def __init__(self, data: bytes, status: int = 200) -> None:
        self._buf = io.BytesIO(data)
        self.status = status
        self.headers = {"Content-Length": str(len(data))}

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class TestUpdater(unittest.TestCase):
    def test_version_parsing_and_comparison(self) -> None:
        self.assertEqual(parse_version("v1.2.0"), (1, 2, 0))
        self.assertEqual(parse_version("1.1.0"), (1, 1, 0))
        self.assertEqual(parse_version("v1.10.2-beta1"), (1, 10, 2))
        self.assertTrue(is_newer_version("v1.2.0", "1.1.0"))
        self.assertTrue(is_newer_version("1.10.0", "1.2.9"))
        self.assertFalse(is_newer_version("v1.1.0", "1.1.0"))
        self.assertFalse(is_newer_version("1.0.9", "1.1.0"))

    def test_select_release_asset_all_platforms(self) -> None:
        assets = [
            {"name": "PlotterSlicer-linux-x86_64.tar.gz", "browser_download_url": "https://github.com/a/l.tar.gz"},
            {"name": "PlotterSlicer-windows-amd64.zip", "browser_download_url": "https://github.com/a/w.zip"},
            {"name": "PlotterSlicer-macos-arm64.zip", "browser_download_url": "https://github.com/a/m_arm.zip"},
            {"name": "PlotterSlicer-macos-x86_64.zip", "browser_download_url": "https://github.com/a/m_x64.zip"},
        ]
        self.assertEqual(
            select_release_asset(assets, "Linux", "x86_64")["name"],
            "PlotterSlicer-linux-x86_64.tar.gz",
        )
        self.assertEqual(
            select_release_asset(assets, "Windows", "AMD64")["name"],
            "PlotterSlicer-windows-amd64.zip",
        )
        self.assertEqual(
            select_release_asset(assets, "Darwin", "arm64")["name"],
            "PlotterSlicer-macos-arm64.zip",
        )
        self.assertEqual(
            select_release_asset(assets, "Darwin", "x86_64")["name"],
            "PlotterSlicer-macos-x86_64.zip",
        )

    def test_fetch_latest_release_and_url_guards(self) -> None:
        payload = json.dumps({
            "tag_name": "v1.2.0",
            "html_url": "https://github.com/AlexeyIvanovAI/PlotterSlicer/releases/tag/v1.2.0",
            "body": "Bug fixes",
            "assets": [{"name": "PlotterSlicer-linux-x86_64.tar.gz"}],
        }).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=_FakeResponse(payload)):
            info = fetch_latest_release("AlexeyIvanovAI/PlotterSlicer")
        self.assertEqual(info.tag_name, "v1.2.0")
        self.assertEqual(info.version, "1.2.0")
        self.assertEqual(len(info.assets), 1)

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out.bin"
            with self.assertRaises(ValueError):
                download_asset("http://github.com/evil.zip", dest)
            with self.assertRaises(ValueError):
                download_asset("https://evil.example.com/evil.zip", dest)

    def test_download_asset_sha256_verification(self) -> None:
        data = b"plotter-slicer-release-payload"
        good_sha = hashlib.sha256(data).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "release.tar.gz"
            with patch("urllib.request.urlopen", return_value=_FakeResponse(data)):
                out = download_asset(
                    "https://github.com/AlexeyIvanovAI/PlotterSlicer/releases/download/v1.2.0/a.tar.gz",
                    dest,
                    expected_sha256=f"sha256:{good_sha}",
                )
            self.assertEqual(out.read_bytes(), data)

            bad_dest = Path(tmp) / "bad.tar.gz"
            with patch("urllib.request.urlopen", return_value=_FakeResponse(data)):
                with self.assertRaises(ValueError):
                    download_asset(
                        "https://objects.githubusercontent.com/a.tar.gz",
                        bad_dest,
                        expected_sha256="0" * 64,
                    )
            self.assertFalse(bad_dest.exists())
            self.assertFalse(bad_dest.with_suffix(".gz.part").exists())

    def test_safe_extract_archive_blocks_traversal_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_zip = root / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.txt", "oops")
            with self.assertRaises(ValueError):
                safe_extract_archive(bad_zip, root / "out_zip")

            bad_tar = root / "bad_trav.tar.gz"
            with tarfile.open(bad_tar, "w:gz") as tf:
                ti = tarfile.TarInfo("../escape.txt")
                ti.size = 4
                tf.addfile(ti, io.BytesIO(b"oops"))
            with self.assertRaises(ValueError):
                safe_extract_archive(bad_tar, root / "out_tar1")

            sym_tar = root / "bad_sym.tar.gz"
            with tarfile.open(sym_tar, "w:gz") as tf:
                ti = tarfile.TarInfo("link")
                ti.type = tarfile.SYMTYPE
                ti.linkname = "/etc/passwd"
                tf.addfile(ti)
            with self.assertRaises(ValueError):
                safe_extract_archive(sym_tar, root / "out_tar2")

            good_tar = root / "good.tar.gz"
            with tarfile.open(good_tar, "w:gz") as tf:
                ti = tarfile.TarInfo("PlotterSlicer/hello.txt")
                ti.size = 2
                tf.addfile(ti, io.BytesIO(b"ok"))
            extracted = safe_extract_archive(good_tar, root / "out_good")
            self.assertEqual(extracted.name, "PlotterSlicer")
            self.assertEqual((extracted / "hello.txt").read_text(), "ok")

    def test_build_swap_script_syntax(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sh_script, sh_argv = build_swap_script(
                extracted_root=root / "new_app",
                target_path=root / "PlotterSlicer",
                pid=999999,
                launch_exe=root / "PlotterSlicer" / "PlotterSlicer",
                work_dir=root / "work_posix",
                platform_name="linux",
            )
            self.assertTrue(sh_script.exists())
            self.assertEqual(sh_argv[0], "/bin/sh")
            if shutil.which("sh") and not sys.platform.startswith("win"):
                chk = subprocess.run(["sh", "-n", str(sh_script)], check=False)
                self.assertEqual(chk.returncode, 0)

            bat_script, bat_argv = build_swap_script(
                extracted_root=root / "new_app",
                target_path=root / "PlotterSlicer",
                pid=999999,
                launch_exe=root / "PlotterSlicer" / "PlotterSlicer.exe",
                work_dir=root / "work_win",
                platform_name="win32",
            )
            self.assertTrue(bat_script.exists())
            self.assertEqual(bat_argv[0], "cmd.exe")
            self.assertIn("tasklist", bat_script.read_text(encoding="utf-8"))

    def test_can_git_fast_forward_clean_vs_dirty(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git not available")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            (repo / "a.txt").write_text("hi\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

            ok_clean, _ = can_git_fast_forward(repo)
            self.assertTrue(ok_clean)

            (repo / "a.txt").write_text("dirty\n", encoding="utf-8")
            ok_dirty, reason = can_git_fast_forward(repo)
            self.assertFalse(ok_dirty)
            self.assertIn("uncommitted", reason.lower())

    def test_config_store_v1_0_0_backwards_compatibility(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "user_config.json"
            v1_payload = {
                "bed_scaling": {"bed_width_mm": 210.0},
                "pen_speeds": {"z_draw_mm": 2.16},
            }
            cfg.write_text(json.dumps(v1_payload), encoding="ascii")

            settings = PlotterSettings()
            self.assertTrue(load_user_config(settings, cfg))
            self.assertEqual(settings.z_draw_mm, 2.16)
            self.assertTrue(settings.update_check_on_startup)
            self.assertEqual(settings.update_skipped_version, "")

            settings.update_check_on_startup = False
            settings.update_skipped_version = "1.2.0"
            save_config_section(settings, "updates", cfg)

            raw = json.loads(cfg.read_text(encoding="ascii"))
            self.assertEqual(raw["pen_speeds"]["z_draw_mm"], 2.16)
            self.assertFalse(raw["updates"]["check_on_startup"])
            self.assertEqual(raw["updates"]["skipped_version"], "1.2.0")


if __name__ == "__main__":
    unittest.main()
