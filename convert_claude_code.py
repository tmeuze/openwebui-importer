#!/usr/bin/env python3
"""Convert Claude Code session transcripts to open-webui JSON.

Claude Code writes one JSONL file per session under ~/.claude/projects/<project>/.
Each line is a record; only ``user`` and ``assistant`` records carry the
conversation. Everything else (titles, hooks, attachments, snapshots, queue
events) is metadata and is skipped, except that a ``custom-title`` record
supplies the chat title.

Records flagged ``isSidechain`` (subagent work) and ``isMeta`` are skipped.
Claude Code writes one record per content block of an assistant response, all
sharing the same ``message.id``; those are merged back into one message.

Tool calls and results, thinking, and text are rendered by the same helpers
the Claude.ai converter uses (see convert_claude.py).
"""

import argparse
import glob
import json
import os
import time
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

from convert_claude import (
    _content_to_text,
    extract_last_sentence,
    parse_timestamp,
    sanitize_text,
    slugify,
)

SUBDIR = "claude-code"
TITLE_FALLBACK_CHARS = 60


def _iter_records(path: str) -> Iterable[dict]:
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict):
                yield record


def _user_text(content: Any) -> str:
    if isinstance(content, str):
        return sanitize_text(content)
    if isinstance(content, list):
        return _content_to_text(content)
    return ""


def _is_tool_result_only(content: Any) -> bool:
    return (
        isinstance(content, list)
        and bool(content)
        and all(isinstance(p, dict) and p.get("type") == "tool_result" for p in content)
    )


def _attach_tool_results(entry: dict, content: list) -> None:
    """Add a user record's tool_result parts to an assistant entry, in order."""
    if not entry["parts"]:
        # The assistant turn was plain text; keep that text as a part first.
        entry["parts"] = [{"type": "text", "text": entry["text"]}] if entry["text"] else []
    entry["parts"].extend(content)


def parse_session(path: str, meta: Optional[dict] = None) -> Optional[dict]:
    """Return one conversation dict, or None if the session has no messages.

    ``meta`` is the session's metadata record from a Claude Desktop local agent
    session (title, model, cwd), when one was found for this transcript.
    """
    custom_title = ""
    session_id = ""
    cwd = ""
    git_branch = ""
    # Ordered list of messages. Assistant entries are keyed by message.id so the
    # several records of one response collapse into one message.
    messages: List[dict] = []
    assistant_by_id: Dict[str, dict] = {}

    for record in _iter_records(path):
        rtype = record.get("type")
        if rtype == "custom-title":
            title = record.get("customTitle")
            if isinstance(title, str) and title.strip():
                custom_title = title.strip()
            continue
        if rtype not in ("user", "assistant"):
            continue
        if record.get("isSidechain") or record.get("isMeta"):
            continue

        session_id = session_id or record.get("sessionId") or record.get("session_id") or ""
        cwd = cwd or record.get("cwd") or ""
        git_branch = git_branch or record.get("gitBranch") or ""
        ts = parse_timestamp(record.get("timestamp"), 0.0)
        message = record.get("message") or {}
        content = message.get("content")

        if rtype == "assistant":
            msg_id = message.get("id") or record.get("uuid") or ""
            model = message.get("model") or ""
            if msg_id and msg_id in assistant_by_id:
                assistant_by_id[msg_id]["parts"].extend(content if isinstance(content, list) else [])
                continue
            entry = {
                "role": "assistant",
                "parts": list(content) if isinstance(content, list) else [],
                "text": sanitize_text(content) if isinstance(content, str) else "",
                "ts": ts,
                "model": model,
            }
            if msg_id:
                assistant_by_id[msg_id] = entry
            messages.append(entry)
        else:
            # Claude Code records a tool's output as a user record. It is not
            # something the user said, so it goes into the assistant turn that
            # called the tool, as a collapsed block, instead of a user message.
            if _is_tool_result_only(content) and messages and messages[-1]["role"] == "assistant":
                _attach_tool_results(messages[-1], content)
                continue
            text = _user_text(content)
            if not text:
                continue
            messages.append({"role": "user", "parts": None, "text": text, "ts": ts, "model": ""})

    rendered: List[Tuple[str, str, float, str]] = []
    for entry in messages:
        if entry["role"] == "assistant":
            text = _content_to_text(entry["parts"]) if entry["parts"] else entry["text"]
        else:
            text = entry["text"]
        if not text:
            continue
        rendered.append((entry["role"], text, entry["ts"], entry["model"]))

    if not rendered:
        return None

    first_user = next((text for role, text, _, _ in rendered if role == "user"), "")
    meta_title = (meta or {}).get("title") or ""
    if custom_title:
        title = custom_title
    elif meta_title:
        title = meta_title.strip()
    elif first_user:
        title = first_user.splitlines()[0][:TITLE_FALLBACK_CHARS]
    else:
        title = os.path.splitext(os.path.basename(path))[0]

    session_model = next((model for _, _, _, model in rendered if model), "") or (meta or {}).get("model", "")
    cwd = cwd or (meta or {}).get("cwd", "")
    return {
        "title": title,
        "session_id": session_id,
        "cwd": cwd,
        "git_branch": git_branch,
        "project": os.path.basename(os.path.dirname(os.path.abspath(path))),
        "source": "local-agent" if meta else "claude-code",
        "model": session_model,
        "timestamp": rendered[0][2] or time.time(),
        "messages": rendered,
    }


