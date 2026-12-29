"""Audit checks: a damaged scout.json or scan file never stops the app; saves are whole and leave no temp files."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scout  # noqa: E402


def test_damaged_files_are_skipped(tmp_path):
    d = tmp_path / scout.SCOUT_DIR
    d.mkdir()
    (d / "scout.json").write_text('{"settings": [], "quota": 5, "ideas": {}}', encoding="utf-8")
    st = scout.Store(tmp_path)
    assert st.d["settings"]["query"] == "deadlock" and st.quota() == 0 and st.d["ideas"] == []
    (d / "scan-20260101-000000-a.json").write_text("[1, 2]", encoding="utf-8")
    (d / "scan-20260101-000001-b.json").write_text('{"videos": 5}', encoding="utf-8")
    (d / "scan-20260101-000002-c.json").write_text("{half", encoding="utf-8")
    name = st.save_scan({"query": "deadlock", "at": "now", "videos": [{"id": "x"}]})
    assert [s["file"] for s in st.scans()] == [name]
    st.set_idea({"id": "x", "title": "t"}, True)
    assert json.loads((d / "scout.json").read_text(encoding="utf-8"))["ideas"][0]["id"] == "x"
    assert not list(d.glob("*.tmp"))
    (d / "scout.json").write_text("[]", encoding="utf-8")
    assert scout.Store(tmp_path).d["ideas"] == []
