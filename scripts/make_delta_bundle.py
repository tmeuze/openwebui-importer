#!/usr/bin/env python3
"""Make a delta upload: the changes between two converted exports.

Give it two output trees from the converters (for example the output of
convert_claude_export.py, plus convert_claude_code.py's claude-code folder),
each made from one export. Chats are matched by the UUID in their filename,
then compared by title and message text. Message IDs are random on every
conversion, so they are not compared.

Each chat falls into one of four groups:

  added    in the new tree only          -> bundled for import
  changed  in both, text differs         -> the new version is bundled,
                                            and its old copy is listed for deletion
  removed  in the old tree only          -> reported only (nothing to import or delete)
  same     in both, text matches         -> skipped

Old copies are found by a tag, so bundle the baseline with
scripts/make_upload_bundle.py --source-tags. The import order is:

  1. In Open WebUI, delete the chats whose tags are listed in
     delete-before-import.txt (they are the old copies of changed chats).
  2. Import the delta-*.json bundles.

Both trees must be converted by the same converter version. Otherwise every
chat looks changed.
"""

import argparse
import glob
import hashlib
import json
import os
import sys
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import make_upload_bundle as mub  # noqa: E402

# Converter output folder -> tag for its chats (the same tags the docs use).
KIND_TAGS = {
    "claude": "imported-claude",
    "claude-design": "imported-claude-design",
    "claude-projects": "imported-claude-project",
    "claude-memories": "imported-claude-memory",
    "claude-code": "imported-claude-code",
}


def content_key(chat: dict) -> str:
    """Hash of what a reader sees: the title, then each message's role and text."""
    messages = [[m.get("role"), m.get("content")] for m in chat.get("messages") or []]
    payload = json.dumps({"title": chat.get("title"), "messages": messages}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def index_folder(folder: str) -> Dict[str, dict]:
    """Map chat ID (the UUID in the filename) to its chat object."""
    out: Dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        chat_id = mub.chat_id_from_filename(path)
        if not chat_id:
            continue
        try:
            chats = mub.load_chats(path)
        except (OSError, ValueError):
            continue
        if chats:
            out[chat_id] = chats[0]
    return out


def diff_kind(old: Dict[str, dict], new: Dict[str, dict]) -> Tuple[List[str], List[str], List[str], int]:
    added = [cid for cid in new if cid not in old]
    changed = [cid for cid in new if cid in old and content_key(old[cid]) != content_key(new[cid])]
    removed = [cid for cid in old if cid not in new]
    same = len(new) - len(added) - len(changed)
    return sorted(added), sorted(changed), sorted(removed), same


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Make an Open WebUI delta upload from two converted exports")
    parser.add_argument("old", help="Converted output root of the earlier export (the baseline)")
    parser.add_argument("new", help="Converted output root of the newer export")
    parser.add_argument("--outdir", required=True, help="Directory to write the delta bundles into")
    parser.add_argument(
        "--userid",
        default="",
        help="Set userId on every delta chat (your Open WebUI user ID). Leave out to keep the converter's value.",
    )
    parser.add_argument("--max-mb", type=float, default=50.0, help="Maximum size of each bundle file in MB")
    args = parser.parse_args(argv)

    report: List[str] = []
    delete_tags: List[str] = []
    bundled = 0
    for kind, tag in KIND_TAGS.items():
        new_dir = os.path.join(args.new, kind)
        if not os.path.isdir(new_dir):
            continue
        old_dir = os.path.join(args.old, kind)
        old = index_folder(old_dir) if os.path.isdir(old_dir) else {}
        new = index_folder(new_dir)
        added, changed, removed, same = diff_kind(old, new)

        entries = []
        for cid in added + changed:
            chat = dict(new[cid])
            if args.userid:
                chat["userId"] = args.userid
            entries.append(mub.wrap(chat, [tag, mub.source_tag(cid)]))
        delete_tags.extend(mub.source_tag(cid) for cid in changed)

        files: List[str] = []
        if entries:
            os.makedirs(args.outdir, exist_ok=True)
            files = mub.write_batches(entries, args.outdir, int(args.max_mb * 1024 * 1024), f"delta-{kind}")
        bundled += len(entries)
        report.append(
            f"{kind}: added={len(added)} changed={len(changed)} removed={len(removed)} same={same}"
            + (f" -> {len(files)} file(s)" if files else "")
        )
        for cid in removed:
            report.append(f"  removed (not imported or deleted): {cid}")

    os.makedirs(args.outdir, exist_ok=True)
    delete_path = os.path.join(args.outdir, "delete-before-import.txt")
    with open(delete_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(delete_tags) + ("\n" if delete_tags else ""))

    print("\n".join(report) if report else "No claude output folders found in both trees.")
    print(f"chats to import={bundled}, chats to delete first={len(delete_tags)}")
    print(f"delete list: {delete_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
