"""The relay's host list and the phone build's relay setting."""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_hosts_are_exactly_the_ones_the_app_fetches():
    source = (ROOT / "app" / "sources.py").read_text()
    source = re.sub(r'"referer": "[^"]*"', "", source)  # sent as a header, never fetched
    used = set(re.findall(r"https://([a-z0-9.-]+)", source))
    used |= set(re.findall(r'"([a-z0-9.-]+)"', re.search(r"YAHOO_HOSTS = \[(.*?)\]", source)[1]))
    used.discard("api.twelvedata.com")  # needs the server owner's key
    listed = re.findall(r"'([^']+)'", (ROOT / "relay" / "hosts.mjs").read_text().split("[", 1)[1])
    assert sorted(listed) == sorted(used)


def test_build_relay_setting(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("web_build", ROOT / "web" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    monkeypatch.setattr(build, "DIST", tmp_path)
    for bad in ("https://relay.example", "ws://relay.example", "ws://localhost.evil.example", "wss://a'b", "wss://a;b",
                "wss://relay.example/\n"):
        monkeypatch.setenv("FD_RELAY_URL", bad)
        with pytest.raises(SystemExit):
            build.relay_url()
    monkeypatch.setenv("FD_RELAY_URL", "wss://relay.example:8443/r")
    url = build.relay_url()
    assert url == "wss://relay.example:8443/r/"

    page = (ROOT / "web" / "index.html").read_text()
    (tmp_path / "index.html").write_text(page)
    build.relay(url)
    assert "connect-src 'self' wss://relay.example:8443;" in (tmp_path / "index.html").read_text()
    assert (tmp_path / "relay.js").read_text() == f'export const RELAY = "{url}";\n'
    assert "'./hosts.mjs'" in (tmp_path / "net.js").read_text()
    assert (tmp_path / "net" / "libcurl.wasm").exists() and (tmp_path / "hosts.mjs").exists()

    build.relay("")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["index.html", "relay.js"]
    assert (tmp_path / "relay.js").read_text() == 'export const RELAY = "";\n'