def build_webui(conversation: dict, user_id: str) -> Tuple[Dict[str, Any], str]:
    """Build an open-webui chat object. Each assistant message keeps its own model."""
    conv_uuid = str(uuid.uuid4())
    session_model = conversation["model"] or "claude-code"
    messages_map: Dict[str, Any] = {}
    messages_list: List[Dict[str, Any]] = []
    prev_id: Optional[str] = None
    for role, content, ts, model in conversation["messages"]:
        msg_id = str(uuid.uuid4())
        clean = sanitize_text(content)
        model_id = model or session_model
        msg: Dict[str, Any] = {
            "id": msg_id,
            "parentId": prev_id,
            "childrenIds": [],
            "role": role,
            "content": clean,
            "timestamp": int(ts),
        }
        if role == "user":
            msg["models"] = [model_id]
        else:
            msg.update(
                {
                    "model": model_id,
                    "modelName": model_id,
                    "modelIdx": 0,
                    "userContext": None,
                    "lastSentence": extract_last_sentence(clean),
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    "done": True,
                }
            )
        if prev_id:
            messages_map[prev_id]["childrenIds"].append(msg_id)
        messages_map[msg_id] = msg
        messages_list.append(msg)
        prev_id = msg_id

    webui: Dict[str, Any] = {
        "id": "",
        "title": conversation["title"],
        "models": [session_model],
        "params": {},
        "history": {"messages": messages_map, "currentId": prev_id},
        "messages": messages_list,
        "tags": [],
        "timestamp": int(conversation["timestamp"] * 1000),
        "files": [],
        # Where the session ran. Kept so the working directory and branch can be
        # recovered from the chat (for example to re-run commands in Open Terminal).
        "claude_code": {
            "session_id": conversation["session_id"],
            "project": conversation["project"],
            "cwd": conversation["cwd"],
            "git_branch": conversation["git_branch"],
        },
    }
    if user_id:
        webui["userId"] = user_id
    return webui, conv_uuid


def _first_session_id(path: str) -> str:
    for record in _iter_records(path):
        sid = record.get("sessionId") or record.get("session_id")
        if sid:
            return str(sid)
    return ""


def find_metadata(paths: Iterable[str]) -> Dict[str, dict]:
    """Index Claude Desktop local agent session metadata by sessionId.

    Only the fields the chat needs are kept. The metadata also holds the system
    prompt, account name and email, which are not part of the conversation.
    """
    index: Dict[str, dict] = {}
    for path in paths:
        if not os.path.isdir(path):
            continue
        for found in glob.glob(os.path.join(path, "**", "*.json"), recursive=True):
            try:
                with open(found, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and isinstance(data.get("sessionId"), str):
                index[data["sessionId"]] = {
                    "title": data.get("title") or "",
                    "model": data.get("model") or "",
                    "cwd": data.get("cwd") or "",
                    "createdAt": data.get("createdAt"),
                }
    return index


def find_session_files(paths: Iterable[str]) -> List[str]:
    found: List[str] = []
    for path in paths:
        if os.path.isdir(path):
            found.extend(glob.glob(os.path.join(path, "**", "*.jsonl"), recursive=True))
        else:
            found.append(path)
    return sorted(set(found))


def stable_chat_id(path: str, session_id: str) -> str:
    """A UUID that is the same every time the same transcript is converted.

    create_sql.py uses a UUID at the end of the filename as the chat's database
    ID, and deletes any existing row with that ID before inserting. Deriving it
    from the project folder, file name and session ID means re-running the
    import replaces chats instead of duplicating them. The session ID is part
    of the key because resumed sessions share a transcript file name.
    """
    project = os.path.basename(os.path.dirname(os.path.abspath(path)))
    key = f"claude-code:{project}/{os.path.basename(path)}:{session_id}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, key))


def convert_file(path: str, user_id: str, outdir: str, metadata: Optional[Dict[str, dict]] = None) -> bool:
    session_meta = None
    try:
        session_id_hint = _first_session_id(path)
    except OSError:
        session_id_hint = ""
    if metadata and session_id_hint:
        session_meta = metadata.get(session_id_hint)
    conversation = parse_session(path, session_meta)
    if conversation is None:
        return False
    os.makedirs(outdir, exist_ok=True)
    out, conv_uuid = build_webui(conversation, user_id)
    chat_id = stable_chat_id(path, conversation["session_id"])
    fname = f"{slugify(conversation['title'])}_{chat_id}.json"
    with open(os.path.join(outdir, fname), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    return True


def run_cli() -> None:
    parser = argparse.ArgumentParser(description="Convert Claude Code sessions to open-webui JSON")
    parser.add_argument(
        "paths",
        nargs="+",
        help="Session .jsonl files, or directories (e.g. ~/.claude/projects) searched recursively",
    )
    parser.add_argument("--userid", required=True, help="User ID for output files")
    parser.add_argument("--output-dir", default="output", help="Directory for output JSON files")
    args = parser.parse_args()
    outdir = os.path.join(args.output_dir, SUBDIR)
    metadata = find_metadata(args.paths)
    converted = skipped = failed = 0
    for path in find_session_files(args.paths):
        try:
            if convert_file(path, args.userid, outdir, metadata):
                converted += 1
            else:
                skipped += 1
        except Exception as exc:
            failed += 1
            print(f"Failed to convert {path}: {exc}")
    print(f"converted={converted} skipped_empty={skipped} failed={failed}")


if __name__ == "__main__":
    run_cli()
