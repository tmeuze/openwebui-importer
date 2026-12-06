import json
import os
import subprocess
import sys
import zipfile

ROOT_DIR = os.path.dirname(os.path.dirname(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import convert_claude_export as cce  # noqa: E402

BUNDLER = os.path.join(ROOT_DIR, "scripts", "make_upload_bundle.py")
NOW = 1767225600.0  # 2026-01-01T00:00:00Z
# Placeholder IDs only. Real export and account identifiers must never go in fixtures.
USER = "11111111-1111-4111-8111-111111111111"
PROJECT = "22222222-2222-4222-8222-222222222222"
STARTER = "33333333-3333-4333-8333-333333333333"
EMPTY_PROJECT = "44444444-4444-4444-8444-444444444444"
ACCOUNT = "55555555-5555-4555-8555-555555555555"

CONVERSATIONS = [{
    "uuid": "66666666-6666-4666-8666-666666666666",
    "name": "Sample chat",
    "created_at": "2026-01-01T00:00:00+00:00",
    "updated_at": "2026-01-01T00:00:00+00:00",
    "chat_messages": [
        {"uuid": "m1", "sender": "human", "text": "hi there", "created_at": "2026-01-01T00:00:01+00:00",
         "content": [{"type": "text", "text": "hi there"}]},
        {"uuid": "m2", "sender": "assistant", "text": "hello back", "created_at": "2026-01-01T00:00:02+00:00",
         "content": [{"type": "text", "text": "hello back"}]},
    ],
}]

DESIGN = [
    {"uuid": "77777777-7777-4777-8777-777777777777", "title": "Logo study",
     "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00",
     "messages": [
         {"uuid": "d1", "role": "user", "content": "make a logo", "created_at": "2026-01-01T00:00:01+00:00"},
         {"uuid": "d2", "role": "assistant", "content": "here is a logo", "created_at": "2026-01-01T00:00:02+00:00"},
     ]},
    {"uuid": "88888888-8888-4888-8888-888888888888", "title": "Empty", "messages": []},
]

PROJECTS = [
    {"uuid": PROJECT, "name": "Sample project", "is_starter_project": False, "is_private": True,
     "prompt_template": "Be brief.", "description": "", "docs": [],
     "created_at": "2026-05-07T00:00:00+00:00", "updated_at": "2026-05-07T00:00:00+00:00"},
    {"uuid": STARTER, "name": "Starter sample", "is_starter_project": True,
     "prompt_template": "", "description": "starter", "docs": [{"filename": "a.md", "content": "starter text"}],
     "created_at": "2026-04-13T00:00:00+00:00"},
    {"uuid": EMPTY_PROJECT, "name": "Empty sample", "is_starter_project": False,
     "prompt_template": "", "description": "", "docs": [], "created_at": "2026-05-27T00:00:00+00:00"},
]

MEMORIES = {
    "account_uuid": ACCOUNT,
    "conversations_memory": "Works on infrastructure.",
    "project_memories": {PROJECT: "The sample project is a pilot."},
    "memory_files": [{"path": "/areas/x.md", "content": "notes about x"}],
}


def _zip(path, members):
    with zipfile.ZipFile(path, "w") as zf:
        for name, body in members.items():
            zf.writestr(name, body if isinstance(body, str) else json.dumps(body))
    return str(path)


def _export_folder(tmp_path):
    folder = tmp_path / "export"
    folder.mkdir()
    _zip(folder / "conversations-000.zip", {"conversations.json": CONVERSATIONS})
    _zip(folder / "design_chats-000.zip", {
        "design_chats/a.json": DESIGN[0],
        "design_chats/b.json": DESIGN[1],
    })
    _zip(folder / "projects-000.zip", {f"projects/{i}.json": p for i, p in enumerate(PROJECTS)})
    _zip(folder / "memories-000.zip", {"memories/x.json": MEMORIES})
    # Metadata that is not converted: must be ignored, not treated as chats.
    _zip(folder / "frames-000.zip", {"artifacts/artifacts.json": {"artifacts": []}})
    _zip(folder / "light_metadata-000.zip", {"users.json": [], "login_history.json": []})
    return str(folder)


def _only_json(folder):
    files = [f for f in os.listdir(folder) if f.endswith(".json")]
    assert len(files) == 1, files
    with open(os.path.join(folder, files[0]), encoding="utf-8") as fh:
        return json.load(fh)


def test_each_kind_is_written_to_its_own_folder(tmp_path):
    out = tmp_path / "out"
    code = cce.main([_export_folder(tmp_path), "--userid", USER, "--output-dir", str(out)])
    assert code == 0
    assert sorted(os.listdir(out)) == ["claude", "claude-design", "claude-memories", "claude-projects"]

    chat = _only_json(out / "claude")
    assert chat["title"] == "Sample chat"
    assert chat["userId"] == USER

    # The empty design chat is skipped.
    design = _only_json(out / "claude-design")
    assert design["title"] == "Logo study"
    assert design["userId"] == USER

    # The starter project and the empty project are skipped.
    project = _only_json(out / "claude-projects")
    assert project["title"] == "Sample project"
    assert project["claude_project"]["uuid"] == PROJECT

    memory = _only_json(out / "claude-memories")
    assert memory["claude_memories"]["account_uuid"] == ACCOUNT
    assert memory["userId"] == USER


def test_two_zips_of_one_kind_is_refused(tmp_path):
    folder = tmp_path / "export"
    folder.mkdir()
    _zip(folder / "conversations-000.zip", {"conversations.json": CONVERSATIONS})
    _zip(folder / "conversations-old.zip", {"conversations.json": CONVERSATIONS})
    assert cce.main([str(folder), "--userid", USER, "--output-dir", str(tmp_path / "out")]) == 1
    assert not (tmp_path / "out").exists()


def test_folder_without_export_zips_reports_nothing_found(tmp_path, capsys):
    folder = tmp_path / "empty"
    folder.mkdir()
    assert cce.main([str(folder), "--userid", USER, "--output-dir", str(tmp_path / "out")]) == 1
    assert "No claude.ai export zips" in capsys.readouterr().out


def test_design_adapter_drops_chats_without_messages():
    converted = cce.design_to_conversations(DESIGN)
    assert [c["name"] for c in converted] == ["Logo study"]
    assert [m["role"] for m in converted[0]["chat_messages"]] == ["user", "assistant"]


def test_project_rules():
    assert cce.project_to_chat(PROJECTS[1], USER, NOW) is None  # starter
    assert cce.project_to_chat(PROJECTS[2], USER, NOW) is None  # empty
    fname, chat = cce.project_to_chat(PROJECTS[0], USER, NOW)
    assert fname.endswith(f"_{PROJECT}.json")
    assert "Be brief." in chat["messages"][0]["content"]


def test_memories_use_project_names_and_keep_files():
    result = cce.memories_to_chat(MEMORIES, {PROJECT: "Sample project"}, USER, NOW)
    assert result is not None
    _, chat = result
    text = chat["messages"][0]["content"]
    assert "### Project: Sample project" in text
    assert "notes about x" in text
    assert "Works on infrastructure." in text


def test_bundler_sets_user_id(tmp_path):
    chats = tmp_path / "chats"
    fname, chat = cce.project_to_chat(PROJECTS[0], "placeholder", NOW)
    cce._write(str(chats), fname, chat)
    bundles = tmp_path / "bundles"
    manifest = tmp_path / "uploaded.json"
    result = subprocess.run(
        [sys.executable, BUNDLER, str(chats), "--outdir", str(bundles), "--tags", "imported-claude-project",
         "--manifest", str(manifest), "--userid", USER],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    (bundle,) = [f for f in os.listdir(bundles) if f.endswith(".json")]
    with open(os.path.join(bundles, bundle), encoding="utf-8") as fh:
        entries = json.load(fh)
    assert entries[0]["chat"]["userId"] == USER
    assert entries[0]["meta"]["tags"] == ["imported-claude-project"]
