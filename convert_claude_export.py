#!/usr/bin/env python3
"""Convert a claude.ai data export to Open WebUI chat JSON.

Point this at the folder that holds the export zips: the files saved by
scripts/download_export_from_manifest.py, or the zips saved from the browser.
Each zip is recognised by what it contains, not by its name, and each kind of
content is written to its own folder:

  conversations  -> <output>/claude           one chat per conversation (convert_claude.py rules)
  design_chats   -> <output>/claude-design    one chat per design chat (empty ones skipped)
  projects       -> <output>/claude-projects  one chat per project with a description,
                                              instructions or documents; the built-in
                                              starter project and empty projects are skipped
  memories       -> <output>/claude-memories  one chat with the memory summary, the
                                              project memories and the memory files

The export's other files (users, login history, artifact metadata) are not chats
and are not converted. Bundle each folder for upload with
scripts/make_upload_bundle.py (see docs/README.md).

Two zips of the same kind are an error, so an old export cannot be mixed in by
accident.
"""

import argparse
import glob
import json
import os
import sys
import tempfile
import time
import uuid
import zipfile
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from convert_claude import convert_file, slugify

KINDS = {
    "conversations": "claude",
    "design_chats": "claude-design",
    "projects": "claude-projects",
    "memories": "claude-memories",
}
ORDER = ("conversations", "design_chats", "projects", "memories")


def _kind_of(names: List[str]) -> Optional[str]:
    if "conversations.json" in names:
        return "conversations"
    for kind, prefix in (("design_chats", "design_chats/"), ("projects", "projects/"), ("memories", "memories/")):
        if any(n.startswith(prefix) and n.endswith(".json") for n in names):
            return kind
    return None


def find_export_zips(folder: str) -> Dict[str, str]:
    """Map each kind of content to the one zip that holds it."""
    found: Dict[str, str] = {}
    for path in sorted(glob.glob(os.path.join(folder, "*.zip"))):
        with zipfile.ZipFile(path) as zf:
            kind = _kind_of(zf.namelist())
        if kind is None:
            continue
        if kind in found:
            raise ValueError(
                f"two {kind} zips in {folder}: {found[kind]} and {path}. Keep only the one you want."
            )
        found[kind] = path
    return found


def _read_json_members(zf: zipfile.ZipFile, prefix: str) -> List[object]:
    out = []
    for name in sorted(zf.namelist()):
        if name.startswith(prefix) and name.endswith(".json"):
            out.append(json.loads(zf.read(name)))
    return out


def _epoch(value: Optional[str], default: float) -> float:
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return default


def _write(outdir: str, fname: str, chat: dict) -> None:
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, fname), "w", encoding="utf-8") as fh:
        json.dump(chat, fh, ensure_ascii=False, indent=2)


def _count_json(outdir: str) -> int:
    return len(glob.glob(os.path.join(outdir, "*.json")))


def design_to_conversations(design: List[dict]) -> List[dict]:
    """Reshape design chats into the claude.ai conversation shape convert_claude reads.

    Design chats hold their messages as {role, content, created_at, uuid}. Messages
    without text are dropped, and chats left with no messages are dropped too.
    """
    out = []
    for d in design:
        messages = []
        for m in d.get("messages") or []:
            c = m.get("content")
            if isinstance(c, str):
                text = c
            elif c is None:
                text = ""
            else:
                text = json.dumps(c, ensure_ascii=False)
            if not text.strip():
                continue
            content = c if isinstance(c, list) else [{"type": "text", "text": text}]
            messages.append({
                "uuid": m.get("uuid"),
                "role": m.get("role"),
                "created_at": m.get("created_at"),
                "text": text,
                "content": content,
            })
        if messages:
            out.append({
                "uuid": d.get("uuid"),
                "name": d.get("title") or "Design chat",
                "created_at": d.get("created_at"),
                "updated_at": d.get("updated_at"),
                "chat_messages": messages,
            })
    return out


def _single_message_chat(title: str, text: str, ts: float, user_id: str, model: str, key: str, extra: dict) -> dict:
    """One chat holding one user message. Project and memory text sits in that message."""
    msg_id = str(uuid.uuid4())
    message = {
        "id": msg_id,
        "parentId": None,
        "childrenIds": [],
        "role": "user",
        "content": text,
        "timestamp": int(ts),
        "models": [model],
    }
    return {
        "id": "",
        "title": title,
        "models": [model],
        "params": {},
        "history": {"messages": {msg_id: message}, "currentId": msg_id},
        "messages": [message],
        "tags": [],
        "timestamp": int(ts * 1000),
        "files": [],
        "userId": user_id,
        key: extra,
    }


