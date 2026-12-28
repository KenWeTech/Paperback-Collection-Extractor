# Paperback Collection Extractor

Extract your manga collections from a Paperback backup, save them as lists, or transfer them directly to Kavita without having to recreate each collection manually.

Supports Paperback for iOS **0.8 (`.pas4`) and 0.9 (`.pas5`)**. Your backup is processed on your device and is never modified. The online edition extracts and exports collections; the Python editions and PanelKeeper can transfer them to Kavita.

**[Launch Paperback Collection Extractor](https://kenwetech.github.io/Paperback-Collection-Extractor/)** — no installation or download required.

## Why migrate collections to Kavita?

Migrating your collections to Kavita lets you preserve your existing organization, manage your collections centrally on your server, and access them across compatible apps and devices without manually rebuilding your lists.

One benefit is when upgrading from Paperback 0.8 to 0.9. Collections in Paperback 0.8 are stored locally in the app and do not synchronize with Kavita. Paperback 0.9 supports synchronization with Kavita through the managed collection feature in [Kavya](https://github.com/KenWeTech/kavya-paperback).

Use either Python edition to migrate directly, or export your collections and migrate through PanelKeeper's Curator using its Kavita connection. Migration is optional if you only want to save your lists.

## Features

- View, search and select collections and individual manga.
- Export selected collections as TXT, CSV or JSON.

**Direct Kavita migration (Python editions):**

- Transfer collections directly to Kavita, including manga that belong to more than one collection.
- Match manga using Kavita series IDs, titles and alternative titles, with manual matching for unresolved entries.
- Create new collections or add to existing ones without duplicating memberships.
- Preview changes, skip unavailable manga and download migration results.

Collection exports from all editions can also be imported into [PanelKeeper](https://github.com/KenWeTech/PanelKeeper) and migrated to Kavita through its Curator page.

## Choose how to use it

| Edition | Best for | Requirements |
| --- | --- | --- |
| [Browser (online)](https://kenwetech.github.io/Paperback-Collection-Extractor/) | Quick extraction and exports | Modern web browser |
| [Python web app](https://kenwetech.github.io/Paperback-Collection-Extractor/downloads/Paperback_Collection_Extractor_Webapp.zip) | Local graphical interface with direct Kavita migration | Python 3.9+ |
| [Command line](https://kenwetech.github.io/Paperback-Collection-Extractor/cli/paperback_extractor.py) | Terminal users and servers | Python 3.9+ |

Neither Python edition requires additional packages. PanelKeeper is optional, and you do not need a Kavita server just to extract or export your collections.

## Browser edition

Visit **[Paperback Collection Extractor](https://kenwetech.github.io/Paperback-Collection-Extractor/)** to get started. The online edition runs in your browser and processes your backup locally. No installation or account is required to extract or export collections.

1. Select your `.pas4` or `.pas5` backup from Paperback.
2. Browse the recovered collections and choose what you want to keep.
3. Export your selection as TXT, CSV or JSON.

JSON is recommended for transferring collections because it retains series IDs, alternative titles and collection memberships. TXT provides a readable list, while CSV is useful for spreadsheets.

To migrate collections directly to Kavita, use either Python edition below or import your exported collections into PanelKeeper. The hosted edition does not connect to Kavita, so no server address or credentials are needed.

## Python web app

1. [Download the Python web app](https://kenwetech.github.io/Paperback-Collection-Extractor/downloads/Paperback_Collection_Extractor_Webapp.zip) and extract the ZIP.
2. Open a terminal in the extracted directory and run:

   ```sh
   python3 webapp/app.py
   ```

   On Windows, use `py -3 webapp/app.py` instead.
3. The app opens in your browser at <http://127.0.0.1:8765/>. Load your Paperback backup and select the collections you want.

Keep the terminal open while using the app. Press Ctrl+C to stop it. If the port is occupied, add `--port 8766` to the command.

The Python app connects to Kavita directly rather than through browser requests, so browser CORS restrictions do not apply. Your computer still needs to be able to reach the Kavita server.

### Transfer collections to Kavita

1. Enter your Kavita server URL and an Auth/API Key from your Kavita account settings. Regular username and password login is also available.
2. Connect and match the selected manga against your Kavita library.
3. Review any unmatched entries and choose a replacement or skip them.
4. Preview the migration, review the proposed changes and confirm by typing `IMPORT`.

The extractor creates or merges collections on the connected account. Existing collection memberships are retained. Manga must already exist in the destination Kavita library.

## Command-line edition

Download [paperback_extractor.py](https://kenwetech.github.io/Paperback-Collection-Extractor/cli/paperback_extractor.py), then open a terminal in the directory containing the script. Replace `backup.pas5` with the path to your own backup (either `.pas4` or `.pas5`).

List collections and their manga:

```sh
python3 paperback_extractor.py backup.pas5 --list
```

Export all collections to TXT, CSV and JSON:

```sh
python3 paperback_extractor.py backup.pas5 --export exports
```

Preview a Kavita migration without making changes:

```sh
python3 paperback_extractor.py backup.pas5 --migrate
```

Review unmatched manga and apply the migration:

```sh
python3 paperback_extractor.py backup.pas5 --apply --resolve
```

The script prompts for your server URL and credentials. Type `IMPORT` after reviewing the preview to apply changes. It also accepts previously exported collection JSON files as input. Run `python3 paperback_extractor.py --help` for more options. On Windows, replace `python3` with `py -3`.

## Use with PanelKeeper

Already using [PanelKeeper](https://github.com/KenWeTech/PanelKeeper) to manage your manga library? You can transfer your Paperback collections through its Curator page using the JSON, CSV or TXT export from any edition.

1. Extract your Paperback backup and export your selected collections as JSON (recommended), CSV or TXT.
2. Open Curator in PanelKeeper (`/curator`) and use the collection import feature.
3. Review the matched manga and apply the import to Kavita through PanelKeeper.

This requires a version of PanelKeeper with Curator collection import support and a configured Kavita connection in PanelKeeper. No Python download or Kavita connection in the online extractor is required.

## Good to know

- This tool transfers collection memberships, not manga files, chapters or reading progress.
- Empty collections in Paperback 0.9 can be exported but are not created in Kavita by the migrator. Unassigned manga and managed collection snapshots are not migrated.
- The backup stays on your device. The hosted edition does not request credentials or connect to Kavita. The Python editions do not include credentials in exports or save them for future sessions. Use a trusted HTTPS connection whenever possible when migrating.
- If you encounter an unsupported backup or migration issue, open an issue in this repository. Include your Paperback and Kavita versions, the edition you used and the error message. Do not post your backup or credentials publicly.

Independent utility; not affiliated with Paperback or Kavita.
