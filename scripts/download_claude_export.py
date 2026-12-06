#!/usr/bin/env python3
"""Download the files listed in a claude.ai export manifest.

The manifest is the small JSON file claude.ai produces with an export. Its
``data_files`` list has one entry per category (conversations, design_chats,
projects, memories, ...), each with an ``export_url`` and a ``filename``. Every
link expires 24 hours after the manifest's ``created_at``, so run this soon
after the export is made.

Safety:
- Only https links on claude.ai are fetched. A redirect that leaves claude.ai is refused.
- Each file is written under --outdir using only its base filename.
- The script lists what it will download and asks for confirmation first.
  Use --yes to skip the prompt in scripts.
- A zip that is already in --outdir is kept and not fetched again, unless --force.
"""

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional, Tuple

ALLOWED_HOST = "claude.ai"
LINK_LIFETIME = timedelta(hours=24)
CHUNK = 1024 * 1024
# urllib's default User-Agent ("Python-urllib/x.y") is refused by some sites with a
# 403, so send the same User-Agent a desktop browser sends.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)


def load_manifest(path: str) -> Tuple[dict, List[dict]]:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    files = data.get("data_files") if isinstance(data, dict) else None
    if not isinstance(files, list):
        raise ValueError("manifest has no data_files list")
    return data, files


def parse_created_at(value: str) -> datetime:
    created = datetime.fromisoformat(value)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return created


def is_allowed_url(url: str) -> bool:
    parts = urllib.parse.urlparse(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and (host == ALLOWED_HOST or host.endswith("." + ALLOWED_HOST))


def safe_filename(entry: dict) -> str:
    raw = entry.get("filename") or f"{entry.get('category', 'export')}-{entry.get('part', 0)}.zip"
    name = os.path.basename(str(raw))
    if name in ("", ".", ".."):
        raise ValueError(f"unusable filename in manifest: {raw!r}")
    return name


def is_valid_zip(path: str) -> bool:
    return os.path.isfile(path) and zipfile.is_zipfile(path)


def download_one(url: str, dest: str, opener: Callable = urllib.request.urlopen) -> int:
    """Fetch ``url`` into ``dest`` and return the size in bytes.

    The download goes to ``dest + ".part"`` first, so an interrupted run never
    leaves a truncated file under the real name.
    """
    if not is_allowed_url(url):
        raise ValueError(f"refusing a link that is not on {ALLOWED_HOST}")
    tmp = dest + ".part"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
        with opener(request, timeout=120) as resp:
            final_url = resp.geturl()
            if not is_allowed_url(final_url):
                raise ValueError(f"download redirected away from {ALLOWED_HOST}")
            with open(tmp, "wb") as out:
                while True:
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
        if not zipfile.is_zipfile(tmp):
            raise ValueError("response is not a zip file (the link may have expired)")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return os.path.getsize(dest)


def main(
    argv: Optional[List[str]] = None,
    opener: Callable = urllib.request.urlopen,
    now: Optional[datetime] = None,
    input_fn: Callable[[str], str] = input,
) -> int:
    parser = argparse.ArgumentParser(description="Download the files listed in a claude.ai export manifest")
    parser.add_argument("manifest", help="Path to the manifest-*.json file from claude.ai")
    parser.add_argument(
        "--outdir",
        help="Folder for the zip files (default: claude-export next to the manifest)",
    )
    parser.add_argument("--yes", action="store_true", help="Download without asking for confirmation")
    parser.add_argument("--force", action="store_true", help="Fetch files again even if they are already present")
    args = parser.parse_args(argv)

    data, files = load_manifest(args.manifest)
    now = now or datetime.now(timezone.utc)
    created = parse_created_at(data["created_at"])
    if now - created > LINK_LIFETIME:
        print(
            f"The links in this manifest were created {created.isoformat()} and have expired. "
            "Request a new export from claude.ai."
        )
        return 1

    outdir = args.outdir or os.path.join(os.path.dirname(os.path.abspath(args.manifest)), "claude-export")
    plan = []
    for entry in files:
        dest = os.path.join(outdir, safe_filename(entry))
        plan.append((entry, dest))

    print(f"Manifest lists {len(plan)} files:")
    for entry, dest in plan:
        print(f"  {entry.get('category', '?'):<16} -> {dest}")

    if not args.yes:
        if not sys.stdin.isatty():
            print("Not running interactively. Pass --yes to download without the prompt.")
            return 2
        answer = input_fn(f"Download {len(plan)} files from {ALLOWED_HOST} into {outdir}? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Cancelled. Nothing was downloaded.")
            return 0

    os.makedirs(outdir, exist_ok=True)
    failed = 0
    for entry, dest in plan:
        label = entry.get("category", os.path.basename(dest))
        if not args.force and is_valid_zip(dest):
            print(f"kept    {label}: {dest} (already present)")
            continue
        try:
            size = download_one(entry["export_url"], dest, opener)
            print(f"saved   {label}: {dest} ({size} bytes)")
        except Exception as exc:
            failed += 1
            print(f"failed  {label}: {exc}")

    print(f"done: {len(plan) - failed} of {len(plan)} files available in {outdir}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
