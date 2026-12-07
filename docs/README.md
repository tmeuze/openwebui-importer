# openwebui-importer

**Import Grok, Claude, Claude Code, AI Studio (Gemini), ChatGPT and Openrouter chats into [open-webui](https://github.com/open-webui/open-webui).**

This importer tool has two Python scripts: one for converting the model JSON files to openweb-ui format JSON, the second for 
creating a SQL script to import the JSON into the openweb-ui SQLite database.  

The imported chats are given the tags `imported-aistudio`, `imported-chatgpt`, `imported-claude`, `imported-claude-code`, `imported-openrouter` and `imported-grok`.

Any private-use Unicode characters occasionally found in model exports are stripped from the message text during conversion.

OpenRouter Playground stores chat history in browser localStorage and exports in `orpg.3.0` format. This script handles that specific format and outputs a single JSON file ready for direct import via Open-WebUI's built-in import feature.

## Finding your Open WebUI user ID

Every converter needs `--userid`, and it has to be the exact UUID Open
WebUI already assigned your account, not your name or email.

### Hosted instance (for example `chat.example.com`)

Log in to the instance in your browser, then open its `/api/v1/auths/`
endpoint, for example:

```
https://chat.example.com/api/v1/auths/
```

The page returns your account as JSON. Copy the `id` value. This needs no
Docker, and it reads your own session, so nothing is changed on the server.
If the page does not return your details, you are not logged in: log in
first, then reload.

### Local Docker instance

Query `webui.db` directly. Check the volume name first, because Docker
creates a new, empty volume when you name one that does not exist, and the
query then fails with `no such table: user`:

```bash
docker volume ls
```

Use the volume that holds `webui.db` (Compose names it `<project>_open-webui`,
for example `myproject_open-webui`). Then run:

```bash
docker run --rm -v myproject_open-webui:/data alpine sh -c \
  "apk add --no-cache sqlite >/dev/null && sqlite3 -readonly /data/webui.db 'select id, email, name from user;'"
```

If the `user` table has no rows, this database is not the instance you plan
to upload to. Use the hosted-instance method above for that instance.
If you already created a stray empty volume by mistake, remove it with
`docker volume rm <name>` once you have confirmed it is empty.

The database is at `/app/backend/data/webui.db` inside the container, and
in the volume it appears as `/data/webui.db`. The query runs in a short-lived
container against that volume, so it works on Docker Desktop, OrbStack and
remote hosts, where volume paths are not visible from the host. The `id`
column is the value every `--userid` flag below wants.

This is a read-only query, so it's safe to run while Open WebUI is up.
The same is not true once you get to running the SQL `create_sql.py`
generates: stop the Open WebUI container first, and keep a copy of
`webui.db` from before you ran it. Writing to the database while the app
still has it open risks a corrupted WAL file, which costs a lot more time
than the import was meant to save.

## Quick start

```
python ./convert_chatgpt.py --userid="get-this-from-your-webui.db" ./chatgpt.json
python ./create_sql.py ./output/chatgpt --tags="imported-chatgpt" --output=chatgpt.sql
--
python ./convert_aistudio.py --userid="get-this-from-your-webui.db" ./aistudio_example.json
python ./create_sql.py ./output/aistudio --tags="imported-aistudio" --output=aistudio.sql
--
python ./convert_claude.py --userid="get-this-from-your-webui.db" ./claude_example.json
python ./create_sql.py ./output/claude --tags="imported-claude" --output=claude.sql
```

## Quickstart Docker

```bash
docker run --rm -v $(pwd)/data:/data \
  ghcr.io/yetanotherchris/openwebui-importer:latest \
  python convert_chatgpt.py --userid="your-user-id" --output-dir=/data/output /data/chatgpt.json

docker run --rm -v $(pwd)/data:/data \
  ghcr.io/yetanotherchris/openwebui-importer:latest \
  python create_sql.py /data/output/chatgpt --tags="imported-chatgpt" --output=/data/chatgpt.sql
```

```powershell
docker run --rm -v ${PWD}/data:/data `
  ghcr.io/yetanotherchris/openwebui-importer:latest `
  python convert_chatgpt.py --userid="your-user-id" --output-dir=/data/output /data/chatgpt.json

docker run --rm -v ${PWD}/data:/data `
  ghcr.io/yetanotherchris/openwebui-importer:latest `
  python create_sql.py /data/output/chatgpt --tags="imported-chatgpt" --output=/data/chatgpt.sql
```

Full example for GPT, AI Studio, Grok and Claude:

```
python ./convert_chatgpt.py --userid="example-9cef-4387-8ee4-b82eb2e1c637" ./chatgpt.json
python ./convert_aistudio.py --userid="example-9cef-4387-8ee4-b82eb2e1c637" ./aistudio_example.json
python ./convert_grok.py --userid="example-9cef-4387-8ee4-b82eb2e1c637" ./grok.json
python ./convert_claude.py --userid="example-9cef-4387-8ee4-b82eb2e1c637" ./claude_example.json
python ./create_sql.py ./output/chatgpt --tags="imported-chatgpt" --output=chatgpt.sql
python ./create_sql.py ./output/aistudio --tags="imported-aistudio" --output=aistudio.sql
python ./create_sql.py ./output/grok --tags="imported-grok" --output=grok.sql
python ./create_sql.py ./output/claude --tags="imported-claude" --output=claude.sql
# Now run the scripts inside DB Browser and hit save
```

Example for Openrouter:

```
python ./convert_openrouter.py --userid="get-this-from-your-webui.db" ./openrouter.json

# The output file output/openrouter/openrouter_import.json can be imported directly
# via Open-WebUI: Settings → Data → Import Chat History.
```

## Scripts

Install the required Python dependencies first:

```bash
pip install -r requirements.txt
```

### convert_chatgpt.py

```
usage: convert_chatgpt.py [-h] --userid USERID [--output-dir OUTPUT_DIR] files [files ...]

Convert ChatGPT exports to open-webui JSON
```

### convert_grok.py

```
usage: convert_grok.py [-h] --userid USERID [--output-dir OUTPUT_DIR] files [files ...]

Convert Grok exports to open-webui JSON
```

### convert_claude.py

```
usage: convert_claude.py [-h] --userid USERID [--output-dir OUTPUT_DIR] files [files ...]

Convert Claude exports to open-webui JSON
```

### convert_claude_code.py

```
usage: convert_claude_code.py [-h] --userid USERID [--output-dir OUTPUT_DIR]
                              paths [paths ...]

Convert Claude Code sessions to open-webui JSON
```

### convert_aistudio.py

```
usage: convert_aistudio.py [-h] --userid USERID [--output-dir OUTPUT_DIR] files [files ...]

Convert AI Studio exports to open-webui JSON
```

### convert_openrouter.py

```
usage: convert_openrouter.py [-h] --userid USERID [--output-dir OUTPUT_DIR] files [files ...]

Convert Openrouter exports to open-webui JSON
```

All converter scripts name the output files using the original conversation ID
so running them again will produce the same filename for the same conversation.
Converted files are saved in a subdirectory named after the model (for example
`output/grok` or `output/claude`).

### create_sql.py

```
usage: create_sql.py [-h] [--tags TAGS] [--output OUTPUT] files [files ...]

Create SQL inserts for open-webui chats. Existing chat records are deleted
before inserting so they are replaced if already present. Tags are inserted
with UPSERT statements, ensuring the default import tags (and any tags passed
via `--tags`) exist for each user.

positional arguments:
  files            Chat JSON files or directories

options:
  -h, --help       show this help message and exit
  --tags TAGS      Comma-separated tags for the meta field
  --output OUTPUT  Write SQL statements to this file
```

### run_batch.py (Helper Script)

```
usage: run_batch.py [-h] --input-dir INPUT_DIR --type {aistudio,chatgpt,claude,grok,openrouter,claude-code} --user-id USER_ID [--output-dir OUTPUT_DIR] [--sql-output SQL_OUTPUT]

Batch process chat exports and generate SQL for Open WebUI.

options:
  -h, --help            show this help message and exit
  --input-dir INPUT_DIR
                        Directory containing the source chat files
  --type {aistudio,chatgpt,claude,grok,openrouter,claude-code}
                        Source chat format
  --user-id USER_ID     Open WebUI User ID to assign to these chats
  --output-dir OUTPUT_DIR
                        Directory for intermediate JSON files (default: output)
  --sql-output SQL_OUTPUT
                        Path to the final SQL file. If not specified, SQL generation is skipped.
```

Example:
```bash
python scripts/run_batch.py --input-dir ./my_chats --type aistudio --user-id "your-user-id" --sql-output aistudio_import.sql
```
This will convert all `.json` (and extensionless files for AI Studio) in `./my_chats` and generate `aistudio_import.sql`.

## Claude Code sessions

Claude Code keeps every session as a `.jsonl` transcript under
`~/.claude/projects/<project>/`. On Windows that is
`%USERPROFILE%\.claude\projects\`.

Claude Desktop's local agent sessions are converted the same way. On macOS they
are in `~/Library/Application Support/Claude/local-agent-mode-sessions/`. Pass that
folder along with the Claude Code folder. Each session's title, model and working
directory come from its metadata file. The system prompt and account details in
that metadata are not imported.

Each transcript becomes its own chat, tagged `imported-claude-code`. Session
IDs repeat across transcripts (for example resumed or forked sessions), so the
output filename includes a hash of the transcript path and nothing is
overwritten. Transcripts that contain only subagent work are skipped. Each
chat stores the session ID, project folder, working directory and git branch
under a `claude_code` key.

```bash
python ./convert_claude_code.py --userid="your-user-id" ~/.claude/projects
python ./create_sql.py ./output/claude-code --tags="imported-claude-code" --output=claude-code.sql
```

Windows (PowerShell):

```
python .\convert_claude_code.py --userid="your-user-id" $env:USERPROFILE\.claude\projects
python .\create_sql.py .\output\claude-code --tags="imported-claude-code" --output=claude-code.sql
```

Or through the batch helper, which searches the project folders recursively:

```bash
python scripts/run_batch.py --input-dir ~/.claude/projects --type claude-code --user-id "your-user-id" --sql-output claude-code.sql
```

Large projects produce large SQL files. A test run over 106 sessions produced
about 366 MB of SQL, so back up `webui.db` before importing.

## Importing a claude.ai export

claude.ai sends its export as a `manifest-*.json` file plus one zip per kind of
content: `conversations`, `design_chats`, `projects`, `memories`, and others. The
links expire 24 hours after the manifest is created. Request a new export from
**Settings → Privacy → Export data** if they have expired.

### 1. Get the zips

```bash
python scripts/download_export_from_manifest.py ~/Downloads/manifest-*.json
```

The script lists the files, asks for confirmation, and writes them to a
`claude-export` folder next to the manifest (or to `--outdir`). Use `--yes` to
skip the prompt. A zip already in the folder is kept, and `--force` fetches
everything again. The script refuses a manifest whose links are more than 24
hours old.

If the script reports `403 Forbidden` or "response is not a zip file", the links
need your logged-in browser session. Download each file in a browser and save it
into the same folder. The converter recognises each zip by its contents, so the
name does not matter. Keep one zip per kind: the converter refuses two.

### 2. Convert

```bash
python convert_claude_export.py ~/Downloads/claude-export --userid YOUR_USER_ID --output-dir ~/Downloads/claude-export-output
```

`YOUR_USER_ID` is from [Finding your Open WebUI user ID](#finding-your-open-webui-user-id).
The converter writes one folder per kind:

- `claude`: one chat per conversation.
- `claude-design`: one chat per design chat. Chats with no messages are skipped.
- `claude-projects`: one chat per project with a description, instructions or
  documents. The built-in starter project and empty projects are skipped.
- `claude-memories`: one chat with the memory summary, project memories and memory files.

The `frames` (artifact metadata) and `light_metadata` (account and login records)
files are not chats and are not converted.

### 3. Bundle for upload

Bundle each folder with its own tag. All four share one manifest, so a later
export skips chats already bundled:

```bash
python scripts/make_upload_bundle.py ~/Downloads/claude-export-output/claude --outdir ~/Downloads/claude-export-bundles --tags imported-claude --manifest ~/Downloads/claude-export-bundles/uploaded.json --prefix claude-chats --source-tags
python scripts/make_upload_bundle.py ~/Downloads/claude-export-output/claude-design --outdir ~/Downloads/claude-export-bundles --tags imported-claude-design --manifest ~/Downloads/claude-export-bundles/uploaded.json --prefix claude-design --source-tags
python scripts/make_upload_bundle.py ~/Downloads/claude-export-output/claude-projects --outdir ~/Downloads/claude-export-bundles --tags imported-claude-project --manifest ~/Downloads/claude-export-bundles/uploaded.json --prefix claude-projects --source-tags
python scripts/make_upload_bundle.py ~/Downloads/claude-export-output/claude-memories --outdir ~/Downloads/claude-export-bundles --tags imported-claude-memory --manifest ~/Downloads/claude-export-bundles/uploaded.json --prefix claude-memories --source-tags
```

Each run prints how many chats it bundled. If a folder has nothing new, the run
writes no file. The converter already set your user ID on every chat. To set
it on the bundles instead, add `--userid YOUR_USER_ID` to the bundler.

### 4. Upload

Upload the bundles in `~/Downloads/claude-export-bundles` through **Settings →
Data → Import Chat History** in Open WebUI, starting with `claude-chats`. After
each upload, compare the chat count with the bundler's output and open one chat
to check its title and tag.

## Uploading through the Open WebUI screen

Open WebUI's Import Chat History screen takes a JSON array of chat objects. The
converters write one object per chat, so `scripts/make_upload_bundle.py` wraps them
in that format and splits the output into files under 50 MB:

```bash
python ./convert_claude_code.py --userid="your-user-id" ~/.claude/projects "$HOME/Library/Application Support/Claude/local-agent-mode-sessions"
python scripts/make_upload_bundle.py ./output/claude-code --outdir ./bundles --tags imported-claude-code --manifest ./uploaded.json --source-tags
```

Upload each file in `./bundles` in Settings → Data → Import Chat History.

**Duplicates.** Open WebUI gives every uploaded chat a new ID, so uploading the same
file twice creates duplicate chats. Its import documentation describes no
deduplication. The bundler handles this instead: every chat's ID is written to `uploaded.json`, and
later runs skip chats that are already listed there. Keep that file. The manifest
is updated when a bundle is written, not when it is uploaded. If an upload fails,
remove its IDs from `uploaded.json` and bundle again.

The manifest tracks a chat by the UUID at the end of its converter filename. Some
exports do not use UUIDs as conversation IDs. For those chats, and for the
OpenRouter output (one file holding all chats), the manifest has nothing to match
on, so check the bundler's output before uploading a second time.

A later claude.ai export can use the same manifest. Pass the new converter output
to `make_upload_bundle.py` with the same `--manifest` file, and only new
conversations are bundled.

The SQL route (`create_sql.py`) does not need the manifest. It replaces an existing
chat with the same ID, because the converters derive that ID from the conversation
or session. Re-running it updates chats in place. It requires direct access to
`webui.db`, which the upload route does not.

## Example workflow

1. Create an export from AI Studio (Gemini), Claude, ChatGPT or Grok. For
   Claude: Settings → Privacy → Export data, on claude.ai or Claude Desktop
   (Anthropic's help article: support.claude.com/en/articles/9450526). The
   export arrives by email; see "Importing a claude.ai export" above.
2. Unzip the archive and locate the JSON file (for Grok this is
   `prod-grok-backend.json`; for Claude, `conversations.json`).
3. Look up your Open WebUI user ID if you haven't already — see
   ["Finding your Open WebUI user ID"](#finding-your-open-webui-user-id)
   above.
4. Convert the export to open-webui JSON using the appropriate script.
   For Grok:
   ```bash
   python ./convert_grok.py --userid="d95194d2-9cef-4387-8ee4-b82eb2e1c637" ./grok.json
   ```
   For Claude:
   ```bash
   python ./convert_claude.py --userid="d95194d2-9cef-4387-8ee4-b82eb2e1c637" ./conversations.json
   ```
   The converter writes one JSON file per conversation to a subdirectory
   named after the source — `output/grok` or `output/claude`.
5. Generate SQL statements from the converted JSON files:
   ```bash
   python ./create_sql.py ./output/claude --tags="imported-claude" --output=claude.sql
   ```
   The resulting SQL removes any existing chats with the same IDs before
   inserting new ones, while tags are inserted using UPSERTs so they are
   updated if they already exist. Any tags passed with `--tags` are also created
   for each user.
6. Make a copy of your `webui.db` database, and stop the Open WebUI
   container before the next step — see the caution in ["Finding your
   Open WebUI user ID"](#finding-your-open-webui-user-id) above.
7. Execute the generated SQL using a tool such as [DB Browser for SQLite](https://sqlitebrowser.org/dl/). Ensure you save the database, then start Open WebUI back up.

## Delta uploads: changes since your last import

Use this when a claude.ai export or your Claude Code sessions have changed since
the last import. The delta contains only the chats that are new or whose text
changed.

Keep the converted output of the baseline import (the folder holding `claude/`,
`claude-design/`, `claude-projects/`, `claude-memories/` and `claude-code/`). The
baseline bundles were made from it with `--source-tags`, and the delta compares
against it.

1. Convert the newer export and Claude Code sessions into a new output folder:

   ```bash
   python convert_claude_export.py ~/Downloads/claude-export-new --userid YOUR_USER_ID --output-dir ~/Downloads/claude-export-output-new
   python convert_claude_code.py ~/.claude/projects --userid YOUR_USER_ID --output-dir ~/Downloads/claude-export-output-new
   ```

2. Make the delta, comparing the new output with the baseline:

   ```bash
   python scripts/make_delta_bundle.py ~/Downloads/claude-export-output-v3 ~/Downloads/claude-export-output-new --outdir ~/Downloads/delta-1 --userid YOUR_USER_ID
   ```

   The report says how many chats were added, changed, removed or unchanged,
   per folder. `delta-1/delete-before-import.txt` lists the tags of the old
   copies of changed chats.

3. In Open WebUI, delete the chats with each tag listed in
   `delta-1/delete-before-import.txt`. Do this before importing the delta, or the
   new copy will carry the same tag.

4. Import the `delta-*.json` files in `delta-1` (Settings → Data → Import Chat History).

Notes:

- Both output folders must come from the same converter version. Otherwise every chat looks changed.
- Chats imported without `--source-tags` have no `claude-src:` tag, so step 3 cannot find them. Delete those by hand by title.
- Chats that disappeared from the export are reported but not imported or deleted.
- Random message IDs are ignored, so re-converting the same export reports no changes.
- The baseline folder has to be kept for future deltas. Each delta becomes the baseline for the next one, so keep the new output folder too.
- Not yet checked: whether the Open WebUI interface can find chats by tag, and whether tags containing a colon are stored unchanged. Confirm both on the first delta.
