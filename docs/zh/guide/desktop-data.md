# Desktop 数据与恢复

本页说明如何查找和备份 Desktop 数据、在电脑之间移动项目、从失败的更新中恢复，以及在 Windows 上卸载。日常使用见 [Desktop 指南](desktop.md)。

## 数据位置与备份

### 数据保存在哪里

Desktop 的数据保存在一个**数据根目录**中，与程序分开：

| 平台 | 默认数据根目录 |
| --- | --- |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/wenyi/Desktop`（`XDG_DATA_HOME` 必须是绝对路径） |
| macOS | `~/Library/Application Support/Wenyi/Desktop` |
| Windows | `%LOCALAPPDATA%\Wenyi\Desktop` |

| 数据根目录中的内容 | 用途 |
| --- | --- |
| `catalog.sqlite3` | 项目列表和设置 |
| `projects/` | 默认位置的项目，包括原文和已保存的工作 |
| `runtime/` | 插件（BabelDOC 位于 `runtime/plugins/babeldoc/`）和其他运行数据 |
| `backups/` | 应用内更新生成的快照 |
| `logs/`、`locks/` | 日志和锁文件 |

API 密钥不在这里，见 [API 密钥](desktop.md#api-密钥)。

### 更换位置

- **单个项目**：创建时设置**项目文件夹**，可以选择其他本地磁盘。已有项目不会移动。
- **全部数据**：用 `--data-dir <路径>` 启动 Desktop。每个数据根目录都有自己的项目列表、设置和插件。切换目录不会移动或查找已有项目。

> [!WARNING]
> 数据根目录和项目文件夹必须放在本地磁盘。网络共享以及 OneDrive、Dropbox、iCloud Drive、Google Drive 等同步目录可能损坏已保存的工作，Desktop 无法全部识别。

### 备份

1. 保存草稿，暂停或完成全部任务，然后**退出所有 Desktop 进程**。隐藏到托盘不算退出。
2. 复制**整个数据根目录**。不要只复制 `.sqlite3` 文件，同名的 `-wal` 和 `-shm` 文件也是数据的一部分。
3. 复制**所有位于数据根目录之外的项目文件夹**。

### 恢复

退出 Desktop，再用同一份备份恢复项目列表和项目文件夹。不要把旧数据库混入较新的文件。确认项目可以打开后，再删除备份。换一台电脑时，可能需要重新填写 API 密钥。

### 旧版 Desktop 的数据

旧版数据布局不会迁移，也不能导入。旧数据保留在原处，新版本从空项目列表开始。如需重新打开旧项目，请保留旧数据和兼容的旧版本。

## 导入已有项目

**创建项目**对话框中的**导入已有项目**用于导入移动过的，或从另一台电脑复制来的 Desktop 项目文件夹。翻译新书请在同一对话框中创建项目。CLI 和 Web 项目不能导入。

> [!WARNING]
> 导入会把文件夹**移动**到 `<数据根目录>/projects/`。需要保留原文件夹时，请导入副本。

只能导入当前格式、且保存状态与原文匹配的项目。已损坏、不完整或已在列表中的项目会被拒绝。如果原文被改动过，请恢复匹配的版本。

项目所在磁盘断开时，项目仍在列表中，但无法打开，重新连接磁盘即可。从列表中移除它不会删除该磁盘上的文件。Desktop 不会根据项目文件夹重建丢失的项目列表，此时应恢复完整备份。

## 恢复升级前的快照

仅当**应用内更新**后文译无法打开工作区，并提示需要升级恢复时使用。手动安装没有这种快照；新版本成功启动过一次后，快照也不能再这样恢复。

1. 退出所有文译进程和引擎，关闭正在使用这些数据的程序。把数据根目录和外部项目文件夹另外复制一份。
2. 找到**更新后版本**中的 `wenyi-engine`：

   | 平台 | 位置 |
   | --- | --- |
   | Windows | 安装目录下的 `sidecar\wenyi-engine\wenyi-engine.exe` |
   | macOS | `Wenyi.app/Contents/Resources/sidecar/wenyi-engine/wenyi-engine` |
   | Linux | 在空目录中运行 `./Wenyi.AppImage --appimage-extract`（换成实际文件名），再到 `squashfs-root` 下查找 `sidecar/wenyi-engine/wenyi-engine` |

3. 在终端中查看快照 ID。把 `wenyi-engine` 换成带引号的完整路径，把 `DATA_ROOT` 换成受影响的[数据根目录](#数据保存在哪里)。在 PowerShell 中，命令以 `&` 开头，例如 `& "path\to\wenyi-engine.exe"`。

   ```bash
   wenyi-engine --data-dir "DATA_ROOT" --recover-upgrade
   ```

   如果没有显示快照，不要按名称挑选旧快照。请使用自己的备份或寻求帮助。

4. 用显示的 ID 执行恢复：

   ```bash
   wenyi-engine --data-dir "DATA_ROOT" --recover-upgrade "SNAPSHOT_ID"
   ```

   如果中断，请**重新运行同一命令**，直到成功。在此期间不要移动快照和恢复文件；恢复完成前，文译不会打开工作区。

5. 重新打开文译。如果仍然无法读取数据，请保留所有文件，并使用兼容的版本。

项目列表和其中的项目会一起恢复。被替换的文件保留在 `<数据根目录>/upgrade-recovery/<快照-ID>/preserved/`。

如果快照中有项目位于数据根目录之外，或必需的路径不安全，命令会拒绝整次恢复。请保留快照，寻求手动恢复的帮助，不要只把 `catalog.sqlite3` 复制到工作区。

## Windows 卸载

卸载默认保留数据。卸载“所有用户”版本需要管理员批准，并始终保留所有账户的数据。卸载“当前用户”版本时有两个选项，默认都不勾选：

- 删除项目列表、设置、日志和运行数据，但不删除项目文件。留下的项目不会自动重新出现在列表中。
- 永久删除默认位置的项目和升级备份。

打算重装或恢复数据时，两项都不要勾选。它们只影响 `%LOCALAPPDATA%\Wenyi\Desktop`，不影响自定义数据根目录、外部项目文件夹和旧版布局的数据。如果另一个文译进程正在使用这些数据，请先关闭它再删除，或只卸载程序。静默卸载不会删除数据。
