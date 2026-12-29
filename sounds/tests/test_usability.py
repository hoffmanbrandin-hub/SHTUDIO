"""Usability checks on the page itself: the app switcher, the shortcut list matches the keys the page handles, and
every message that names a button names one that is really on the page."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sounds  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"
HTML = (WEB / "sounds.html").read_text("utf-8")
JS = (WEB / "sounds.js").read_text("utf-8")


def test_app_switcher_links_the_other_apps():
    nav = re.search(r'<nav class="apps".*?</nav>', HTML, re.S).group(0)
    assert "127.0.0.1:8766/" in nav and "127.0.0.1:8769/" in nav and '<a class="on">Sounds</a>' in nav


def test_shortcut_list_matches_the_keys_handled():
    keys = re.search(r'<p class="hint keys">(.*?)</p>', HTML, re.S).group(1)
    for k in ("↑ ↓", "Space", "F favourite", "T tag", "Ctrl+E", "/ search"):
        assert k in keys, k
    for handled in ('e.key === "/"', 'e.key === " "', 'e.key === "f"', 'e.key === "t"', 'e.key === "e" && (e.ctrlKey'):
        assert handled in JS, handled


def test_key_message_names_a_real_button():
    src = (Path(sounds.__file__)).read_text("utf-8")
    assert "Freesound ▸ Change key" in src and ">Change key</button>" in HTML


def test_no_hidden_inline_styles_or_duplicate_ids():
    ids = re.findall(r'\bid="([^"]+)"', HTML)
    assert len(ids) == len(set(ids))
    assert "style=" not in HTML and 'style=\\"' not in JS
