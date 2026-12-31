from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_portal  # noqa: E402


SAMPLE_FP = "b994e142026d0d76db431ecb1b922f2d6bac3d17e2bf551b8578ec2784d5d345"


def test_format_fingerprint():
    assert build_portal.format_fingerprint_compact(SAMPLE_FP) == SAMPLE_FP.upper()
    assert build_portal.format_fingerprint_colons(SAMPLE_FP).startswith("B9:94:E1:42:")
    assert len(build_portal.format_fingerprint_colons(SAMPLE_FP).split(":")) == 32


def test_human_size():
    assert build_portal.human_size(None) == "—"
    assert build_portal.human_size(512) == "512 B"
    assert build_portal.human_size(2048) == "2 KB"
    assert build_portal.human_size(63764114) == "60.8 MB"


def test_parse_sha256sums():
    sample_hash = "a" * 64
    text = f"# comment\n{sample_hash}  YtDown-v2.0.0-android-arm64-v8a.apk\n"
    parsed = build_portal.parse_sha256sums(text)
    assert parsed["YtDown-v2.0.0-android-arm64-v8a.apk"] == sample_hash


def test_build_portal_end_to_end(tmp_path: Path):
    import yaml

    catalog = yaml.safe_load((ROOT / "catalog.yml").read_text(encoding="utf-8"))
    releases: dict[str, dict] = {}
    for app in catalog["apps"]:
        android = app.get("android")
        if android:
            tag = android["release_tag"]
            rel = releases.setdefault(
                tag,
                {
                    "html_url": f"https://github.com/kpitan022/apps/releases/tag/{tag}",
                    "assets": {},
                    "checksums": {},
                },
            )
            asset_name = android["asset"]
            rel["assets"][asset_name] = {
                "size": 87980641,
                "download_url": f"https://github.com/kpitan022/apps/releases/download/{tag}/{asset_name}",
            }
            if app["id"] == "yt-down":
                rel["checksums"][asset_name] = "b" * 64
        desktop = app.get("desktop")
        if desktop:
            for plat in desktop.get("platforms", []):
                tag = plat.get("release_tag") or desktop["release_tag"]
                rel = releases.setdefault(
                    tag,
                    {
                        "html_url": f"https://github.com/kpitan022/apps/releases/tag/{tag}",
                        "assets": {},
                        "checksums": {},
                    },
                )
                asset_name = plat["asset"]
                rel["assets"][asset_name] = {
                    "size": 70000000,
                    "download_url": f"https://github.com/kpitan022/apps/releases/download/{tag}/{asset_name}",
                }

    yt_dmg_asset = next(
        p["asset"]
        for p in catalog["apps"][0]["desktop"]["platforms"]
        if p["os"] == "macos" and p["asset"].endswith(".dmg")
    )

    rel_file = tmp_path / "releases.json"
    rel_file.write_text(json.dumps(releases), encoding="utf-8")
    site_dir = tmp_path / "site"

    rc = build_portal.main(
        [
            "--catalog",
            str(ROOT / "catalog.yml"),
            "--site-dir",
            str(site_dir),
            "--fingerprint",
            SAMPLE_FP,
            "--releases-json",
            str(rel_file),
        ]
    )
    assert rc == 0
    assert (site_dir / ".nojekyll").is_file()
    assert (site_dir / "install" / "ytdown.sh").is_file()
    assert (site_dir / "install" / "ytdown.ps1").is_file()
    assert (site_dir / "assets" / "icons" / "yt-down.png").is_file()
    assert (site_dir / "assets" / "icons" / "geoquiz-world.png").is_file()
    assert (site_dir / "assets" / "icons" / "kpitan-apps-icon.png").is_file()

    apps_data = json.loads((site_dir / "apps.json").read_text(encoding="utf-8"))
    assert apps_data["fdroid"]["deep_link"].startswith("fdroidrepos://kpitan022.github.io/apps/repo?fingerprint=")
    assert len(apps_data["apps"]) == 2
    assert apps_data["apps"][0]["android"]["sha256"] == "b" * 64
    platforms = apps_data["apps"][0]["desktop"]["platforms"]
    assert len(platforms) == 6
    win_zip_expected = next(
        p
        for p in catalog["apps"][0]["desktop"]["platforms"]
        if p["os"] == "windows" and p["asset"].endswith(".zip")
    )
    win_zip = next(p for p in platforms if p["os"] == "windows" and p["asset"].endswith(".zip"))
    assert win_zip["release_tag"] == win_zip_expected["release_tag"]
    assert f"/download/{win_zip_expected['release_tag']}/" in win_zip["url"]
    assert (
        apps_data["apps"][0]["desktop"]["linux_installer"]["command"]
        == "curl -fsSL https://kpitan022.github.io/apps/install/ytdown.sh | bash"
    )
    assert (
        apps_data["apps"][0]["desktop"]["windows_installer"]["command"]
        == "irm https://kpitan022.github.io/apps/install/ytdown.ps1 | iex"
    )

    html_text = (site_dir / "index.html").read_text(encoding="utf-8")
    assert "https://kpitan022.github.io/apps/install/ytdown.sh" in html_text
    assert "https://kpitan022.github.io/apps/install/ytdown.ps1" in html_text
    assert "irm https://kpitan022.github.io/apps/install/ytdown.ps1 | iex" in html_text
    assert "YtDown-v2.0.0-windows-x64-setup.exe" in html_text
    assert "YtDown" in html_text
    assert "GeoQuiz World" in html_text
    assert "fdroidrepos://kpitan022.github.io/apps/repo?fingerprint=" in html_text
    assert yt_dmg_asset in html_text
    assert "B9:94:E1:42:" in html_text
    assert len(apps_data["fdroid"]["clients"]) == 3
    assert apps_data["fdroid"]["clients"][0]["name"] == "Neo Store (APK)"
    assert apps_data["fdroid"]["clients"][0]["recommended"] is True
    assert all(c["url"].endswith(".apk") for c in apps_data["fdroid"]["clients"])
    assert "https://f-droid.org/F-Droid.apk" in html_text
    assert "app-release.apk" in html_text
    assert "Neo_Store_1.3.3_release.apk" in html_text
    assert "¿Primera vez? Instalá en 3 pasos" in html_text
    assert "Recomendada" in html_text
    assert "#4F46E5" in html_text
    assert "tabular-nums" in html_text
    assert "prefers-reduced-motion" in html_text


