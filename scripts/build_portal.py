#!/usr/bin/env python3
"""Build the static Kpitan Apps portal (index.html + apps.json) from catalog.yml."""

from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

try:
    import segno
except ImportError:  # pragma: no cover - optional fallback for bare test envs
    segno = None


OS_META = {
    "linux": {"label": "Linux", "badge": "Linux"},
    "windows": {"label": "Windows", "badge": "Windows"},
    "macos": {"label": "macOS", "badge": "macOS"},
}

DEFAULT_FDROID_CLIENTS = [
    {
        "name": "Neo Store (APK)",
        "url": "https://github.com/NeoApplications/Neo-Store/releases/download/1.3.3/Neo_Store_1.3.3_release.apk",
        "repo": "NeoApplications/Neo-Store",
        "recommended": True,
    },
    {
        "name": "Droid-ify (APK)",
        "url": "https://github.com/Droid-ify/client/releases/latest/download/app-release.apk",
        "repo": "Droid-ify/client",
        "recommended": False,
    },
    {
        "name": "F-Droid (APK)",
        "url": "https://f-droid.org/F-Droid.apk",
        "repo": None,
        "recommended": False,
    },
]


def resolve_fdroid_clients(token: str | None = None, skip_fetch: bool = False) -> list[dict[str, Any]]:
    resolved: list[dict[str, Any]] = []
    for item in DEFAULT_FDROID_CLIENTS:
        url = item["url"]
        repo = item.get("repo")
        if repo and not skip_fetch:
            api_url = f"https://api.github.com/repos/{repo}/releases/latest"
            try:
                payload = json.loads(_github_get(api_url, token=token).decode("utf-8"))
                apk_assets = [
                    a for a in payload.get("assets", []) if str(a.get("name", "")).endswith(".apk")
                ]
                preferred = next(
                    (a for a in apk_assets if "release" in str(a.get("name", "")).lower()),
                    apk_assets[0] if apk_assets else None,
                )
                if preferred and preferred.get("browser_download_url"):
                    url = preferred["browser_download_url"]
            except urllib.error.URLError as exc:
                print(f"[warn] Could not resolve latest APK for {repo}: {exc}", file=sys.stderr)
        resolved.append(
            {
                "name": item["name"],
                "url": url,
                "recommended": bool(item.get("recommended", False)),
            }
        )
    return resolved


def format_fingerprint_colons(raw: str) -> str:
    clean = "".join(ch for ch in raw.upper() if ch in "0123456789ABCDEF")
    return ":".join(clean[i : i + 2] for i in range(0, len(clean), 2))


def format_fingerprint_compact(raw: str) -> str:
    return "".join(ch for ch in raw.upper() if ch in "0123456789ABCDEF")


def human_size(num_bytes: int | None) -> str:
    if not num_bytes or num_bytes <= 0:
        return "—"
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}" if unit in ("MB", "GB") else f"{int(round(value))} {unit}"
        value /= 1024.0
    return f"{num_bytes} B"


def parse_sha256sums(text: str) -> dict[str, str]:
    sums: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, filename = parts[0].strip().lower(), parts[1].strip().lstrip("*")
        if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
            sums[Path(filename).name] = digest
    return sums


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_qr_svg(url: str) -> str:
    if segno is None:
        return ""
    qr = segno.make(url, error="l")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", xmldecl=False, omitsize=True, border=4, dark="#000000", light="#FFFFFF")
    return buf.getvalue().decode("utf-8")


def _github_get(url: str, token: str | None = None, accept: str = "application/vnd.github+json") -> bytes:
    headers = {"User-Agent": "kpitan-apps-portal/1.0", "Accept": accept}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def fetch_releases_metadata(owner: str, repo: str, tags: set[str], token: str | None = None) -> dict[str, Any]:
    releases: dict[str, Any] = {}
    for tag in sorted(tags):
        api_url = f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{tag}"
        try:
            payload = json.loads(_github_get(api_url, token=token).decode("utf-8"))
        except urllib.error.URLError as exc:
            print(f"[warn] Could not fetch release metadata for {tag}: {exc}", file=sys.stderr)
            continue

        assets_map: dict[str, dict[str, Any]] = {}
        checksums: dict[str, str] = {}
        for asset in payload.get("assets", []):
            name = asset.get("name", "")
            assets_map[name] = {
                "size": asset.get("size"),
                "download_url": asset.get("browser_download_url"),
            }
            if name == "SHA256SUMS.txt" and asset.get("browser_download_url"):
                try:
                    raw = _github_get(asset["browser_download_url"], token=token, accept="application/octet-stream")
                    checksums.update(parse_sha256sums(raw.decode("utf-8", errors="replace")))
                except urllib.error.URLError as exc:
                    print(f"[warn] Could not fetch SHA256SUMS.txt for {tag}: {exc}", file=sys.stderr)

        releases[tag] = {
            "html_url": payload.get("html_url"),
            "published_at": payload.get("published_at"),
            "prerelease": bool(payload.get("prerelease", False)),
            "assets": assets_map,
            "checksums": checksums,
        }
    return releases


