"""⬆ Cập nhật trong app (không cần bộ cài khi máy đã cài): bản kê ký số Ed25519 + gói tệp thay đổi trên GitHub Releases.

Phát hành (máy build — tools/release.py): sau PyInstaller, tính SHA-256 mọi tệp của bản build → bản kê (manifest.json)
  {"version", "date", "notes", "channel": "stable", "files": {"<đường dẫn tương đối>": [sha256, size, tag]}}
  tag = bản phát hành có gói files-<tag>.zip chứa đúng nội dung tệp đó ("" = có sẵn từ bộ cài bản nền), ký bằng khoá bí
  mật (chỉ trên máy build) → manifest.sig. Bản build mang theo release.json (danh sách tệp của chính nó).
Máy đã cài (bản build, không phải mã nguồn):
  check()    — tải manifest + chữ ký của bản mới nhất, KIỂM CHỮ KÝ bằng khoá công khai trong app, so phiên bản
  download() — tính băm tệp đang có, chỉ tải các gói chứa tệp khác, giải nén vào _update/<ver>/files, kiểm băm từng tệp
  apply()    — ghi kế hoạch (pending.json) + mở tiến trình áp dụng (PowerShell, APPLY_PS1) rồi đóng app. Tiến trình đó
               chờ app thoát hẳn (tệp như _internal/base_library.zip bị app đang chạy khoá), đổi tên tệp cũ *.old-upd,
               đặt tệp mới, mở bản mới; lỗi đổi tệp / bản mới không báo "mở được" trong 150 giây → trả bản cũ.
  on_boot()  — bản mới mở được (bootstrap giao diện) → ghi boot-ok, cập nhật số phiên bản trong "Apps & features",
               dọn tệp *.old-upd khi tiến trình canh đã xong.
Dữ liệu người dùng (%APPDATA%\\VideoAgent) không bị đụng tới."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import __version__

log = logging.getLogger("app.updater")

# khoá công khai kiểm chữ ký bản kê (khoá bí mật chỉ ở máy build: %USERPROFILE%\.videoagent-release\signing_key.pem)
PUBLIC_KEY = "HDurHjwlinpJAtTGXxfi8gQUnpUy46XzS/CZLfuTDqU="
DEFAULT_REPO = "itteamnnv-boop/videoagent-releases"  # repo công khai CHỈ chứa bản build (mã nguồn vẫn riêng tư)
APP_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E1F4C2A-8B7D-4E5A-9C3B-2F6A7D1E0B94}_is1"
RELEASE_FILE = "release.json"
UPDATE_DIR = "_update"
OLD_SUFFIX = ".old-upd"
KEEP = ("unins",)  # tệp gỡ cài đặt của Inno Setup — không thuộc bản build, không bao giờ xoá
WATCH_SECONDS = 150
TIMEOUT = 30


class UpdateError(Exception):
    pass


# ---------------------------------------------------------------------- dùng chung (app + tools/release.py)
def vtuple(v: str) -> tuple:
    out = []
    for p in str(v or "0").split("."):
        try:
            out.append(int(p))
        except ValueError:
            out.append(0)
    return tuple(out + [0] * (4 - len(out)))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def skip_path(rel: str) -> bool:
    """Tệp không thuộc bản build: thư mục cập nhật, bản cũ đã đổi tên, gỡ cài đặt, release.json."""
    first = rel.split("/", 1)[0]
    name = rel.rsplit("/", 1)[-1]
    return (first == UPDATE_DIR or OLD_SUFFIX in name or name == RELEASE_FILE
            or (first == rel and name.lower().startswith(KEEP)))


def scan(root: Path) -> dict[str, list]:
    """{đường dẫn tương đối: [sha256, size]} mọi tệp của bản build trong root."""
    out = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if skip_path(rel):
            continue
        out[rel] = [sha256_file(p), p.stat().st_size]
    return out


def canonical(manifest: dict) -> bytes:
    return json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def verify(manifest_bytes: bytes, sig_b64: str, public_key: str = "") -> dict:
    """Kiểm chữ ký Ed25519 của bản kê → dict. Sai / thiếu khoá → UpdateError (không bao giờ dùng bản kê chưa kiểm)."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    key = public_key or PUBLIC_KEY
    if not key:
        raise UpdateError("Bản app này chưa có khoá kiểm chữ ký cập nhật")
    try:
        data = json.loads(manifest_bytes.decode("utf-8"))
        Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(base64.b64decode(sig_b64.strip()),
                                                                         canonical(data))
    except (InvalidSignature, ValueError) as exc:
        raise UpdateError("Chữ ký bản cập nhật KHÔNG hợp lệ — đã từ chối") from exc
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict) or not data.get("version"):
        raise UpdateError("Bản kê cập nhật hỏng")
    return data


