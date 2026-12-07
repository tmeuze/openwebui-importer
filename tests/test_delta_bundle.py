import json
import os
import subprocess
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(__file__))
SCRIPTS = os.path.join(ROOT_DIR, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import make_delta_bundle as mdb  # noqa: E402

BUNDLER = os.path.join(SCRIPTS, "make_upload_bundle.py")
# Placeholder IDs only.
CHAT = "66666666-6666-4666-8666-666666666666"
OTHER = "77777777-7777-4777-8777-777777777777"


def _chat(title, reply, msg_ids=("m1", "m2")):
    return {
        "title": title,
        "history": {"messages": {}, "currentId": None},
        "userId": "old-user",
        "messages": [
            {"id": msg_ids[0], "role": "user", "content": "question"},
            {"id": msg_ids[1], "role": "assistant", "content": reply},
        ],
    }


def _tree(root, chats):
    """Write a converter-style output root with a claude folder holding ``chats``."""
    folder = os.path.join(root, "claude")
    os.makedirs(folder, exist_ok=True)
    for cid, chat in chats.items():
        with open(os.path.join(folder, f"chat_{cid}.json"), "w", encoding="utf-8") as fh:
            json.dump(chat, fh)
    return str(root)


def _bundle_entries(outdir):
    entries = []
    for name in sorted(os.listdir(outdir)):
        if name.startswith("delta-") and name.endswith(".json"):
            with open(os.path.join(outdir, name), encoding="utf-8") as fh:
                entries.extend(json.load(fh))
    return entries


def _delete_tags(outdir):
    with open(os.path.join(outdir, "delete-before-import.txt"), encoding="utf-8") as fh:
        return [line for line in fh.read().splitlines() if line]


def test_unchanged_chat_is_skipped_even_when_message_ids_differ(tmp_path):
    old = _tree(tmp_path / "old", {CHAT: _chat("T", "same reply")})
    new = _tree(tmp_path / "new", {CHAT: _chat("T", "same reply", msg_ids=("x1", "x2"))})
    out = str(tmp_path / "out")
    assert mdb.main([old, new, "--outdir", out]) == 0
    assert _bundle_entries(out) == []
    assert _delete_tags(out) == []


def test_added_chat_is_bundled_with_its_source_tag(tmp_path):
    old = str(tmp_path / "old")
    os.makedirs(old)
    new = _tree(tmp_path / "new", {CHAT: _chat("T", "reply")})
    out = str(tmp_path / "out")
    assert mdb.main([old, new, "--outdir", out]) == 0
    (entry,) = _bundle_entries(out)
    assert entry["meta"]["tags"] == ["imported-claude", f"claude-src:{CHAT}"]
    assert entry["chat"]["title"] == "T"
    assert _delete_tags(out) == []


def test_changed_chat_is_bundled_and_its_old_copy_listed_for_deletion(tmp_path):
    old = _tree(tmp_path / "old", {CHAT: _chat("T", "first reply")})
    new = _tree(tmp_path / "new", {CHAT: _chat("T", "first reply and a follow-up")})
    out = str(tmp_path / "out")
    assert mdb.main([old, new, "--outdir", out]) == 0
    (entry,) = _bundle_entries(out)
    assert "follow-up" in entry["chat"]["messages"][1]["content"]
    assert _delete_tags(out) == [f"claude-src:{CHAT}"]


def test_removed_chat_is_reported_and_not_imported_or_deleted(tmp_path, capsys):
    old = _tree(tmp_path / "old", {CHAT: _chat("T", "reply"), OTHER: _chat("U", "other")})
    new = _tree(tmp_path / "new", {OTHER: _chat("U", "other")})
    out = str(tmp_path / "out")
    assert mdb.main([old, new, "--outdir", out]) == 0
    assert [e["chat"]["title"] for e in _bundle_entries(out)] == []
    assert _delete_tags(out) == []
    assert f"removed (not imported or deleted): {CHAT}" in capsys.readouterr().out


def test_userid_is_applied_to_delta_chats(tmp_path):
    old = str(tmp_path / "old")
    os.makedirs(old)
    new = _tree(tmp_path / "new", {CHAT: _chat("T", "reply")})
    out = str(tmp_path / "out")
    assert mdb.main([old, new, "--outdir", out, "--userid", "new-user"]) == 0
    (entry,) = _bundle_entries(out)
    assert entry["chat"]["userId"] == "new-user"


def test_bundler_source_tags_flag_adds_the_tag(tmp_path):
    chats = tmp_path / "chats"
    chats.mkdir()
    with open(chats / f"chat_{CHAT}.json", "w", encoding="utf-8") as fh:
        json.dump(_chat("T", "reply"), fh)

    def run(outdir, manifest, extra):
        result = subprocess.run(
            [sys.executable, BUNDLER, str(chats), "--outdir", str(outdir), "--tags", "imported-claude",
             "--manifest", str(manifest), *extra],
            capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr
        (bundle,) = [f for f in os.listdir(outdir) if f.endswith(".json")]
        with open(os.path.join(outdir, bundle), encoding="utf-8") as fh:
            return json.load(fh)[0]["meta"]["tags"]

    assert run(tmp_path / "a", tmp_path / "ma.json", ["--source-tags"]) == ["imported-claude", f"claude-src:{CHAT}"]
    assert run(tmp_path / "b", tmp_path / "mb.json", []) == ["imported-claude"]