def build_apps_payload(
    catalog: dict[str, Any],
    fingerprint: str,
    releases: dict[str, Any],
    repo_dir: Path | None = None,
    clients: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    site = catalog["site"]
    owner = site["owner"]
    repo = site["repo"]
    fdroid_url = site["fdroid_repo_url"].rstrip("/")
    fp_compact = format_fingerprint_compact(fingerprint)
    fp_colons = format_fingerprint_colons(fingerprint)
    fdroid_add_url = f"{fdroid_url}?fingerprint={fp_compact}" if fp_compact else fdroid_url
    fdroid_deep_link = fdroid_add_url.replace("https://", "fdroidrepos://").replace("http://", "fdroidrepos://")

    apps_out: list[dict[str, Any]] = []
    for entry in catalog.get("apps", []):
        android_out = None
        android_cfg = entry.get("android")
        if android_cfg:
            tag = android_cfg["release_tag"]
            asset_name = android_cfg["asset"]
            rel = releases.get(tag, {})
            asset_meta = rel.get("assets", {}).get(asset_name, {})
            size_bytes = asset_meta.get("size")
            sha256 = rel.get("checksums", {}).get(asset_name)
            download_url = (
                asset_meta.get("download_url")
                or f"https://github.com/{owner}/{repo}/releases/download/{tag}/{asset_name}"
            )
            if repo_dir is not None:
                local_apk = repo_dir / asset_name
                if local_apk.is_file():
                    if not size_bytes:
                        size_bytes = local_apk.stat().st_size
                    if not sha256:
                        sha256 = file_sha256(local_apk)
            android_out = {
                "version": android_cfg["version"],
                "release_tag": tag,
                "release_url": rel.get("html_url") or f"https://github.com/{owner}/{repo}/releases/tag/{tag}",
                "asset": asset_name,
                "arch": android_cfg.get("arch", "universal"),
                "url": download_url,
                "size_bytes": size_bytes,
                "size_human": human_size(size_bytes),
                "sha256": sha256,
            }

        desktop_out = None
        desktop_cfg = entry.get("desktop")
        if desktop_cfg:
            tag = desktop_cfg["release_tag"]
            rel = releases.get(tag, {})
            platforms_out = []
            for plat in desktop_cfg.get("platforms", []):
                plat_tag = plat.get("release_tag") or tag
                plat_ver = plat.get("version") or desktop_cfg["version"]
                plat_rel = releases.get(plat_tag, {})
                asset_name = plat["asset"]
                asset_meta = plat_rel.get("assets", {}).get(asset_name, {})
                size_bytes = asset_meta.get("size")
                sha256 = plat_rel.get("checksums", {}).get(asset_name)
                download_url = (
                    asset_meta.get("download_url")
                    or f"https://github.com/{owner}/{repo}/releases/download/{plat_tag}/{asset_name}"
                )
                platforms_out.append(
                    {
                        "os": plat["os"],
                        "label": plat.get("label", OS_META.get(plat["os"], {}).get("label", plat["os"])),
                        "format": plat["format"],
                        "asset": asset_name,
                        "release_tag": plat_tag,
                        "version": plat_ver,
                        "url": download_url,
                        "size_bytes": size_bytes,
                        "size_human": human_size(size_bytes),
                        "sha256": sha256,
                    }
                )
            linux_installer_out = None
            if desktop_cfg.get("linux_installer"):
                installer_rel = str(desktop_cfg["linux_installer"]).lstrip("/")
                installer_url = f"{site['pages_url'].rstrip('/')}/{installer_rel}"
                linux_installer_out = {
                    "path": installer_rel,
                    "url": installer_url,
                    "command": f"curl -fsSL {installer_url} | bash",
                }
            windows_installer_out = None
            if desktop_cfg.get("windows_installer"):
                w_rel = str(desktop_cfg["windows_installer"]).lstrip("/")
                w_url = f"{site['pages_url'].rstrip('/')}/{w_rel}"
                windows_installer_out = {
                    "path": w_rel,
                    "url": w_url,
                    "command": f"irm {w_url} | iex",
                }
            desktop_out = {
                "version": desktop_cfg["version"],
                "release_tag": tag,
                "release_url": rel.get("html_url") or f"https://github.com/{owner}/{repo}/releases/tag/{tag}",
                "platforms": platforms_out,
                "linux_installer": linux_installer_out,
                "windows_installer": windows_installer_out,
            }

        apps_out.append(
            {
                "id": entry["id"],
                "name": entry["name"],
                "package_id": entry["package_id"],
                "brand": entry.get("brand", "Kpitan Apps"),
                "channel": entry.get("channel", ""),
                "category": entry.get("category", ""),
                "icon": entry["icon"],
                "summary": entry["summary"],
                "description": entry.get("description", ""),
                "highlights": entry.get("highlights", []),
                "android": android_out,
                "desktop": desktop_out,
            }
        )

    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "site": {
            "title": site["title"],
            "tagline": site.get("tagline", ""),
            "pages_url": site["pages_url"].rstrip("/"),
            "github_url": f"https://github.com/{owner}/{repo}",
        },
        "fdroid": {
            "name": site.get("fdroid_repo_name", site["title"]),
            "description": site.get("fdroid_repo_description", ""),
            "repo_url": fdroid_url,
            "add_url": fdroid_add_url,
            "deep_link": fdroid_deep_link,
            "fingerprint": fp_colons,
            "fingerprint_compact": fp_compact,
            "clients": (
                clients
                if clients is not None
                else [
                    {
                        "name": c["name"],
                        "url": c["url"],
                        "recommended": bool(c.get("recommended", False)),
                    }
                    for c in DEFAULT_FDROID_CLIENTS
                ]
            ),
        },
        "apps": apps_out,
    }


