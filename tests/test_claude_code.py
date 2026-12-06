import json
import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import convert_claude_code

EXAMPLE = os.path.join(ROOT_DIR, "examples", "claude_code_example.jsonl")


def _messages():
    conv = convert_claude_code.parse_session(EXAMPLE)
    assert conv is not None
    return conv


def test_title_comes_from_custom_title_record():
    assert _messages()["title"] == "Fix the failing build"


def test_only_main_chain_user_and_assistant_messages_are_kept():
    conv = _messages()
    texts = [text for _, text, _, _ in conv["messages"]]
    assert "meta reminder that must not appear" not in " ".join(texts)
    assert "subagent work that must not appear" not in " ".join(texts)
    assert [role for role, _, _, _ in conv["messages"]] == [
        "user",
        "assistant",  # thinking + tool_use merged across records of msg-1
        "user",       # tool_result
        "assistant",  # msg-2 text
    ]


def test_assistant_records_sharing_message_id_are_merged():
    conv = _messages()
    assistant_first = conv["messages"][1][1]
    assert "Check the build log first." in assistant_first
    assert "used **Bash**" in assistant_first
    assert "make build" in assistant_first


def test_tool_result_is_rendered():
    conv = _messages()
    assert "error: missing header foo.h" in conv["messages"][2][1]


def test_models_come_from_each_message():
    conv = _messages()
    assert conv["model"] == "claude-sonnet-5-5"


def test_build_webui_records_session_metadata_and_tree():
    conv = _messages()
    out, _ = convert_claude_code.build_webui(conv, "user-1")
    assert out["userId"] == "user-1"
    assert out["claude_code"] == {
        "session_id": "sess-0001",
        "cwd": "/work/demo",
        "git_branch": "main",
        "project": os.path.basename(os.path.dirname(os.path.abspath(EXAMPLE))),
    }
    msgs = out["messages"]
    assert len(msgs) == 4
    # Parent/child links form a single chain ending at currentId.
    assert msgs[0]["parentId"] is None
    assert msgs[1]["parentId"] == msgs[0]["id"]
    assert out["history"]["currentId"] == msgs[-1]["id"]
    json.dumps(out)  # must be serialisable


def test_convert_file_writes_one_json_per_session(tmp_path):
    assert convert_claude_code.convert_file(EXAMPLE, "user-1", str(tmp_path)) is True
    files = os.listdir(tmp_path)
    assert len(files) == 1
    with open(os.path.join(tmp_path, files[0]), encoding="utf-8") as fh:
        data = json.load(fh)
    assert data["title"] == "Fix the failing build"
    assert data["claude_code"]["session_id"] == "sess-0001"


def test_same_session_id_in_two_transcripts_is_not_overwritten(tmp_path):
    first = tmp_path / "a" / "one.jsonl"
    second = tmp_path / "b" / "two.jsonl"
    for path in (first, second):
        path.parent.mkdir()
        path.write_text(open(EXAMPLE, encoding="utf-8").read(), encoding="utf-8")
    out = tmp_path / "out"
    assert convert_claude_code.convert_file(str(first), "u", str(out)) is True
    assert convert_claude_code.convert_file(str(second), "u", str(out)) is True
    assert len(os.listdir(out)) == 2


def test_session_with_only_sidechain_records_is_skipped(tmp_path):
    path = tmp_path / "sub.jsonl"
    path.write_text(
        json.dumps({
            "type": "assistant",
            "isSidechain": True,
            "message": {"id": "m", "role": "assistant", "content": [{"type": "text", "text": "x"}]},
        })
        + "\n",
        encoding="utf-8",
    )
    assert convert_claude_code.parse_session(str(path)) is None


def test_rerunning_conversion_gives_the_same_filename(tmp_path):
    # Re-running the import must reuse the same chat ID so create_sql.py
    # replaces the chat instead of adding a duplicate.
    src = tmp_path / "proj" / "sess.jsonl"
    src.parent.mkdir()
    src.write_text(open(EXAMPLE, encoding="utf-8").read(), encoding="utf-8")
    out = tmp_path / "out"
    convert_claude_code.convert_file(str(src), "u", str(out))
    first = sorted(os.listdir(out))
    convert_claude_code.convert_file(str(src), "u", str(out))
    assert sorted(os.listdir(out)) == first
    assert first[0].endswith(".json")
    chat_id = first[0][:-5].rsplit("_", 1)[-1]
    assert str(convert_claude_code.uuid.UUID(chat_id)) == chat_id


def test_local_agent_title_and_metadata_are_used(tmp_path):
    session = tmp_path / "agent-session"
    session.mkdir()
    transcript = session / "transcript.jsonl"
    transcript.write_text(
        json.dumps({
            "type": "user",
            "session_id": "agent-1",
            "timestamp": "2026-01-01T00:00:00Z",
            "message": {"role": "user", "content": "hello from the desktop agent"},
        })
        + "\n"
        + json.dumps({
            "type": "assistant",
            "session_id": "agent-1",
            "timestamp": "2026-01-01T00:00:01Z",
            "message": {"id": "m1", "role": "assistant", "model": "claude-test",
                        "content": [{"type": "text", "text": "hi"}]},
        })
        + "\n",
        encoding="utf-8",
    )
    (tmp_path / "agent-meta.json").write_text(json.dumps({
        "sessionId": "agent-1",
        "title": "Desktop agent title",
        "model": "claude-test",
        "cwd": "/work/x",
        "createdAt": 1767225600000,
        "systemPrompt": "SECRET PROMPT",
        "emailAddress": "someone@example.invalid",
    }), encoding="utf-8")

    index = convert_claude_code.find_metadata([str(tmp_path)])
    assert "systemPrompt" not in index["agent-1"]
    assert "emailAddress" not in index["agent-1"]

    out = tmp_path / "out"
    assert convert_claude_code.convert_file(str(transcript), "u", str(out), index) is True
    (name,) = os.listdir(out)
    with open(os.path.join(out, name), encoding="utf-8") as fh:
        data = json.load(fh)
    assert data["title"] == "Desktop agent title"
    assert data["claude_code"]["cwd"] == "/work/x"
    assert "SECRET PROMPT" not in json.dumps(data)
