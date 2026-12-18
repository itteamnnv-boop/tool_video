"""⬆ Phát hành bản cập nhật trong app (máy build). Khoá / token / lịch sử ở %USERPROFILE%\\.videoagent-release (NGOÀI repo):
  signing_key.pem      khoá bí mật Ed25519 ký bản kê (SAO LƯU cẩn thận — mất thì máy đã cài không nhận bản mới)
  config.json          {"repo": "<chủ>/<repo công khai chỉ chứa bản build>"}
  github_token.txt     token GitHub có quyền ghi Releases của repo đó (hoặc biến môi trường VIDEOAGENT_RELEASE_TOKEN)
  history/             bản kê các phiên bản đã chuẩn bị (để tính tệp thay đổi so với bản trước)

Lệnh (chạy trong thư mục videoagent, bằng .venv\\Scripts\\python):
  python tools\\release.py init-key            tạo khoá (1 lần) + ghi khoá công khai vào app\\updater.py
  python tools\\release.py prepare [--notes …]  build.ps1 tự gọi sau PyInstaller: release.json trong bản build,
                                               dist\\update\\<ver>\\{manifest.json, manifest.sig, files-<ver>.zip}
  python tools\\release.py publish             đẩy dist\\update\\<ver> + bộ cài lên GitHub Releases (bản mới nhất)
Bản đầu tiên có chức năng cập nhật = BẢN NỀN (mọi tệp tag ""): máy cài nó bằng bộ cài; từ bản sau chỉ đẩy tệp thay đổi."""
import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from app import __version__  # noqa: E402
from app.updater import RELEASE_FILE, canonical, scan, vtuple  # noqa: E402

HOME = Path(os.environ.get("VIDEOAGENT_RELEASE_HOME") or Path.home() / ".videoagent-release")
KEY_FILE = HOME / "signing_key.pem"
HISTORY = HOME / "history"
DIST = Path(os.environ.get("VIDEOAGENT_RELEASE_DIST") or HERE / "dist" / "VideoAgent")
OUT = Path(os.environ.get("VIDEOAGENT_RELEASE_OUT") or HERE / "dist" / "update")


def _key():
    from cryptography.hazmat.primitives import serialization

    if not KEY_FILE.is_file():
        sys.exit(f"Chưa có khoá ký: chạy  python tools\\release.py init-key  (sẽ tạo {KEY_FILE})")
    return serialization.load_pem_private_key(KEY_FILE.read_bytes(), password=None)


def public_b64(priv) -> str:
    from cryptography.hazmat.primitives import serialization

    raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def init_key(force: bool = False, write_app: bool = True) -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if KEY_FILE.is_file() and not force:
        priv = _key()
        print("Đã có khoá:", KEY_FILE)
    else:
        HOME.mkdir(parents=True, exist_ok=True)
        priv = Ed25519PrivateKey.generate()
        KEY_FILE.write_bytes(priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()))
        print("Đã tạo khoá:", KEY_FILE, "— SAO LƯU file này (mất khoá = máy đã cài không nhận bản mới)")
    pub = public_b64(priv)
    if write_app:
        up = HERE / "app" / "updater.py"
        text = up.read_text("utf-8")
        new = re.sub(r'^PUBLIC_KEY = ".*"$', f'PUBLIC_KEY = "{pub}"', text, count=1, flags=re.M)
        if new != text:
            up.write_text(new, "utf-8")
            print("Đã ghi khoá công khai vào app\\updater.py")
    print("Khoá công khai:", pub)
    return pub


def _previous(version: str) -> dict | None:
    """Bản kê phiên bản gần nhất TRƯỚC version (lịch sử trên máy build)."""
    best = None
    for f in HISTORY.glob("manifest-*.json"):
        try:
            m = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if vtuple(m.get("version")) < vtuple(version) and (best is None or vtuple(m["version"]) > vtuple(best["version"])):
            best = m
    return best