def project_to_chat(p: dict, user_id: str, now: float) -> Optional[Tuple[str, dict]]:
    """Return (filename, chat) for one project, or None when it has nothing to import."""
    if p.get("is_starter_project"):
        return None
    name = (p.get("name") or "Untitled project").strip()
    parts = []
    if (p.get("description") or "").strip():
        parts.append(f"Description: {p['description'].strip()}")
    if (p.get("prompt_template") or "").strip():
        parts.append("## Project instructions\n\n" + p["prompt_template"].strip())
    for doc in p.get("docs") or []:
        body = (doc.get("content") or "").strip()
        if body:
            parts.append(f"## Document: {doc.get('filename') or 'untitled'}\n\n{body}")
    if not parts:
        return None
    text = f"Imported from a claude.ai project: {name}\n\n" + "\n\n".join(parts)
    chat = _single_message_chat(
        name, text, _epoch(p.get("created_at"), now), user_id, "claude-project", "claude_project",
        {
            "uuid": p.get("uuid"),
            "is_private": p.get("is_private"),
            "created_at": p.get("created_at"),
            "updated_at": p.get("updated_at"),
            "documents": len(p.get("docs") or []),
        },
    )
    project_uuid = (p.get("uuid") or str(uuid.uuid4())).lower()
    return f"{slugify(name)}_{project_uuid}.json", chat


def memories_to_chat(mem: dict, project_names: Dict[str, str], user_id: str, now: float) -> Optional[Tuple[str, dict]]:
    """Return (filename, chat) for the memories file, or None when it is empty."""
    parts = []
    summary = (mem.get("conversations_memory") or "").strip()
    if summary:
        parts.append("## Conversation memory\n\n" + summary)

    project_blocks = []
    for pid, body in (mem.get("project_memories") or {}).items():
        body = str(body or "").strip()
        if body:
            project_blocks.append(f"### Project: {project_names.get(pid, pid)}\n\n{body}")
    if project_blocks:
        parts.append("## Project memories\n\n" + "\n\n".join(project_blocks))

    file_blocks = []
    for f in mem.get("memory_files") or []:
        body = (f.get("content") or "").strip()
        if body:
            file_blocks.append(f"### File: {f.get('path') or 'untitled'}\n\n{body}")
    if file_blocks:
        parts.append("## Memory files\n\n" + "\n\n".join(file_blocks))

    if not parts:
        return None
    text = "Imported from claude.ai memories.\n\n" + "\n\n".join(parts)
    chat = _single_message_chat(
        "Claude memories (claude.ai export)", text, now, user_id, "claude-memory", "claude_memories",
        {
            "account_uuid": mem.get("account_uuid"),
            "project_memories": len(project_blocks),
            "memory_files": len(file_blocks),
        },
    )
    account = (mem.get("account_uuid") or str(uuid.uuid4())).lower()
    return f"claude-memories_{account}.json", chat


def convert_export(folder: str, user_id: str, output_dir: str, now: Optional[float] = None) -> Dict[str, int]:
    """Convert every recognised zip in ``folder``. Returns the chat count per kind."""
    now = now or time.time()
    zips = find_export_zips(folder)
    counts: Dict[str, int] = {}

    projects: List[dict] = []
    if "projects" in zips:
        with zipfile.ZipFile(zips["projects"]) as zf:
            projects = _read_json_members(zf, "projects/")
    project_names = {p.get("uuid"): (p.get("name") or p.get("uuid")) for p in projects}

    for kind in ORDER:
        if kind not in zips:
            continue
        outdir = os.path.join(output_dir, KINDS[kind])

        if kind == "conversations":
            with zipfile.ZipFile(zips[kind]) as zf, tempfile.TemporaryDirectory() as tmp:
                src = os.path.join(tmp, "conversations.json")
                with open(src, "wb") as fh:
                    fh.write(zf.read("conversations.json"))
                convert_file(src, user_id, outdir)

        elif kind == "design_chats":
            with zipfile.ZipFile(zips[kind]) as zf:
                design = _read_json_members(zf, "design_chats/")
            conversations = design_to_conversations(design)
            with tempfile.TemporaryDirectory() as tmp:
                src = os.path.join(tmp, "design_chats.json")
                with open(src, "w", encoding="utf-8") as fh:
                    json.dump(conversations, fh, ensure_ascii=False)
                convert_file(src, user_id, outdir)

        elif kind == "projects":
            for p in projects:
                result = project_to_chat(p, user_id, now)
                if result:
                    _write(outdir, result[0], result[1])

        elif kind == "memories":
            with zipfile.ZipFile(zips[kind]) as zf:
                for mem in _read_json_members(zf, "memories/"):
                    result = memories_to_chat(mem, project_names, user_id, now)
                    if result:
                        _write(outdir, result[0], result[1])

        counts[kind] = _count_json(outdir) if os.path.isdir(outdir) else 0
    return counts


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Convert a claude.ai data export to Open WebUI chat JSON")
    parser.add_argument("folder", help="Folder that holds the claude.ai export zips")
    parser.add_argument(
        "--userid",
        required=True,
        help="Your Open WebUI user ID (see 'Finding your Open WebUI user ID' in docs/README.md)",
    )
    parser.add_argument("--output-dir", default="output", help="Folder for the converted chats (default: output)")
    args = parser.parse_args(argv)

    try:
        counts = convert_export(args.folder, args.userid, args.output_dir)
    except ValueError as exc:
        print(exc)
        return 1
    if not counts:
        print(f"No claude.ai export zips found in {args.folder}")
        return 1
    for kind in ORDER:
        if kind in counts:
            print(f"{kind}: {counts[kind]} chats -> {os.path.join(args.output_dir, KINDS[kind])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
