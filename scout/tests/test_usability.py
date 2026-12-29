"""Usability checks on the page itself: the app switcher, and messages that name a button name one on the page."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scout  # noqa: E402
import scout_app  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"
HTML = (WEB / "scout.html").read_text("utf-8")


def test_app_switcher_links_the_other_apps():
    nav = re.search(r'<nav class="apps".*?</nav>', HTML, re.S).group(0)
    assert "127.0.0.1:8766/" in nav and "127.0.0.1:8768/" in nav and '<a class="on">Scout</a>' in nav


def test_key_messages_name_the_real_button():
    assert ">YouTube key</button>" in HTML
    for mod in (scout, scout_app):
        src = Path(mod.__file__).read_text("utf-8")
        assert "(Settings)" not in src and "the YouTube key button" in src


def test_no_duplicate_ids():
    ids = re.findall(r'\bid="([^"]+)"', HTML)
    assert len(ids) == len(set(ids))