def prepare(notes: str = "", version: str = __version__) -> Path:
    if not DIST.is_dir():
        sys.exit(f"Chưa có bản build {DIST}")
    files = scan(DIST)
    prev = _previous(version)
    out = OUT / version
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*"):
        old.unlink()
    changed = []
    entries = {}
    for rel, (sha, size) in files.items():
        p = (prev or {}).get("files", {}).get(rel)
        if prev is None:
            tag = ""  # bản nền: máy có bản này từ bộ cài
        elif p and p[0] == sha:
            tag = p[2]  # không đổi so với bản trước → gói cũ (hoặc bản nền)
        else:
            tag = version
            changed.append(rel)
        entries[rel] = [sha, size, tag]
    if changed:
        with zipfile.ZipFile(out / f"files-{version}.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for rel in changed:
                zf.write(DIST / rel, rel)
    manifest = {"version": version, "channel": "stable", "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "notes": notes.strip(), "base": prev["version"] if prev else "", "files": entries}
    sig = base64.b64encode(_key().sign(canonical(manifest))).decode()
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    (out / "manifest.sig").write_text(sig, "ascii")
    (DIST / RELEASE_FILE).write_text(json.dumps({"version": version, "files": {r: v[0] for r, v in files.items()}},
                                                ensure_ascii=False), "utf-8")
    HISTORY.mkdir(parents=True, exist_ok=True)
    (HISTORY / f"manifest-{version}.json").write_text(json.dumps(manifest, ensure_ascii=False), "utf-8")
    size = sum(files[r][1] for r in changed) / 1048576
    print(f"Bản kê {version}: {len(files)} tệp · " + (f"bản trước {prev['version']} → {len(changed)} tệp đổi ({size:.1f} MB)"
                                                     if prev else "BẢN NỀN (máy cài bằng bộ cài; bản sau mới có gói thay đổi)"))
    print("Ra:", out)
    return out


# ---------------------------------------------------------------------- GitHub Releases
def _config() -> tuple[str, str]:
    try:
        repo = json.loads((HOME / "config.json").read_text("utf-8-sig"))["repo"]  # utf-8-sig: tệp ghi bằng PowerShell có BOM
    except (OSError, ValueError, KeyError):
        sys.exit(f"Thiếu {HOME / 'config.json'}: {{\"repo\": \"<chủ>/<repo phát hành>\"}}")
    token = os.environ.get("VIDEOAGENT_RELEASE_TOKEN") or ""
    if not token and (HOME / "github_token.txt").is_file():
        token = (HOME / "github_token.txt").read_text("utf-8-sig").strip()
    if not token:
        sys.exit(f"Thiếu token GitHub: {HOME / 'github_token.txt'} hoặc biến VIDEOAGENT_RELEASE_TOKEN")
    return repo, token


def _api(method: str, url: str, token: str, data=None, ctype: str = "application/json"):
    body = json.dumps(data).encode() if isinstance(data, (dict, list)) else data
    req = urllib.request.Request(url, data=body, method=method, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "Content-Type": ctype,
        "User-Agent": "VideoAgent-Release", "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=600) as r:  # noqa: S310
        raw = r.read()
        return json.loads(raw) if raw else {}


README = """# VideoAgent — bản phát hành

Repo này CHỈ chứa bản build của VideoAgent (mã nguồn ở repo riêng tư).

- Bộ cài: tải `VideoAgent-Setup-<phiên bản>.exe` ở mục **Releases**.
- Máy đã cài từ 1.0.4 tự cập nhật trong app (⬆): bản kê `manifest.json` có chữ ký số (`manifest.sig`),
  app chỉ nhận bản cập nhật có chữ ký hợp lệ.
"""


def _ensure_commit(api: str, token: str) -> None:
    """Repo phát hành còn trống (chưa có commit) → GitHub không gắn được nhãn cho bản phát hành: tạo README."""
    try:
        _api("GET", f"{api}/commits?per_page=1", token)
        return
    except urllib.error.HTTPError as exc:
        if exc.code != 409:  # 409 = repo trống
            raise
    _api("PUT", f"{api}/contents/README.md", token,
         {"message": "Khởi tạo repo phát hành VideoAgent", "content": base64.b64encode(README.encode("utf-8")).decode()})
    print("Repo phát hành còn trống — đã tạo README.md (commit đầu tiên)")


def publish(version: str = "") -> None:
    version = version or __version__  # --version: đăng 1 bản đã chuẩn bị trước đó (VD 1.0.6 khi app đã lên 1.0.7)
    out = OUT / version
    if not (out / "manifest.json").is_file():
        sys.exit(f"Chưa chuẩn bị {out} — chạy build.ps1 (hoặc release.py prepare) trước")
    m = json.loads((out / "manifest.json").read_text("utf-8"))
    if m["version"] != version:
        sys.exit("Bản kê không khớp phiên bản")
    repo, token = _config()
    api = f"https://api.github.com/repos/{repo}"
    tag = f"v{version}"
    _ensure_commit(api, token)
    try:
        rel = _api("GET", f"{api}/releases/tags/{tag}", token)
        print("Đã có bản phát hành", tag, "— thay các tệp")
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        rel = _api("POST", f"{api}/releases", token, {"tag_name": tag, "name": f"VideoAgent {version}",
                                                      "body": m.get("notes") or f"VideoAgent {version}",
                                                      "make_latest": "true"})
        print("Tạo bản phát hành", tag)
    existing = {a["name"]: a["id"] for a in rel.get("assets", [])}
    assets = sorted(out.glob("*"))
    setup = HERE / "dist" / "installer" / f"VideoAgent-Setup-{version}.exe"
    if setup.is_file():
        assets.append(setup)
    for f in assets:
        if f.name in existing:
            _api("DELETE", f"{api}/releases/assets/{existing[f.name]}", token)
        up = rel["upload_url"].split("{")[0] + "?name=" + urllib.parse.quote(f.name)
        print(f"  ↑ {f.name} ({f.stat().st_size / 1048576:.1f} MB)")
        _api("POST", up, token, f.read_bytes(), "application/octet-stream")
    _api("PATCH", f"{api}/releases/{rel['id']}", token, {"make_latest": "true"})
    print(f"Xong: https://github.com/{repo}/releases/tag/{tag}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init-key", "prepare", "publish"])
    ap.add_argument("--notes", default="")
    ap.add_argument("--notes-file", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--version", default="", help="publish: phiên bản cần đăng (mặc định = phiên bản app)")
    a = ap.parse_args()
    if a.cmd == "init-key":
        init_key(a.force)
    elif a.cmd == "prepare":
        notes = a.notes
        if a.notes_file and Path(a.notes_file).is_file():
            notes = Path(a.notes_file).read_text("utf-8")
        prepare(notes)
    else:
        publish(a.version)


if __name__ == "__main__":
    main()