def test_qr_svg_is_responsive_with_viewbox():
    svg = build_portal.make_qr_svg(
        f"https://kpitan022.github.io/apps/repo?fingerprint={SAMPLE_FP.upper()}"
    )
    if not svg:
        return  # segno not installed in bare test env
    open_tag = svg.split(">", 1)[0]
    assert "viewBox=" in open_tag
    assert 'width="' not in open_tag
    assert 'height="' not in open_tag


def test_ytdown_linux_installer_script(tmp_path: Path):
    import io
    import os
    import subprocess
    import tarfile

    script = ROOT / "install" / "ytdown.sh"
    assert script.is_file()
    assert os.access(script, os.X_OK)

    subprocess.run(["bash", "-n", str(script)], check=True)
    help_res = subprocess.run(
        ["bash", "-s", "--", "--help"],
        input=script.read_text(encoding="utf-8"),
        check=True,
        capture_output=True,
        text=True,
    )
    assert "https://kpitan022.github.io/apps/install/ytdown.sh" in help_res.stdout

    tarball = tmp_path / "YtDown-v2.0.0-test-linux-x86_64.tar.gz"
    with tarfile.open(tarball, "w:gz") as tf:
        bin_bytes = b"#!/usr/bin/env bash\necho \"ytdown-ok:$*\"\n"
        bin_info = tarfile.TarInfo(name="ytdown_bin")
        bin_info.size = len(bin_bytes)
        bin_info.mode = 0o755
        tf.addfile(bin_info, io.BytesIO(bin_bytes))

        png_bytes = b"\x89PNG\r\n\x1a\n"
        png_info = tarfile.TarInfo(name="ytdown.png")
        png_info.size = len(png_bytes)
        png_info.mode = 0o644
        tf.addfile(png_info, io.BytesIO(png_bytes))

    home_dir = tmp_path / "home"
    data_home = home_dir / ".local" / "share"
    install_dir = tmp_path / "opt" / "ytdown"
    bin_dir = tmp_path / "bin"
    env = {
        **os.environ,
        "HOME": str(home_dir),
        "XDG_DATA_HOME": str(data_home),
        "YTDOWN_INSTALL_DIR": str(install_dir),
        "YTDOWN_BIN_DIR": str(bin_dir),
    }

    subprocess.run(
        [str(script), "--file", str(tarball), "--version", "v2.0.0-test"],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )
    assert (install_dir / ".version").read_text(encoding="utf-8").strip() == "v2.0.0-test"
    launcher = bin_dir / "ytdown"
    desktop = data_home / "applications" / "com.kpitan.yt-down.desktop"
    icon = data_home / "icons" / "hicolor" / "512x512" / "apps" / "com.kpitan.yt-down.png"
    assert launcher.is_file() and os.access(launcher, os.X_OK)
    assert desktop.is_file()
    assert icon.is_file()
    desktop_text = desktop.read_text(encoding="utf-8")
    assert "StartupWMClass=com.kpitan.yt-down" in desktop_text
    assert "X-Flet-Generated" not in desktop_text
    assert (
        subprocess.run([str(launcher), "hi"], check=True, capture_output=True, text=True).stdout.strip()
        == "ytdown-ok:hi"
    )
    subprocess.run(
        [str(script), "--file", str(tarball), "--version", "v2.0.1-test"],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )
    assert (install_dir / ".version").read_text(encoding="utf-8").strip() == "v2.0.1-test"

    subprocess.run([str(script), "--uninstall"], check=True, env=env, capture_output=True, text=True)
    assert not install_dir.exists()
    assert not launcher.exists()
    assert not desktop.exists()
    assert not icon.exists()


def test_ytdown_windows_installer_script():
    import re

    script = ROOT / "install" / "ytdown.ps1"
    assert script.is_file()
    text = script.read_text(encoding="utf-8")
    for expected in (
        "https://kpitan022.github.io/apps",
        "kpitan022/apps",
        "apps.json",
        "-windows-x64.zip",
        "SHA256",
        "Tls12",
        "WScript.Shell",
        r"Uninstall\YtDownPS",
    ):
        assert expected in text, f"Missing in ytdown.ps1: {expected}"
    assert "??" not in text
    assert not re.search(r"\?\s+[^:\r\n]+\s*:\s*", text)
    assert text.count("{") == text.count("}")

