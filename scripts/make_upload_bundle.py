#!/usr/bin/env python3
"""Bundle converted chats into files for Open WebUI's Import Chat History upload.

The converters write one JSON object per chat. Open WebUI's upload wants a JSON
array of chat objects, so this script wraps each chat in the standard format
(``{"chat": {...}, "meta": {"tags": [...]}}``) and splits the result into
batches under ``--max-mb``.

Deduplication: Open WebUI gives every uploaded chat a new ID, so uploading the
same file twice creates duplicates. To avoid that, the chat ID (the UUID at the
end of each converter filename) is recorded in a manifest. Chats already in the
manifest are skipped on later runs, so the same script can be used for a later
claude.ai export without re-uploading what is already there.

The manifest is written when a bundle is created, not when it is uploaded. If an
upload fails, remove its IDs from the manifest and bundle again.
"""

import argparse
import glob
import json
import os
import re
import sys
from typing import Dict, List, Set

UUID_RE = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$"
)


def chat_id_from_filename(path: str) -> str:
    stem = os.path.splitext(os.path.basename(path))[0]
    match = UUID_RE.search(stem)
    return match.group(1).lower() if match else ""


def load_manifest(path: str) -> Set[str]:
    if not path or not os.path.exists(path):
        return set()
    with open(path, "r", encoding="utf-8") as fh:
        return set(json.load(fh))


def save_manifest(path: str, ids: Set[str]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(sorted(ids), fh, indent=2)


def wrap(chat: dict, tags: List[str]) -> dict:
    return {"chat": chat, "meta": {"tags": tags}}


SOURCE_TAG_PREFIX = "claude-src:"


def source_tag(chat_id: str) -> str:
    """Tag recording which source chat (export UUID) an imported chat came from.

    Open WebUI gives imports new IDs, so this tag is how a later delta finds the
    copy to delete when the chat changes.
    """
    return f"{SOURCE_TAG_PREFIX}{chat_id}"


def load_chats(path: str) -> List[dict]:
    """Return the chat objects in one converter output file.

    A converter output file holds one chat object, or a list of them
    (OpenRouter writes one file for all chats). ChatGPT wraps each chat as
    {"chat": {...}, "user_id": ...}. Unwrap all of these to the chat itself.
    Raises OSError or ValueError if the file cannot be read as JSON.
    """
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    chats: List[dict] = []
    for item in (data if isinstance(data, list) else [data]):
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("chat"), dict) and "history" in item["chat"]:
            item = item["chat"]
        if "history" in item:
            chats.append(item)
    return chats


def write_batches(entries: List[dict], outdir: str, max_bytes: int, prefix: str) -> List[str]:
    written: List[str] = []
    batch: List[dict] = []
    size = 2  # the enclosing [] brackets

    def flush() -> None:
        nonlocal batch, size
        if not batch:
            return
        name = os.path.join(outdir, f"{prefix}-{len(written) + 1:03d}.json")
        with open(name, "w", encoding="utf-8") as fh:
            json.dump(batch, fh, ensure_ascii=False)
        written.append(name)
        batch = []
        size = 2

    for entry in entries:
        encoded = len(json.dumps(entry, ensure_ascii=False).encode("utf-8")) + 1
        if batch and size + encoded > max_bytes:
            flush()
        batch.append(entry)
        size += encoded
    flush()
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description="Make Open WebUI chat-import bundles from converter output")
    parser.add_argument("source", nargs="+", help="Directories of converted chat JSON (e.g. output/claude-code)")
    parser.add_argument("--outdir", required=True, help="Directory to write bundle files into")
    parser.add_argument("--tags", default="", help="Comma-separated tags to attach to every chat")
    parser.add_argument("--manifest", required=True, help="JSON file recording chat IDs already bundled")
    parser.add_argument("--max-mb", type=float, default=50.0, help="Maximum size of each bundle file in MB")
    parser.add_argument("--prefix", default="bundle", help="Filename prefix for bundle files")
    parser.add_argument(
        "--userid",
        default="",
        help="Set userId on every chat in the bundles (your Open WebUI user ID). "
        "Leave out to keep the value the converter wrote.",
    )
    parser.add_argument(
        "--source-tags",
        action="store_true",
        help="Add a claude-src:<chat id> tag to each chat, so a later delta can find the copy to replace",
    )
    args = parser.parse_args()

    tags = [t.strip() for t in args.tags.split(",") if t.strip()]
    done = load_manifest(args.manifest)
    files: List[str] = []
    for src in args.source:
        files.extend(glob.glob(os.path.join(src, "*.json")))

    entries: List[dict] = []
    new_ids: Set[str] = set()
    skipped = unreadable = 0
    for path in sorted(files):
        chat_id = chat_id_from_filename(path)
        if chat_id and chat_id in done:
            skipped += 1
            continue
        try:
            chats = load_chats(path)
        except (OSError, ValueError):
            unreadable += 1
            continue
        if not chats:
            unreadable += 1
            continue
        chat_tags = list(tags)
        if args.source_tags and chat_id:
            chat_tags.append(source_tag(chat_id))
        for item in chats:
            if args.userid:
                item["userId"] = args.userid
            entries.append(wrap(item, chat_tags))
        if chat_id:
            new_ids.add(chat_id)

    if not entries:
        print(f"Nothing new to bundle (skipped already bundled: {skipped}, unreadable: {unreadable})")
        return 0

    os.makedirs(args.outdir, exist_ok=True)
    written = write_batches(entries, args.outdir, int(args.max_mb * 1024 * 1024), args.prefix)
    save_manifest(args.manifest, done | new_ids)
    print(f"chats bundled={len(entries)} files={len(written)} skipped_already_bundled={skipped} unreadable={unreadable}")
    for name in written:
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