# ---------------------------------------------------------------------- phía app
def app_dir() -> Path:
    return Path(sys.executable).resolve().parent


def can_update() -> bool:
    return bool(getattr(sys, "frozen", False)) and sys.platform == "win32"


class Updater:
    def __init__(self, settings, emit=None, root: Path | None = None, base_url: str | None = None,
                 public_key: str = "", version: str = __version__) -> None:
        self.settings, self.emit = settings, emit or (lambda e, d: None)
        self.root = Path(root) if root else app_dir()
        self._base = base_url
        self.public_key = public_key
        self.version = version
        self._lock = threading.RLock()
        self.st = {"state": "idle", "latest": "", "notes": "", "date": "", "error": "", "checked": "",
                   "need_mb": 0.0, "done_mb": 0.0, "files": 0, "ready": False}
        self._manifest: dict | None = None
        self._cancel = threading.Event()

    # ---- địa chỉ
    def base_url(self) -> str:
        if self._base:
            return self._base.rstrip("/")
        repo = str(self.settings.get("update_repo") or DEFAULT_REPO).strip().strip("/")
        return f"https://github.com/{repo}/releases"

    def _get(self, url: str, timeout: float = TIMEOUT) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "VideoAgent-Updater"})
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — https cố định / máy thử
            return r.read()

    def _set(self, **kw) -> None:
        with self._lock:
            self.st.update(kw)
        self.emit("update_changed", self.state())

    def state(self) -> dict:
        with self._lock:
            return {**self.st, "current": self.version, "supported": can_update() or self._base is not None,
                    "repo": str(self.settings.get("update_repo") or DEFAULT_REPO),
                    "auto": bool(self.settings.get("update_auto_check", True))}

    # ---- kiểm tra
    def check(self) -> dict:
        self._set(state="checking", error="")
        try:
            raw = self._get(f"{self.base_url()}/latest/download/manifest.json")
            sig = self._get(f"{self.base_url()}/latest/download/manifest.sig").decode("ascii", "replace")
            m = verify(raw, sig, self.public_key)
        except UpdateError as exc:
            self._set(state="error", error=str(exc))
            raise
        except Exception as exc:  # noqa: BLE001 — mất mạng / chưa có bản phát hành
            self._set(state="error", error=f"Không kiểm tra được: {str(exc)[:160]}")
            raise UpdateError(self.st["error"]) from exc
        newer = vtuple(m["version"]) > vtuple(self.version)
        with self._lock:
            self._manifest = m if newer else None
        self._set(state="available" if newer else "latest", latest=m["version"], notes=str(m.get("notes") or "")[:4000],
                  date=str(m.get("date") or ""), checked=time.strftime("%H:%M %d/%m"),
                  ready=newer and self._staged_ok(m))
        return self.state()

    # ---- tải
    def _stage(self, m: dict) -> Path:
        return self.root / UPDATE_DIR / m["version"]

    def _staged_ok(self, m: dict) -> bool:
        return (self._stage(m) / "ready.json").is_file()

    def plan(self, m: dict) -> tuple[dict, list]:
        """(cần tải {rel: [sha, size, tag]}, xoá [rel]). So băm tệp đang có với bản kê."""
        local = scan(self.root)
        need = {rel: v for rel, v in m["files"].items() if (local.get(rel) or [None])[0] != v[0]}
        old = self._release().get("files") or {}
        remove = [rel for rel in old if rel not in m["files"] and (self.root / rel).is_file()]
        return need, remove

    def _release(self) -> dict:
        try:
            return json.loads((self.root / RELEASE_FILE).read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def download(self) -> dict:
        with self._lock:
            m = self._manifest
        if m is None:
            raise UpdateError("Chưa có bản mới — bấm Kiểm tra")
        self._cancel.clear()
        self._set(state="downloading", error="", done_mb=0.0)
        try:
            need, remove = self.plan(m)
            if any(not v[2] for v in need.values()):
                missing = [r for r, v in need.items() if not v[2]][:3]
                raise UpdateError("Bản cài trên máy thiếu / khác tệp gốc (" + ", ".join(missing) +
                                  ") — cài lại bằng bộ cài một lần")
            stage = self._stage(m)
            files_dir = stage / "files"
            shutil.rmtree(files_dir, ignore_errors=True)
            (stage / "ready.json").unlink(missing_ok=True)
            files_dir.mkdir(parents=True, exist_ok=True)
            tags = sorted({v[2] for v in need.values()}, key=vtuple)
            total = sum(v[1] for v in need.values())
            self._set(need_mb=round(total / 1048576, 1), files=len(need))
            done = 0
            for tag in tags:
                pack = stage / f"files-{tag}.zip"
                self._fetch(f"{self.base_url()}/download/v{tag}/files-{tag}.zip", pack)
                with zipfile.ZipFile(pack) as zf:
                    names = set(zf.namelist())
                    for rel, (sha, size, t) in need.items():
                        if t != tag:
                            continue
                        if rel not in names:
                            raise UpdateError(f"Gói {tag} thiếu tệp {rel}")
                        dest = files_dir / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(rel) as src, open(dest, "wb") as out:
                            shutil.copyfileobj(src, out, 1024 * 1024)
                        if sha256_file(dest) != sha:
                            raise UpdateError(f"Tệp {rel} tải về không khớp mã băm — đã từ chối")
                        done += size
                        self._set(done_mb=round(done / 1048576, 1))
                        if self._cancel.is_set():
                            raise UpdateError("Đã dừng tải")
                pack.unlink(missing_ok=True)
            (stage / "manifest.json").write_text(json.dumps(m, ensure_ascii=False), "utf-8")
            (stage / "ready.json").write_text(json.dumps({"need": list(need), "remove": remove}, ensure_ascii=False),
                                              "utf-8")
        except UpdateError as exc:
            self._set(state="error", error=str(exc))
            raise
        except Exception as exc:  # noqa: BLE001
            self._set(state="error", error=f"Tải lỗi: {str(exc)[:200]}")
            raise UpdateError(self.st["error"]) from exc
        self._set(state="ready", ready=True)
        return self.state()

    def _fetch(self, url: str, dest: Path) -> None:
        """Tải 1 gói, tiếp tục được khi mất mạng giữa chừng (Range)."""
        for attempt in range(5):
            have = dest.stat().st_size if dest.exists() else 0
            headers = {"User-Agent": "VideoAgent-Updater"}
            if have:
                headers["Range"] = f"bytes={have}-"
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310
                    mode = "ab" if have and r.status == 206 else "wb"
                    with open(dest, mode) as fh:
                        while True:
                            if self._cancel.is_set():
                                raise UpdateError("Đã dừng tải")
                            chunk = r.read(1024 * 256)
                            if not chunk:
                                break
                            fh.write(chunk)
                return
            except UpdateError:
                raise
            except Exception as exc:  # noqa: BLE001 — mạng chập chờn → thử lại, nối tiếp phần đã có
                log.warning("tải %s lỗi (lần %s): %s", url, attempt + 1, exc)
                time.sleep(min(10, 1 + attempt * 2))
        raise UpdateError("Mất mạng khi tải bản cập nhật — bấm Tải lại để tiếp tục")

    def cancel(self) -> None:
        self._cancel.set()

    # ---- áp dụng
    def apply(self, close=None, spawn: bool = True) -> dict:
        """KHÔNG đổi tệp khi app còn chạy (vài tệp bị app đang chạy khoá, VD _internal/base_library.zip): chỉ ghi kế
        hoạch (pending.json), mở tiến trình áp dụng (PowerShell) rồi close() — tiến trình đó chờ app thoát hẳn, đổi tệp,
        mở bản mới, chờ bản mới báo "mở được"; lỗi / quá giờ → trả bản cũ + mở bản cũ."""
        with self._lock:
            m = self._manifest
        if m is None or not self._staged_ok(m):
            raise UpdateError("Chưa tải xong bản cập nhật")
        stage = self._stage(m)
        info = json.loads((stage / "ready.json").read_text("utf-8"))
        ops = [{"dest": str(self.root / rel), "src": str(stage / "files" / rel)} for rel in info["need"]]
        if any(not Path(o["src"]).is_file() for o in ops):
            (stage / "ready.json").unlink(missing_ok=True)
            self._set(state="available", ready=False, error="")
            raise UpdateError("Tệp đã tải bị thiếu — bấm Tải bản mới để tải lại")
        ops += [{"dest": str(self.root / rel), "src": ""} for rel in info["remove"]]
        upd = self.root / UPDATE_DIR
        new_release = stage / RELEASE_FILE
        new_release.write_text(json.dumps({"version": m["version"], "files": {r: v[0] for r, v in m["files"].items()}},
                                          ensure_ascii=False), "utf-8")
        ok_file = upd / f"boot-ok-{m['version']}"
        ok_file.unlink(missing_ok=True)
        (upd / "rolled-back.txt").unlink(missing_ok=True)
        pending = {"from": self.version, "to": m["version"], "pid": os.getpid(), "ops": ops,
                   "release": str(new_release), "ok_file": str(ok_file), "at": time.time()}
        (upd / "pending.json").write_text(json.dumps(pending, ensure_ascii=False), "utf-8")
        if spawn:
            self._spawn_applier()
        self._set(state="restarting")
        self.emit("server_restarting", {"reason": "update", "version": m["version"]})
        if close:
            close()
        return self.state()

    def _spawn_applier(self) -> None:
        script = self.root / UPDATE_DIR / "apply.ps1"
        script.write_text(APPLY_PS1, "utf-8-sig")
        exe = str(self.root / Path(sys.executable).name)
        # KHÔNG dùng DETACHED_PROCESS: PowerShell không có console sẽ thoát ngay mà không chạy script (lỗi 1.0.6–1.0.9).
        # CREATE_NO_WINDOW = có console ẩn → script chạy; tiến trình vẫn sống tiếp khi app thoát.
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                          "-File", str(script), "-Pending", str(self.root / UPDATE_DIR / "pending.json"),
                          "-Exe", exe, "-Seconds", str(WATCH_SECONDS)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                         | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200), close_fds=True)


