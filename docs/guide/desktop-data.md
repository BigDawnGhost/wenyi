# Desktop data and recovery

Use this page to find and back up Desktop data, move a project between computers, recover from a failed update, or uninstall on Windows. For everyday use, see the [Desktop guide](desktop.md).

## Data locations and backups

### Where data is stored

Desktop keeps its data in one **data root**, separate from the program:

| Platform | Default data root |
| --- | --- |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/wenyi/Desktop` (`XDG_DATA_HOME` must be an absolute path) |
| macOS | `~/Library/Application Support/Wenyi/Desktop` |
| Windows | `%LOCALAPPDATA%\Wenyi\Desktop` |

| Inside the data root | Contents |
| --- | --- |
| `catalog.sqlite3` | Project list and settings |
| `projects/` | Originals and saved work for projects in the default location |
| `runtime/` | Plugins, including BabelDOC in `runtime/plugins/babeldoc/`, and other runtime data |
| `backups/` | Snapshots made by in-app updates |
| `logs/`, `locks/` | Logs and lock files |

API keys are not stored here; see [API keys](desktop.md#api-keys).

### Choose another location

- **One project:** set **Project folder** when creating it. It can be on another local drive. Existing projects do not move.
- **All data:** start Desktop with `--data-dir <path>`. Each data root has its own project list, settings, and plugins. Switching roots does not move or find existing projects.

> [!WARNING]
> Keep data roots and project folders on local disks. Network shares and synced folders such as OneDrive, Dropbox, iCloud Drive, and Google Drive can damage saved work, and Desktop cannot detect all of them.

### Back up

1. Save drafts, pause or finish all tasks, and **quit every copy of Desktop**. Hiding to the tray is not enough.
2. Copy the **entire data root**. Do not copy only a `.sqlite3` file; its `-wal` and `-shm` files are part of the data.
3. Copy **every project folder stored outside the data root**.

### Restore

Quit Desktop, then restore the project list and project folders from the same backup. Do not mix an old database with newer files. Check that your projects open before deleting the backup. On another computer, you may need to enter API keys again.

### Data from older Desktop versions

Older data layouts are not migrated and cannot be imported. They stay untouched, while the new version starts with an empty project list. To reopen those projects, keep the old data and a compatible older release.

## Import existing projects

Use **Import existing project** in the **Create project** dialog for a Desktop project folder that you moved or copied from another computer. To translate a new book, create a project in the same dialog instead. CLI and Web projects cannot be imported.

> [!WARNING]
> Import **moves** the folder into `<data-root>/projects/`. Import a copy if you want to keep the original.

Import accepts only current-format projects whose saved state matches the original book. It refuses projects that are damaged, incomplete, or already in the list. If the original file was changed, restore the matching version.

If a project's drive is disconnected, the project stays in the list but cannot be opened; reconnect the drive. Removing it from the list does not erase files on that drive. Desktop does not rebuild a lost project list from project folders, so restore a complete backup instead.

## Restore a pre-upgrade snapshot

Use this only when an **in-app update** leaves Wenyi unable to open your workspace and it reports that upgrade recovery is needed. Manual installations have no such snapshot, and a snapshot can no longer be used this way after the new version has started successfully once.

1. Quit every copy of Wenyi and its engine, and close any program using the data. Copy the data root and external project folders somewhere safe.
2. Find `wenyi-engine` in the **updated** version:

   | Platform | Location |
   | --- | --- |
   | Windows | `sidecar\wenyi-engine\wenyi-engine.exe` in the installation folder |
   | macOS | `Wenyi.app/Contents/Resources/sidecar/wenyi-engine/wenyi-engine` |
   | Linux | In an empty folder, run `./Wenyi.AppImage --appimage-extract` with the actual filename, then look for `sidecar/wenyi-engine/wenyi-engine` under `squashfs-root` |

3. In a terminal, print the snapshot ID. Replace `wenyi-engine` with its full quoted path and `DATA_ROOT` with the affected [data root](#where-data-is-stored). In PowerShell, start the command with `&`, as in `& "path\to\wenyi-engine.exe"`.

   ```bash
   wenyi-engine --data-dir "DATA_ROOT" --recover-upgrade
   ```

   If no snapshot is reported, do not pick an older one by name. Use your own backup or ask for help.

4. Restore with the printed ID:

   ```bash
   wenyi-engine --data-dir "DATA_ROOT" --recover-upgrade "SNAPSHOT_ID"
   ```

   If this is interrupted, **run the same command again** until it succeeds. Do not move any snapshot or recovery files in the meantime; Wenyi will not open the workspace until recovery finishes.

5. Reopen Wenyi. If it still cannot read the data, keep all files and use a compatible version.

The project list and its projects are restored together. The files they replace are kept in `<data-root>/upgrade-recovery/<snapshot-id>/preserved/`.

The command refuses to restore anything if a project in the snapshot is stored outside the data root or a required path is unsafe. Keep the snapshot and ask for help with a manual restore; do not copy only `catalog.sqlite3` into the workspace.

## Windows uninstallation

Uninstalling keeps your data by default. An all-users uninstall requires administrator approval and always keeps every account's data. A current-user uninstall offers two options, both unchecked:

- Delete the project list, settings, logs, and runtime, but not project files. Remaining projects will not reappear in the list automatically.
- Permanently delete projects in the default location and upgrade backups.

Leave both unchecked if you plan to reinstall or recover data. They affect only `%LOCALAPPDATA%\Wenyi\Desktop`, not custom data roots, external project folders, or data from older layouts. If another copy of Wenyi is using that data, close it before deleting anything, or remove only the program. Silent uninstallation never deletes data.