def _render_checksum_rows(app: dict[str, Any]) -> str:
    rows = []
    if app.get("android") and app["android"].get("sha256"):
        a = app["android"]
        rows.append(
            f'<li><code>{html.escape(a["asset"])}</code><span class="hash">{html.escape(a["sha256"])}</span></li>'
        )
    if app.get("desktop"):
        for p in app["desktop"]["platforms"]:
            if p.get("sha256"):
                rows.append(
                    f'<li><code>{html.escape(p["asset"])}</code><span class="hash">{html.escape(p["sha256"])}</span></li>'
                )
    if not rows:
        return ""
    return (
        '<details class="checksums">'
        "<summary>Ver checksums SHA-256</summary>"
        f'<ul>{"".join(rows)}</ul>'
        "</details>"
    )


def _render_app_card(app: dict[str, Any]) -> str:
    esc = html.escape
    highlights_html = "".join(f'<li>{esc(item)}</li>' for item in app.get("highlights", []))

    android_html = ""
    if app.get("android"):
        a = app["android"]
        android_html = f"""
        <div class="platform-block">
          <div class="platform-header">
            <span class="platform-title">Android</span>
            <span class="chip chip-indigo">v{esc(a["version"])} · {esc(a["arch"])}</span>
          </div>
          <p class="muted small">Disponible vía <strong>F-Droid</strong> (actualizaciones automáticas) o descarga directa del APK.</p>
          <div class="btn-row">
            <a class="btn btn-primary" href="{esc(a["url"])}" rel="noopener">
              Descargar APK ({esc(a["size_human"])})
            </a>
            <a class="btn btn-ghost" href="{esc(a["release_url"])}" target="_blank" rel="noopener">
              Ver release
            </a>
          </div>
        </div>"""

    desktop_html = ""
    if app.get("desktop"):
        d = app["desktop"]
        grouped: dict[str, list[dict[str, Any]]] = {}
        for p in d["platforms"]:
            grouped.setdefault(p["os"], []).append(p)
        cols = []
        for os_key in ("linux", "windows", "macos"):
            items = grouped.get(os_key)
            if not items:
                continue
            label = OS_META[os_key]["label"]
            links = []
            for item in items:
                links.append(
                    f'<a class="dl-item" href="{esc(item["url"])}" rel="noopener">'
                    f'<span class="dl-format">{esc(item["format"])}</span>'
                    f'<span class="dl-size">{esc(item["size_human"])}</span>'
                    f"</a>"
                )
            cols.append(f'<div class="os-col"><div class="os-name">{esc(label)}</div>{"".join(links)}</div>')
        installer_rows = []
        linux_inst = d.get("linux_installer")
        if linux_inst and linux_inst.get("command"):
            inst_id = f"install-linux-{app['id']}"
            installer_rows.append(
                f'<div class="kv-row">'
                f'<span class="kv-label">Linux</span>'
                f'<code id="{esc(inst_id)}">{esc(linux_inst["command"])}</code>'
                f'<button class="btn btn-ghost btn-sm" type="button" data-copy="{esc(inst_id)}">Copiar</button>'
                f'</div>'
            )
        win_inst = d.get("windows_installer")
        if win_inst and win_inst.get("command"):
            inst_id = f"install-windows-{app['id']}"
            installer_rows.append(
                f'<div class="kv-row">'
                f'<span class="kv-label">Windows</span>'
                f'<code id="{esc(inst_id)}">{esc(win_inst["command"])}</code>'
                f'<button class="btn btn-ghost btn-sm" type="button" data-copy="{esc(inst_id)}">Copiar</button>'
                f'</div>'
            )
        installer_html = ""
        if installer_rows:
            installer_html = f"""
          <div class="kv" style="margin-top:12px">
            <div class="muted small" style="font-size:0.78rem">Instalar / actualizar por terminal (sin admin / sudo):</div>
            {"".join(installer_rows)}
          </div>"""
        desktop_html = f"""
        <div class="platform-block">
          <div class="platform-header">
            <span class="platform-title">Escritorio</span>
            <span class="chip chip-amber">v{esc(d["version"])}</span>
          </div>
          <div class="os-grid">{"".join(cols)}</div>{installer_html}
        </div>"""
    else:
        desktop_html = """
        <div class="platform-block platform-note">
          <div class="platform-header">
            <span class="platform-title">Solo Android</span>
            <span class="chip">Google Play próximamente</span>
          </div>
          <p class="muted small">Esta app se publica acá como canal QA antes de su lanzamiento en Google Play Store.</p>
        </div>"""

    return f"""
    <article class="card app-card" id="{esc(app["id"])}">
      <div class="app-head">
        <img class="app-icon" src="{esc(app["icon"])}" alt="Ícono de {esc(app["name"])}" width="72" height="72" loading="lazy">
        <div class="app-meta">
          <div class="app-title-row">
            <h2>{esc(app["name"])}</h2>
            <span class="chip">{esc(app["category"])}</span>
            {f'<span class="chip chip-outline">{esc(app["channel"])}</span>' if app.get("channel") else ""}
          </div>
          <p class="brand-sub">{esc(app["brand"])} · <code>{esc(app["package_id"])}</code></p>
          <p class="app-summary">{esc(app["summary"])}</p>
        </div>
      </div>
      <p class="app-desc">{esc(app["description"])}</p>
      {f'<ul class="highlights">{highlights_html}</ul>' if highlights_html else ""}
      <div class="platforms-grid">
        {android_html}
        {desktop_html}
      </div>
      {_render_checksum_rows(app)}
    </article>"""