def on_boot(root: Path | None = None, version: str = __version__, wait: float | None = None) -> dict | None:
    """Bản vừa cập nhật đã mở được: ghi boot-ok (tiến trình canh thôi canh), cập nhật số phiên bản trong Windows,
    dọn *.old-upd sau khi tiến trình canh kết thúc. Trả pending (để báo trên giao diện) hoặc None."""
    root = Path(root) if root else app_dir()
    upd = root / UPDATE_DIR
    pf = upd / "pending.json"
    try:
        pending = json.loads(pf.read_text("utf-8"))
    except (OSError, ValueError):
        _sweep_old(root)
        return None
    if pending.get("to") != version:  # đã bị trả về bản cũ (tiến trình canh) → bỏ
        pf.unlink(missing_ok=True)
        _sweep_old(root)
        return None
    Path(pending["ok_file"]).write_text("ok", "utf-8")
    set_display_version(version)

    def later():
        time.sleep(2 if wait is None else wait)  # tiến trình canh thấy boot-ok trong ≤ 0,5 giây rồi thoát
        _sweep_old(root)
        pf.unlink(missing_ok=True)
        Path(pending["ok_file"]).unlink(missing_ok=True)
        (upd / "release.prev.json").unlink(missing_ok=True)
        shutil.rmtree(upd / str(pending.get("to") or "_"), ignore_errors=True)  # tệp đã tải (đã chuyển vào chỗ)
    threading.Thread(target=later, daemon=True, name="update-cleanup").start()
    return pending


