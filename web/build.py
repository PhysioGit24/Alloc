"""Collects Pyodide, wheels, the app and a demo database into web/dist, which any static server can serve."""
import hashlib
import json
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "314.0.8"
CDN = f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/"
WEB = Path(__file__).resolve().parent
ROOT, DIST = WEB.parent, WEB / "dist"
CORE = {  # sha256 of this VERSION's files; change them together. Packages are checked against the pinned lock file.
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
}
PACKAGES = ["fastapi", "jinja2", "cryptography", "tzdata"]  # plus whatever the lock file says they need
EXTRA = ["python-multipart", "itsdangerous"]  # not bundled with Pyodide; versions and hashes from requirements.txt


def get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def save(name: str, url: str, sha256: str | None = None) -> None:
    path = DIST / name
    data = path.read_bytes() if path.exists() else get(url)
    if sha256 and hashlib.sha256(data).hexdigest() != sha256:
        sys.exit(f"{name}: wrong checksum")
    path.write_bytes(data)


def compiled_zip(name: str, sources: list) -> None:
    """A zip of the given archives' files with every .py swapped for its .pyc, so the phone doesn't compile.
    Compiled by CPython 3.14 in Docker; any 3.14 patch release writes what Pyodide's 3.14 reads."""
    with tempfile.TemporaryDirectory() as tmp:
        for source in sources:
            with zipfile.ZipFile(source) as z:
                z.extractall(tmp)
        # pinned by the multi-arch index digest
        subprocess.run(["docker", "run", "--rm", "--network=none", "-u", f"{os.getuid()}:{os.getgid()}", "-v", f"{tmp}:/w",
                        "python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0", "python", "-I", "-m", "compileall", "-q", "-b",
                        "--invalidation-mode", "unchecked-hash", "/w"], check=True)
        with zipfile.ZipFile(DIST / name, "w", zipfile.ZIP_DEFLATED) as z:
            for path in sorted(Path(tmp).rglob("*")):
                if path.is_file() and not (path.suffix == ".py" and path.with_suffix(".pyc").exists()):
                    z.write(path, path.relative_to(tmp))


def relay_url() -> str:
    """FD_RELAY_URL, checked: it ends up in a script and in the page's security policy. "" when unset."""
    url = os.environ.get("FD_RELAY_URL", "")
    if url and not re.fullmatch(r"(wss://[A-Za-z0-9.-]+|ws://localhost)(:\d+)?(/[A-Za-z0-9._~/-]*)?", url):
        sys.exit("FD_RELAY_URL must be a wss:// address (ws://localhost for tests)")
    return url.rstrip("/") + "/" if url else ""  # the relay protocol needs the slash


def relay(url: str) -> None:
    """dist/relay.js always; the files that reach the relay only when one is set."""
    (DIST / "relay.js").write_text(f"export const RELAY = {json.dumps(url)};\n")
    for name in ("net.js", "hosts.mjs", "net"):  # left by an earlier build with a relay
        path = DIST / name
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    if not url:
        return
    (DIST / "net.js").write_text((WEB / "net.js").read_text().replace("'../relay/hosts.mjs'", "'./hosts.mjs'"))
    shutil.copy(ROOT / "relay" / "hosts.mjs", DIST / "hosts.mjs")
    shutil.copytree(WEB / "net", DIST / "net")
    page = DIST / "index.html"
    origin = "/".join(url.split("/")[:3])
    page.write_text(page.read_text().replace("connect-src 'self'", f"connect-src 'self' {origin}"))


def service_worker() -> None:
    """sw.js with the list of files to keep on the phone and a version that changes when any of them does."""
    source = (WEB / "sw.js").read_text()
    digest, files = hashlib.sha256(source.encode()), []
    for path in sorted(DIST.rglob("*")):
        name = path.relative_to(DIST).as_posix()
        if path.is_file() and path.suffix != ".whl" and name not in ("sw.js", "python_stdlib.zip"):  # build inputs
            digest.update(f"{name}\0".encode() + hashlib.sha256(path.read_bytes()).digest())
            files.append(name)
    header = f"const VERSION = '{digest.hexdigest()[:16]}';\nconst FILES = {json.dumps(files)};\n"
    (DIST / "sw.js").write_text(header + source)


def main() -> None:
    url = relay_url()  # a bad one stops the build before the downloads
    DIST.mkdir(exist_ok=True)
    for name, sha256 in CORE.items():
        save(name, CDN + name, sha256)

    compiled_zip("stdlib.zip", [DIST / "python_stdlib.zip"])

    lock = json.loads((DIST / "pyodide-lock.json").read_text())["packages"]
    todo, done = list(PACKAGES), set()
    while todo:
        key = todo.pop().lower().replace("_", "-")
        if key not in done:
            done.add(key)
            save(lock[key]["file_name"], CDN + lock[key]["file_name"], lock[key]["sha256"])
            todo += lock[key]["depends"]

    requirements = (ROOT / "requirements.txt").read_text()
    wheels = []
    for name in EXTRA:
        version = requirements.split(f"\n{name}==")[1].split()[0]
        files = json.loads(get(f"https://pypi.org/pypi/{name}/{version}/json"))["urls"]
        wheel = next(f for f in files if f["filename"].endswith("-none-any.whl"))
        if wheel["digests"]["sha256"] not in requirements:
            sys.exit(f"{name}: wheel is not the one pinned in requirements.txt")
        save(wheel["filename"], wheel["url"], wheel["digests"]["sha256"])
        wheels.append(wheel["filename"])
    compiled_zip("site.zip", [DIST / lock[key]["file_name"] for key in sorted(done)] + [DIST / w for w in wheels])

    sources = io.BytesIO()
    with zipfile.ZipFile(sources, "w") as z:
        for path in sorted((ROOT / "app").rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                z.write(path, path.relative_to(ROOT))
    compiled_zip("app.zip", [sources])

    for name in ("index.html", "index.css", "router.js", "worker.js", "store.js", "boot.py",
                 "unlock.html", "unlock.css", "unlock.js", "keys.js", "words.js",
                 "compat.js", "update.html", "manifest.webmanifest", "icon-192.png", "icon-512.png"):
        shutil.copy(WEB / name, DIST / name)
    shutil.copytree(ROOT / "app" / "static", DIST / "static", dirs_exist_ok=True)  # CSS, JS, fonts at /static/
    relay(url)
    service_worker()
    print(f"built {DIST}")


if __name__ == "__main__":
    main()
