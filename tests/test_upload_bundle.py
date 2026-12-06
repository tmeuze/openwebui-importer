import json
import os
import subprocess
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(__file__))
BUNDLER = os.path.join(ROOT_DIR, "scripts", "make_upload_bundle.py")
CHAT_ID = "11111111-2222-4333-8444-555555555555"
OTHER_ID = "66666666-7777-4888-8999-000000000000"


def _chat(title):
    return {
        "id": "",
        "title": title,
        "history": {
            "messages": {
                "m1": {"id": "m1", "parentId": None, "childrenIds": [], "role": "user", "content": "hi"}
            },
            "currentId": "m1",
        },
        "messages": [],
        "timestamp": 1,
    }


def _run(src, outdir, manifest, *extra):
    return subprocess.run(
        [sys.executable, BUNDLER, str(src), "--outdir", str(outdir), "--manifest", str(manifest), *extra],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_bundle_wraps_chats_and_tags_them(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / f"chat_{CHAT_ID}.json").write_text(json.dumps(_chat("one")), encoding="utf-8")
    out = tmp_path / "out"
    _run(src, out, tmp_path / "m.json", "--tags", "imported-test")
    (bundle,) = [p for p in out.iterdir()]
    data = json.loads(bundle.read_text(encoding="utf-8"))
    assert data[0]["chat"]["title"] == "one"
    assert data[0]["meta"] == {"tags": ["imported-test"]}


def test_manifest_prevents_bundling_the_same_chat_twice(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / f"chat_{CHAT_ID}.json").write_text(json.dumps(_chat("one")), encoding="utf-8")
    manifest = tmp_path / "m.json"
    _run(src, tmp_path / "out1", manifest)
    again = _run(src, tmp_path / "out2", manifest)
    assert "Nothing new to bundle" in again
    assert not (tmp_path / "out2").exists()
    assert json.loads(manifest.read_text(encoding="utf-8")) == [CHAT_ID]


def test_new_chat_is_bundled_alongside_known_ones(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([CHAT_ID]), encoding="utf-8")
    (src / f"old_{CHAT_ID}.json").write_text(json.dumps(_chat("old")), encoding="utf-8")
    (src / f"new_{OTHER_ID}.json").write_text(json.dumps(_chat("new")), encoding="utf-8")
    out = tmp_path / "out"
    _run(src, out, manifest)
    (bundle,) = list(out.iterdir())
    titles = [e["chat"]["title"] for e in json.loads(bundle.read_text(encoding="utf-8"))]
    assert titles == ["new"]


def test_large_input_is_split_into_batches(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    big = "x" * 4000
    for i in range(10):
        chat = _chat(f"chat {i}")
        chat["history"]["messages"]["m1"]["content"] = big
        (src / f"c{i}_{CHAT_ID[:-2]}{i:02d}.json").write_text(json.dumps(chat), encoding="utf-8")
    out = tmp_path / "out"
    _run(src, out, tmp_path / "m.json", "--max-mb", "0.01")
    bundles = sorted(out.iterdir())
    assert len(bundles) > 1
    total = sum(len(json.loads(p.read_text(encoding="utf-8"))) for p in bundles)
    assert total == 10


def test_list_files_are_bundled_chat_by_chat(tmp_path):
    # OpenRouter writes one file holding every chat as a list. Each chat must
    # survive, not just the first one.
    src = tmp_path / "src"
    src.mkdir()
    (src / "openrouter_import.json").write_text(
        json.dumps([_chat("a"), _chat("b"), _chat("c")]), encoding="utf-8"
    )
    out = tmp_path / "out"
    _run(src, out, tmp_path / "m.json")
    (bundle,) = list(out.iterdir())
    titles = [e["chat"]["title"] for e in json.loads(bundle.read_text(encoding="utf-8"))]
    assert titles == ["a", "b", "c"]


def test_chatgpt_wrapped_chats_are_unwrapped(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / f"gpt_{CHAT_ID}.json").write_text(
        json.dumps([{"user_id": "u", "chat": _chat("gpt")}]), encoding="utf-8"
    )
    out = tmp_path / "out"
    _run(src, out, tmp_path / "m.json")
    (bundle,) = list(out.iterdir())
    (entry,) = json.loads(bundle.read_text(encoding="utf-8"))
    assert entry["chat"]["title"] == "gpt"
    assert "user_id" not in entry["chat"]