def rolled_back(root: Path | None = None) -> str:
    """Lần cập nhật trước bị trả về bản cũ (bản mới không mở được) → nội dung để báo, rồi xoá dấu."""
    f = (Path(root) if root else app_dir()) / UPDATE_DIR / "rolled-back.txt"
    try:
        text = f.read_text("utf-8-sig").strip()
        f.unlink()
        return text
    except OSError:
        return ""


def _sweep_old(root: Path) -> None:
    for p in root.rglob(f"*{OLD_SUFFIX}"):
        try:
            p.unlink()
        except OSError:
            pass  # còn bị khoá (tệp đang dùng của bản cũ) → lần mở sau dọn


def set_display_version(version: str) -> None:
    """Số phiên bản trong Windows → Apps & features (bộ cài Inno ghi ở HKCU khi cài cho 1 người dùng)."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APP_REG_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
    except OSError:
        pass


# tiến trình áp dụng (chạy NGOÀI app): chờ app cũ thoát → đổi tệp (bản cũ đổi tên *.old-upd, tệp còn khoá thì thử lại)
# → mở bản mới → chờ boot-ok N giây. Đổi tệp lỗi / bản mới không mở được → trả bản cũ, mở bản cũ, ghi rolled-back.txt.
APPLY_PS1 = r"""param([string]$Pending, [string]$Exe, [int]$Seconds = 150, [int]$WaitExit = 30)
$ErrorActionPreference = "Stop"
$upd = Split-Path -Parent $Pending
$root = Split-Path -Parent $upd
$log = Join-Path $upd "apply.log"
function Log($t) { Add-Content -LiteralPath $log -Value ((Get-Date -Format "HH:mm:ss") + " " + $t) -Encoding UTF8 }
Set-Content -LiteralPath $log -Value ((Get-Date -Format "yyyy-MM-dd HH:mm:ss") + " bắt đầu áp dụng") -Encoding UTF8
$p = Get-Content -Raw -Encoding UTF8 -LiteralPath $Pending | ConvertFrom-Json
Log ("cập nhật " + $p.from + " -> " + $p.to + " · " + @($p.ops).Count + " tệp · pid app cũ " + $p.pid)
$done = New-Object System.Collections.ArrayList
function Note($text) { Set-Content -LiteralPath (Join-Path $upd "rolled-back.txt") -Value $text -Encoding UTF8 }
function Launch { if ($Exe -and (Test-Path -LiteralPath $Exe)) { Start-Process -FilePath $Exe } }
function Undo {
  for ($i = $done.Count - 1; $i -ge 0; $i--) {
    $d = $done[$i][0]; $o = $done[$i][1]
    try {
      if (Test-Path -LiteralPath $d) { Remove-Item -LiteralPath $d -Force }
      if ($o -and (Test-Path -LiteralPath $o)) { Move-Item -LiteralPath $o -Destination $d -Force }
    } catch {}
  }
  $prev = Join-Path $upd "release.prev.json"
  if (Test-Path -LiteralPath $prev) { Copy-Item -LiteralPath $prev (Join-Path $root "release.json") -Force }
}
function Retry([scriptblock]$block) {
  for ($k = 0; $k -lt 40; $k++) { try { & $block; return } catch { Start-Sleep -Milliseconds 250 } }
  & $block
}
# 1) chờ app cũ thoát hẳn (tối đa $WaitExit giây) — quá giờ: dừng hẳn (còn giữ khoá tệp như base_library.zip)
$deadline = (Get-Date).AddSeconds($WaitExit)
while ((Get-Date) -lt $deadline -and (Get-Process -Id $p.pid -ErrorAction SilentlyContinue)) { Start-Sleep -Milliseconds 250 }
if (Get-Process -Id $p.pid -ErrorAction SilentlyContinue) {
  Log ("app cũ chưa thoát sau " + $WaitExit + " giây — dừng hẳn")
  Stop-Process -Id $p.pid -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 2
} else { Log "app cũ đã thoát" }
Start-Sleep -Milliseconds 500
# 2) đổi tệp
try {
  foreach ($op in @($p.ops)) {
    $dest = $op.dest; $old = $dest + ".old-upd"
    if (Test-Path -LiteralPath $dest) {
      if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
      Retry { Move-Item -LiteralPath $dest -Destination $old -Force }
      [void]$done.Add(@($dest, $old))
    } else { [void]$done.Add(@($dest, "")) }
    if ($op.src) {
      $dir = Split-Path -Parent $dest
      if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
      Move-Item -LiteralPath $op.src -Destination $dest -Force
    }
  }
  $rel = Join-Path $root "release.json"
  if (Test-Path -LiteralPath $rel) { Copy-Item -LiteralPath $rel (Join-Path $upd "release.prev.json") -Force }
  Copy-Item -LiteralPath $p.release $rel -Force
  Log "đã thay tệp"
} catch {
  Log ("LỖI thay tệp: " + $_.Exception.Message + " — trả bản cũ")
  Undo
  Note ("Không thay được tệp khi cập nhật lên " + $p.to + " (" + $_.Exception.Message + ") — vẫn dùng bản " + $p.from)
  Remove-Item -LiteralPath $Pending -Force
  Launch
  exit 1
}
# 3) mở bản mới, chờ bản mới báo "mở được"
Log "mở bản mới"
Launch
$deadline = (Get-Date).AddSeconds($Seconds)
while ((Get-Date) -lt $deadline) {
  if (Test-Path -LiteralPath $p.ok_file) { Log "bản mới đã mở được — xong"; exit 0 }
  Start-Sleep -Milliseconds 500
}
# 4) bản mới không mở được → trả bản cũ
Log ("bản mới không báo mở được sau " + $Seconds + " giây — trả bản cũ")
Get-Process | Where-Object { $_.Path -eq $Exe } | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Undo
Note ("Bản " + $p.to + " không mở được — đã trả về bản " + $p.from)
Remove-Item -LiteralPath $Pending -Force
Launch
exit 2
"""
