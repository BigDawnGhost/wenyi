# Wenyi Desktop

Desktop runs on your computer, with its own projects and settings. The installer includes the translation engine; you do not need Python, Docker, or a Web server.

Projects are stored locally, but translation is not offline: text goes to your chosen model provider unless you use a local model. PDF parsing may also use an external service.

To get started:

1. [Install Desktop](#install-desktop).
2. [Enter an API key](#api-keys) for a model provider.
3. [Create a project and translate](workspace.md) in the workspace.

## Install Desktop

Download the package for your system from [GitHub Releases](https://github.com/BigDawnGhost/wenyi/releases). Names follow `wenyi-desktop-<version>-<platform>-<arch>`:

| Platform | Package | Notes |
| --- | --- | --- |
| Windows x64 | `.exe` installer | Choose an installation scope below |
| Linux x64 | `.AppImage`, `.deb`, or `.rpm` | Allow an AppImage to execute before opening it |
| macOS Apple Silicon | `macos-arm64.dmg` | macOS 11 or later |
| macOS Intel | `macos-x64.dmg` | macOS 10.14 or later |

Release notes list any higher system requirement and the signing status.

On Windows, setup offers two scopes:

| Scope | Administrator approval | Program location | Updates |
| --- | --- | --- | --- |
| **Current user only** (default) | Not needed | `%LOCALAPPDATA%\Programs\Wenyi Desktop`, or a dedicated empty folder | Inside Wenyi |
| **All users** | Required | `Wenyi Desktop` in Program Files | Run the new installer and choose **All users** again |

Each Windows account keeps its own settings and projects in either case. Installing for all users does not remove an existing current-user installation, and downgrades are not allowed. If setup reports that Wenyi is still running, quit it from the tray and wait for tasks to stop.

## API keys

### Model connections

Open **Settings → Models & connections**. For DeepSeek, OpenAI, Gemini, OpenRouter, OpenCode Go and OrcaRouter:

1. Choose **Get a key** to open the provider's website, and copy a key.
2. Paste it next to the provider and press Enter. Wenyi checks the key by reading the model list, which uses no model tokens. A rejected key is not saved; if the provider cannot be reached, the key is saved and marked as unverified.
3. DeepSeek and Gemini come with a recommended model. For the others, choose at least one model from the list that opens.

If stages still use a provider without a key, a notice above the list offers to switch them to a model you can use.

Expand a configured provider to choose models, replace its key, or open the full editor with its connection ID, base URL and connection test. For Ollama, vLLM, other compatible endpoints or a second account, choose **Add API connection**, fill in the editor and choose **Save connection**. If the editor stays open because the key was not saved, correct it and save again; the connection itself may already be saved.

- **Where keys are kept:** in the system credential store (macOS Keychain, Windows credentials, or a supported Linux Secret Service/KWallet). If it is unavailable, Wenyi warns you and keeps the key for the current session only. Keys are never written to project files, settings, or logs.
- **View or remove a key:** open the full editor and use the eye control to reveal it. Clear the field and save to delete it.
- **Environment variables:** a connection that already uses one keeps using it until you save a manual key. Clearing the manual key does not switch back. Restart Desktop after changing a variable.

A key change does not affect a task that is already running. To register models and test a connection, see [Choose models and workflow](workspace.md#choose-models-and-workflow).

### MinerU PDF parsing key

Converting a PDF with MinerU needs a separate key under **Settings → PDF → MinerU API key**. Other formats and already cached conversions do not need it.

Paste the key and press Enter to save it, as for a model provider. A saved key is shown only as **Configured**: choose **Replace key** to enter another one or to find **Remove key**. It is stored in the same way as model keys. If `MINERU_API_KEY` is set, the environment value takes priority and the key cannot be changed here; correct an invalid value there and restart Desktop.

## Data and backups

<a id="data-locations-and-backups"></a>
<a id="import-existing-projects"></a>
<a id="restore-a-pre-upgrade-snapshot"></a>
<a id="windows-uninstallation"></a>

Projects and settings live in a data root separate from the program. See [Desktop data and recovery](desktop-data.md) to find or back up your data, import a project folder, recover from a failed update, or uninstall on Windows.

## Optional BabelDOC plugin

BabelDOC translates PDFs while preserving their layout. It is a separate **AGPL-3.0-only** download from the official [BabelDOC bridge releases](https://github.com/BigDawnGhost/wenyi-babeldoc-bridge/releases) and is off by default.

1. Choose **Settings → PDF → BabelDOC plugin → Enable and download**.
2. Wait for **Ready**. If the download is interrupted, choose **Retry**; verified files are reused.
3. Select **BabelDOC** as the parser when creating a PDF project.

Enabling the plugin does not change the default parser, MinerU, or convert existing projects. Only projects parsed with BabelDOC can export PDF.

Once enabled, the plugin starts with Desktop. Finish project work before disabling it; its files and PDF sessions are kept. Update it manually with **Check for plugin updates** and **Update plugin** while no task, export, or save is running. A failed update keeps the previous version. Some updates may require parsing affected PDFs again.

## Application updates

**Settings → About** shows the current version, release notes, and available updates. Supported stable releases also check at startup. Nothing is downloaded or installed until you confirm.

| Installation | How to update |
| --- | --- |
| Windows current user, macOS, Linux AppImage | Inside Wenyi |
| Windows all users, Linux `.deb` / `.rpm` | Download and install the new package |

Older builds may also need a manual update.

Before installing, finish or pause tasks, wait for exports and plugin setup, finish any edit that could not be saved, and close other copies of Wenyi.

An in-app update first backs up the project list, settings, and all registered projects to `<data-root>/backups/<version>-<timestamp>/`. The update stops if a project folder is unavailable, space runs out, or the copy cannot be verified; fix the reported problem and try again. If a canceled update leaves Wenyi unresponsive, quit and reopen it.

> [!WARNING]
> Running an installer yourself does not create this backup. [Back up your data](desktop-data.md#data-locations-and-backups) first. The automatic backup also excludes API keys and the BabelDOC plugin, and does not replace regular backups.

If the new version cannot open your workspace, see [Restore a pre-upgrade snapshot](desktop-data.md#restore-a-pre-upgrade-snapshot).

## Close or quit Desktop

| Action | Result |
| --- | --- |
| Close the window (the close key at the top right) | Hides to the tray, or minimizes if there is no tray. **Translation continues and can incur charges.** |
| **Show Wenyi**, macOS Dock, or open the app again | Restores the window as you left it |
| **Quit Wenyi**, **Ctrl+Q**, or **Cmd+Q** on macOS | Stops tasks safely and exits. Reopen the project to resume. |

Edits [save themselves](workspace.md#how-changes-are-saved). Before quitting, retry or discard any edit marked as not saved, because it is kept only in memory. A hidden window does not prevent the computer from sleeping. If a previous copy is still closing, wait for it to finish.

## Window size and position

On Windows and Linux, Wenyi draws its own title bar: drag it to move the window, double-click it to maximize or restore, and use the keys at the top right to minimize, maximize, or close. macOS keeps its standard title bar and window buttons.

Wenyi reopens with the last normal window size and position, including whether the window was maximized or full screen. If the saved display is no longer connected, the window opens on the current display. The first launch opens centered at a size proportional to the screen, and the window fits the usable screen area without covering the taskbar, even on small or high-scaling displays. The minimized state is not restored.

## Interface zoom

Choose 80%, 90%, 100%, 110%, or 125% in **Settings → General → Interface zoom**. Press **Ctrl+0** or **Cmd+0** to return to 100%. At larger scales settings reflow; workspace pages reflow when the content pane is wide enough and otherwise scroll inside it. If space is still tight, widen the window or scroll the content pane. On macOS this requires version 11 or later.

## Status notifications

Wenyi can notify you when preparation or a whole book finishes, a task fails or times out, or the local engine stops unexpectedly. Pausing, canceling, and quitting do not notify.

**Settings → General → Status notifications** controls notifications and taskbar flashing or Dock bouncing together. It is on by default.

- **Privacy:** a notification shows the project name and a short status, never book text or error details. The name may appear on the lock screen.
- **Clicking:** a notification does not open the project. Return to Wenyi through the tray, Dock, or app shortcut.
- **macOS:** choose **Allow notifications** when asked after startup. If you denied permission, enable Wenyi Desktop in **System Settings → Notifications**.
- **Linux:** your desktop session must provide a D-Bus notification service.

If notifications are unavailable, Wenyi tries to flash the taskbar or bounce the Dock icon instead. System focus modes may still hide alerts.

## Diagnostics and feedback

To report a problem:

1. Note what you expected, what happened, and any error ID. If you can reproduce the problem, first turn on **Settings → Diagnostics and feedback → Detailed logging**; it stops by itself after 30 minutes or on restart.
2. In the **Diagnostic report** row, choose **Export**, pick a time range, and save the ZIP.
3. Inspect the ZIP, then attach it to your report with the steps to reproduce. **Nothing is uploaded automatically.**

If the interface or engine does not work, export from the startup error screen, choose **Export diagnostic report…** in the application or tray menu, or press **Ctrl+Shift+D** (**Cmd+Shift+D** on macOS).

Reports contain version and platform information and application logs. They exclude book text, prompts, model responses, keys, configuration, and project databases, but times and platform details may still identify you. Older records may be missing. If Wenyi says logs are kept only in memory, export before quitting.

**Copy summary** copies the version, latest error ID, and log status. **Clear** in the **Application logs** row removes only Wenyi's logs, not projects or translations.