def render_html(payload: dict[str, Any]) -> str:
    esc = html.escape
    site = payload["site"]
    fdroid = payload["fdroid"]
    qr_svg = make_qr_svg(fdroid["add_url"])
    qr_block = (
        f'<div class="qr-box" aria-label="Código QR del repositorio F-Droid">{qr_svg}</div>'
        if qr_svg
        else '<div class="qr-box qr-fallback">QR disponible tras el build de CI</div>'
    )
    cards = "\n".join(_render_app_card(app) for app in payload["apps"])
    generated = payload["generated_at"][:10]

    return f"""<!doctype html>
<html lang="es" data-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(site["title"])} — F-Droid y descargas</title>
  <meta name="description" content="{esc(site["tagline"])}">
  <link rel="icon" href="assets/icons/kpitan-apps-icon.png" type="image/png">
  <style>
    :root {{
      --bg: #0F172A;
      --surface: #1E293B;
      --surface-alt: #162033;
      --border: #334155;
      --text: #F8FAFC;
      --muted: #94A3B8;
      --indigo: #6366F1;
      --indigo-cta: #4F46E5;
      --indigo-hover: #6366F1;
      --amber: #F59E0B;
      --ok: #10B981;
      --shadow: 0 12px 32px rgba(0, 0, 0, 0.35);
      --radius: 16px;
    }}
    html[data-theme="light"] {{
      --bg: #F8FAFC;
      --surface: #FFFFFF;
      --surface-alt: #F1F5F9;
      --border: #CBD5E1;
      --text: #0F172A;
      --muted: #475569;
      --shadow: 0 10px 28px rgba(15, 23, 42, 0.08);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Inter, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: radial-gradient(circle at top right, rgba(99, 102, 241, 0.14), transparent 36%),
                  radial-gradient(circle at top left, rgba(245, 158, 11, 0.08), transparent 30%),
                  var(--bg);
      color: var(--text);
      line-height: 1.5;
      min-height: 100vh;
    }}
    .wrap {{
      max-width: 1040px;
      margin: 0 auto;
      padding: 28px 18px 56px;
    }}
    .topbar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 24px;
    }}
    .logo {{
      display: flex;
      align-items: center;
      gap: 12px;
      text-decoration: none;
      color: var(--text);
      font-weight: 700;
      font-size: 1.15rem;
    }}
    .logo img {{
      width: 40px;
      height: 40px;
      border-radius: 10px;
    }}
    .hero {{
      margin-bottom: 24px;
    }}
    .hero h1 {{
      font-size: clamp(1.8rem, 4vw, 2.5rem);
      margin: 0 0 8px;
      letter-spacing: -0.02em;
    }}
    .hero p {{
      margin: 0;
      color: var(--muted);
      font-size: 1.02rem;
      max-width: 68ch;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 22px;
      box-shadow: var(--shadow);
    }}
    .fdroid-card {{
      display: grid;
      grid-template-columns: 1fr auto;
      gap: 24px;
      align-items: center;
      margin-bottom: 28px;
      border-color: rgba(99, 102, 241, 0.45);
    }}
    .fdroid-card h2 {{
      margin: 0 0 6px;
      font-size: 1.25rem;
    }}
    .kv {{
      margin-top: 12px;
      display: grid;
      gap: 8px;
    }}
    .kv-row {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      background: var(--surface-alt);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 8px 12px;
    }}
    .kv-label {{
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
      min-width: 90px;
      font-weight: 600;
    }}
    .kv code {{
      flex: 1;
      font-size: 0.85rem;
      word-break: break-all;
      color: var(--text);
      font-variant-numeric: tabular-nums;
    }}
    .qr-box {{
      background: #FFFFFF;
      border-radius: 14px;
      padding: 8px;
      width: 220px;
      height: 220px;
      display: flex;
      align-items: center;
      justify-content: center;
      border: 1px solid var(--border);
      flex-shrink: 0;
    }}
    .qr-box svg {{
      width: 100%;
      height: 100%;
      display: block;
      shape-rendering: crispEdges;
    }}
    .qr-fallback {{
      font-size: 0.8rem;
      color: #334155;
      text-align: center;
    }}
    .apps-list {{
      display: grid;
      gap: 20px;
    }}
    .app-head {{
      display: flex;
      gap: 16px;
      align-items: flex-start;
    }}
    .app-icon {{
      width: 72px;
      height: 72px;
      border-radius: 16px;
      flex-shrink: 0;
      object-fit: cover;
      border: 1px solid var(--border);
      background: var(--surface-alt);
    }}
    .app-meta {{ min-width: 0; flex: 1; }}
    .app-title-row {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }}
    .app-title-row h2 {{
      margin: 0;
      font-size: 1.35rem;
    }}
    .brand-sub {{
      margin: 2px 0 6px;
      font-size: 0.84rem;
      color: var(--muted);
    }}
    .app-summary {{
      margin: 0;
      font-weight: 500;
    }}
    .app-desc {{
      margin: 14px 0 10px;
      color: var(--muted);
      font-size: 0.94rem;
    }}
    .highlights {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      list-style: none;
      padding: 0;
      margin: 0 0 16px;
    }}
    .highlights li {{
      font-size: 0.8rem;
      padding: 4px 10px;
      border-radius: 999px;
      background: var(--surface-alt);
      border: 1px solid var(--border);
      color: var(--text);
    }}
    .platforms-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
      gap: 14px;
    }}
    .platform-block {{
      background: var(--surface-alt);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
    }}
    .platform-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 8px;
    }}
    .platform-title {{
      font-weight: 700;
      font-size: 0.96rem;
    }}
    .os-grid {{
      display: grid;
      gap: 8px;
    }}
    .os-col {{
      display: grid;
      gap: 6px;
    }}
    .os-name {{
      font-size: 0.78rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
    }}
    .dl-item {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      text-decoration: none;
      color: var(--text);
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 8px 11px;
      font-size: 0.88rem;
      transition: border-color 0.15s ease, transform 0.15s ease;
    }}
    .dl-item:hover {{
      border-color: var(--amber);
      transform: translateY(-1px);
    }}
    .dl-size {{
      color: var(--muted);
      font-size: 0.8rem;
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }}
    .chip {{
      font-size: 0.75rem;
      font-weight: 600;
      padding: 3px 9px;
      border-radius: 999px;
      background: rgba(148, 163, 184, 0.16);
      color: var(--text);
      white-space: nowrap;
    }}
    .chip-indigo {{ background: rgba(99, 102, 241, 0.22); color: #C7D2FE; }}
    .chip-amber {{ background: rgba(245, 158, 11, 0.2); color: #FDE68A; }}
    .chip-outline {{ border: 1px solid var(--border); background: transparent; color: var(--muted); }}
    html[data-theme="light"] .chip-indigo {{ color: #3730A3; }}
    html[data-theme="light"] .chip-amber {{ color: #92400E; }}
    .btn-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 12px;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      padding: 10px 16px;
      min-height: 44px;
      border-radius: 10px;
      font-weight: 600;
      font-size: 0.88rem;
      text-decoration: none;
      cursor: pointer;
      border: 1px solid transparent;
      transition: background-color 0.15s ease, border-color 0.15s ease;
    }}
    .btn-primary {{
      background: var(--indigo-cta);
      color: #FFFFFF;
    }}
    .btn-primary:hover {{ background: var(--indigo-hover); }}
    .btn-ghost {{
      background: transparent;
      color: var(--text);
      border-color: var(--border);
    }}
    .btn-ghost:hover {{ border-color: var(--indigo); }}
    .btn-sm {{
      padding: 7px 12px;
      min-height: 38px;
      font-size: 0.8125rem;
      border-radius: 8px;
    }}
    .clients-row {{
      margin-top: 14px;
      padding-top: 12px;
      border-top: 1px solid var(--border);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }}
    .clients-label {{
      font-size: 0.82rem;
      color: var(--muted);
      margin-right: 4px;
    }}
    .btn-recommended {{
      border-color: rgba(245, 158, 11, 0.7);
      background: rgba(245, 158, 11, 0.14);
      color: var(--text);
    }}
    .btn-recommended:hover {{
      border-color: var(--amber);
      background: rgba(245, 158, 11, 0.24);
    }}
    .btn-badge {{
      font-size: 0.68rem;
      font-weight: 700;
      padding: 1px 6px;
      border-radius: 999px;
      background: var(--amber);
      color: #0F172A;
      margin-left: 2px;
    }}
    .onboarding-box {{
      margin-top: 14px;
      padding-top: 12px;
      border-top: 1px solid var(--border);
    }}
    .onboarding-title {{
      font-size: 0.86rem;
      font-weight: 700;
      margin: 0 0 8px;
      color: var(--text);
    }}
    .steps-list {{
      list-style: none;
      padding: 0;
      margin: 0;
      display: grid;
      gap: 8px;
    }}
    .steps-list li {{
      display: flex;
      gap: 10px;
      align-items: flex-start;
      font-size: 0.84rem;
      color: var(--muted);
    }}
    .steps-list li strong {{
      color: var(--text);
    }}
    .step-num {{
      width: 22px;
      height: 22px;
      border-radius: 999px;
      background: var(--indigo);
      color: #FFFFFF;
      font-size: 0.75rem;
      font-weight: 700;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      margin-top: 1px;
    }}
    .checksums {{
      margin-top: 14px;
      border-top: 1px solid var(--border);
      padding-top: 10px;
      font-size: 0.82rem;
      color: var(--muted);
    }}
    .checksums summary {{
      cursor: pointer;
      font-weight: 600;
    }}
    .checksums ul {{
      list-style: none;
      padding: 8px 0 0;
      margin: 0;
      display: grid;
      gap: 6px;
    }}
    .checksums li {{
      display: flex;
      flex-direction: column;
      gap: 2px;
      background: var(--surface-alt);
      border-radius: 8px;
      padding: 6px 10px;
    }}
    .checksums .hash {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.74rem;
      word-break: break-all;
      color: var(--muted);
    }}
    .muted {{ color: var(--muted); }}
    .small {{ font-size: 0.86rem; margin: 0; }}
    .footer {{
      margin-top: 36px;
      text-align: center;
      color: var(--muted);
      font-size: 0.84rem;
      display: grid;
      gap: 6px;
    }}
    .footer a {{ color: var(--indigo-hover); text-decoration: none; }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{
        transition-duration: 0.01ms !important;
        animation-duration: 0.01ms !important;
      }}
    }}
    @media (max-width: 720px) {{
      .fdroid-card {{
        grid-template-columns: 1fr;
      }}
      .qr-box {{
        margin: 0 auto;
      }}
      .app-head {{
        flex-direction: column;
      }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header class="topbar">
      <a class="logo" href="./">
        <img src="assets/icons/kpitan-apps-icon.png" alt="Kpitan Apps" width="40" height="40">
        <span>{esc(site["title"])}</span>
      </a>
      <div class="btn-row" style="margin-top:0">
        <a class="btn btn-ghost btn-sm" href="apps.json">apps.json</a>
        <a class="btn btn-ghost btn-sm" href="{esc(site["github_url"])}" target="_blank" rel="noopener">GitHub</a>
        <button class="btn btn-ghost btn-sm" id="theme-toggle" type="button" aria-label="Cambiar tema">Tema</button>
      </div>
    </header>

    <section class="hero">
      <h1>{esc(site["title"])}</h1>
      <p>{esc(site["tagline"])}</p>
    </section>

    <section class="card fdroid-card" aria-label="Repositorio F-Droid">
      <div>
        <h2>Repositorio F-Droid (Android)</h2>
        <p class="muted small">
          Agregá este repo una sola vez en <strong>F-Droid</strong>, <strong>Droid-ify</strong> o <strong>Neo Store</strong>
          para recibir actualizaciones automáticas de todas las apps Android.
        </p>
        <div class="kv">
          <div class="kv-row">
            <span class="kv-label">URL</span>
            <code id="fdroid-url">{esc(fdroid["repo_url"])}</code>
            <button class="btn btn-ghost btn-sm" type="button" data-copy="fdroid-url">Copiar</button>
          </div>
          <div class="kv-row">
            <span class="kv-label">Fingerprint</span>
            <code id="fdroid-fp">{esc(fdroid["fingerprint"] or "Pendiente")}</code>
            <button class="btn btn-ghost btn-sm" type="button" data-copy="fdroid-fp">Copiar</button>
          </div>
        </div>
        <div class="onboarding-box">
          <div class="onboarding-title">¿Primera vez? Instalá en 3 pasos</div>
          <ol class="steps-list">
            <li><span class="step-num">1</span><span><strong>Instalá una tienda F-Droid (solo la primera vez):</strong> descargá <strong>Neo Store</strong> <em>(probada y recomendada)</em> o <strong>Droid-ify</strong> desde los botones de abajo. Si Android pregunta, habilitá <em>"Instalar apps desconocidas"</em> para tu navegador.</span></li>
            <li><span class="step-num">2</span><span><strong>Agregá el repositorio Kpitan Apps:</strong> si estás desde el celu tocá <strong>Abrir en Neo Store / Droid-ify / F-Droid</strong>; si estás en la PC abrí la tienda en tu celu y <strong>escaneá el QR</strong>.</span></li>
            <li><span class="step-num">3</span><span><strong>Instalá y actualizá automáticamente:</strong> buscá <strong>YtDown</strong> o <strong>GeoQuiz World</strong> dentro de la tienda; cada nueva versión te va a aparecer sola para actualizar.</span></li>
          </ol>
        </div>
        <div class="btn-row">
          <a class="btn btn-primary" href="{esc(fdroid["deep_link"])}">Abrir en Neo Store / Droid-ify / F-Droid</a>
          <a class="btn btn-ghost" href="repo/index-v2.json" target="_blank" rel="noopener">Ver index-v2.json</a>
        </div>
        <div class="clients-row">
          <span class="clients-label">Paso 1 — Descarga directa del cliente:</span>
          {"".join(f'<a class="btn btn-ghost btn-sm{" btn-recommended" if c.get("recommended") else ""}" href="{esc(c["url"])}" rel="noopener">{esc(c["name"])}{""" <span class="btn-badge">Recomendada</span>""" if c.get("recommended") else ""}</a>' for c in fdroid.get("clients", []))}
        </div>
      </div>
      {qr_block}
    </section>

    <main class="apps-list">
      {cards}
    </main>

    <footer class="footer">
      <div>by <strong>Kpitan Games</strong> · Última generación: {esc(generated)} UTC</div>
      <div>
        <a href="repo/">Índice F-Droid</a> ·
        <a href="apps.json">Catálogo JSON</a> ·
        <a href="{esc(site["github_url"])}/releases" target="_blank" rel="noopener">Todos los releases</a>
      </div>
    </footer>
  </div>

  <script>
    (function () {{
      const root = document.documentElement;
      const saved = localStorage.getItem("kpitan-apps-theme");
      if (saved === "light" || saved === "dark") {{
        root.setAttribute("data-theme", saved);
      }}
      const btn = document.getElementById("theme-toggle");
      if (btn) {{
        btn.addEventListener("click", () => {{
          const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
          root.setAttribute("data-theme", next);
          localStorage.setItem("kpitan-apps-theme", next);
        }});
      }}
      document.querySelectorAll("[data-copy]").forEach((el) => {{
        el.addEventListener("click", async () => {{
          const target = document.getElementById(el.getAttribute("data-copy"));
          if (!target) return;
          try {{
            await navigator.clipboard.writeText(target.textContent.trim());
            const prev = el.textContent;
            el.textContent = "Copiado";
            setTimeout(() => {{ el.textContent = prev; }}, 1400);
          }} catch (_err) {{
            // Ignore clipboard errors on restricted origins
          }}
        }});
      }});
    }})();
  </script>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Kpitan Apps portal")
    parser.add_argument("--catalog", type=Path, default=Path("catalog.yml"))
    parser.add_argument("--site-dir", type=Path, default=Path("site"))
    parser.add_argument("--fingerprint", type=str, default=os.environ.get("FDROID_REPO_SHA256", ""))
    parser.add_argument("--releases-json", type=Path, default=None)
    parser.add_argument("--skip-fetch", action="store_true")
    args = parser.parse_args(argv)

    catalog = yaml.safe_load(args.catalog.read_text(encoding="utf-8"))
    site = catalog["site"]
    tags: set[str] = set()
    for app in catalog.get("apps", []):
        if app.get("android") and app["android"].get("release_tag"):
            tags.add(app["android"]["release_tag"])
        if app.get("desktop"):
            if app["desktop"].get("release_tag"):
                tags.add(app["desktop"]["release_tag"])
            for plat in app["desktop"].get("platforms", []):
                if plat.get("release_tag"):
                    tags.add(plat["release_tag"])

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if args.releases_json:
        releases = json.loads(args.releases_json.read_text(encoding="utf-8"))
    elif args.skip_fetch:
        releases = {}
    else:
        releases = fetch_releases_metadata(site["owner"], site["repo"], tags, token=token)

    clients = resolve_fdroid_clients(token=token, skip_fetch=bool(args.skip_fetch or args.releases_json))

    args.site_dir.mkdir(parents=True, exist_ok=True)
    repo_dir = args.site_dir / "repo"
    payload = build_apps_payload(
        catalog=catalog,
        fingerprint=args.fingerprint,
        releases=releases,
        repo_dir=repo_dir if repo_dir.is_dir() else None,
        clients=clients,
    )

    icons_src = args.catalog.parent / "assets" / "icons"
    if icons_src.is_dir():
        icons_dst = args.site_dir / "assets" / "icons"
        icons_dst.mkdir(parents=True, exist_ok=True)
        for icon in icons_src.iterdir():
            if icon.is_file():
                shutil.copy2(icon, icons_dst / icon.name)

    install_src = args.catalog.parent / "install"
    if install_src.is_dir():
        install_dst = args.site_dir / "install"
        install_dst.mkdir(parents=True, exist_ok=True)
        for script_file in install_src.iterdir():
            if script_file.is_file():
                shutil.copy2(script_file, install_dst / script_file.name)

    (args.site_dir / ".nojekyll").write_text("", encoding="utf-8")
    (args.site_dir / "apps.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (args.site_dir / "index.html").write_text(render_html(payload), encoding="utf-8")
    print(f"Built portal at {args.site_dir} ({len(payload['apps'])} apps)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
