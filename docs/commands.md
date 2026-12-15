# 节点命令与热插拔

## Nido 命令与终端界面

从可信的项目检出目录在 Linux 节点运行，以 `sudo` 获得本地管理权限。Python 3.11 或更新版本即可运行。

```sh
sudo /usr/bin/python3 -m nido node init --project-dir "$PWD" --operator YOUR_LINUX_USER
sudo /usr/bin/python3 -m nido tui
```

初始化安装 systemd 单元和磁盘管理脚本，并启动 OpenList、Caddy 和刷新计时器。服务复用本地镜像，按[安装说明](deployment.md)预先准备镜像。使用预载镜像的节点可传入 `--offline --serve-image YOUR_LOCAL_CADDY_IMAGE`。用 `--no-start` 可仅安装配置和单元。已配置节点会保留其项目、镜像设置和磁盘登记。

需要独立的 `nido` 可执行文件时，可以用 `uv pip install --python /opt/nido-cli/bin/python .` 安装到已创建的 root 管理虚拟环境，随后运行 `sudo /opt/nido-cli/bin/nido`。

节点管理命令在本地 Linux 节点运行。零块、一块和多块盘采用相同接口。配置文件、删除保护及诊断退出码见[配置管理](configuration.md)。

| 命令 | 行为 |
| --- | --- |
| `nido node status` | 查看部署、开机服务和计时器状态。 |
| `nido config validate [FILE]` | 离线验证 TOML 结构、路径和权限约束。 |
| `nido doctor` | 检查服务、挂载、共享和期望配置差异。 |
| `nido plan` | 只读预览操作顺序与阻塞原因。 |
| `nido apply [--yes] [--prune]` | 确认后应用配置并复查结果。删除登记另需 `--prune`。 |
| `nido disk scan` | 显示 ext4 或 NTFS 设备的 UUID、容量与现有挂载点。 |
| `nido disk register SLOT UUID FILESYSTEM [--mode MODE]` | 保存盘位，模式可选 `ro` 或 `rw`，默认只读。已连接且空闲的设备由计时器挂载。 |
| `nido disk list` | 显示设备、文件系统、宿主机挂载模式、校验状态和最近错误。 |
| `nido disk mount SLOT` | 立即挂载指定盘并恢复已登记共享，也可撤销本次弹出。 |
| `nido disk unmount SLOT` | 先撤下该盘的所有出口，再正常卸载宿主机挂载，保留登记。 |
| `nido disk forget SLOT` | 安全卸载并删除该盘位登记。 |
| `nido disk mode SLOT ro\|rw` | 安全卸载并切换宿主机模式。如果已挂载的盘拒绝新模式，恢复原来的模式并重新挂载。磁盘有读写共享时，先将相应共享改为只读。 |

脚本可在子命令前加 `--json`。例如 `sudo /usr/bin/python3 -m nido --json disk list`，成功包含 `version`、`command`、`ok` 和 `data`，操作失败时退出码为 `1`，并在 `error` 中返回代码与消息。成功的退出码为 `0`，命令参数错误为 `2`。命令和 TUI 退出后服务继续运行。

TUI 顶部显示「Disk slots」「Devices」「Shared directories」三个标签。按 `Tab` 切换标签，用 `↑/↓` 移动。每个标签可按 `H` 查看对应按键说明，再按 `H` 或 `Esc` 返回。磁盘页用 `A` 登记，`M` 挂载，`U` 弹出，`F` 删除登记，`E` 更改宿主机模式，`I` 初始化。`R` 刷新，`Q` 退出。输入时可按 `Esc` 取消，`Ctrl+U` 清空字段。

## 开机自动恢复

`nido-boot.service` 按 UUID 和文件系统类型挂载已登记磁盘，核对挂载 ID、内核设备代次和权限。只有显式共享的目录才会发布到 `/run/nido-shares/<共享名>`。OpenList 通过 Compose 的 `rslave` 挂载接收变化。磁盘缺失或校验失败时，该盘的共享离线，其他来源仍可使用。

### 多盘与热插拔

单盘和多盘使用相同的命令。每块盘先以 `ro` 登记，挂载点为 `/mnt/nido-disks/<盘位>`。需要写入时再调整宿主机和相应共享的模式。定时器每隔约 10 秒刷新设备和共享。排查时查看 `systemctl status nido-boot.service`、`systemctl list-timers nido-disk-refresh.timer` 和 `journalctl -b -u nido-boot.service`。

安全拔盘时先停止该盘上的宿主机写入和播放。运行下面的命令，把 `backup` 换成所需盘位。命令成功后确认 `findmnt` 无输出，再物理拔盘。计时器会在同一设备连接期间保持盘位离线，重新插入后自动接回。服务停止或重新启动会清除本次弹出状态。

```sh
sudo /usr/bin/python3 -m nido disk unmount backup
findmnt --mountpoint /mnt/nido-disks/backup
```

## 管理磁盘上的 OpenList 共享

共享可来自已挂载的磁盘，也可来自节点管理员显式授权的本机目录。每个共享有自己的 OpenList 路径和挂载模式。共享默认只读，要开放读写时，来源必须允许读写，底层文件系统也必须以 `rw` 挂载，并允许 OpenList 的 Linux 用户访问对应目录。整盘共享和子目录共享均可在「Shared directories」中按 `E` 修改模式。

用 `nido share add localdisk disk . /LocalDisk` 发布整个盘位，`.` 代表来源根目录。如果该路径已被占用，Nido 会拒绝创建共享。手动运行 Compose 时使用 `deploy/compose.shares.yaml`，将 `NIDO_SHARE_EXPORTS` 指向节点的 `disks/shares` 运行目录。

新增、同步或移除共享前，请先[为 Nido 配置 OpenList 管理令牌](local-storage.md#为-nido-配置-openlist-管理令牌)。

### 从主机磁盘发布共享

在节点终端访问磁盘时，使用绝对路径 `/mnt/nido-disks/SLOT`，将 `SLOT` 替换为 TUI 显示的盘位名。用 `findmnt --mountpoint /mnt/nido-disks/SLOT` 确认磁盘已挂在该路径。创建测试目录前还需确认挂载为 `rw`，并使用具有目录写权限的 Linux 用户。

以下示例要求 `disk` 已挂载，目录 `Movies` 与 `Backups` 已在盘上建立。

```sh
sudo /usr/bin/python3 -m nido share add media disk Movies /Media
sudo /usr/bin/python3 -m nido share add backup disk Backups /Backup --mode rw
sudo /usr/bin/python3 -m nido share list
sudo /usr/bin/python3 -m nido share mode backup ro
```

共享状态里的 `published` 表示目录已经发布，`offline` 表示当前不可访问。添加时如报告 `needs sync`，解决令牌、目录权限或 OpenList 连接问题后运行 `nido share sync NAME`。卸盘时先撤下各共享出口，配置保留以便重接后恢复。若打开的文件使内核报告挂载忙，请关闭相关文件后重试改权限或弹出。

用 `nido share remove NAME` 移除 Nido 登记和对应 OpenList 条目，保留盘上的文件。如果 OpenList 删除失败，共享保持离线，恢复 API 后可重试移除。盘位仍有共享时，需要先处理共享才能删除盘位登记。

节点管理员可以通过 CLI 授权或撤销本机目录。例如，授权已存在的专用目录 `/srv/backups`：

```sh
sudo nido share allow-root backups /srv/backups --mode rw
sudo nido share sources
sudo nido share browse local backups
sudo nido share add backup backups laptop /Backup/Laptop --source local --mode rw
sudo nido share revoke-root backups
```

`allow-root` 只登记可选范围，不会创建 OpenList 共享。默认最大权限为只读。上例的 `laptop` 必须是现有子目录。撤销权限时，Nido 先撤下该来源的共享出口，保留共享登记和文件。如果有文件仍在使用，撤销命令会报忙，关闭文件后可重试。授权目录被替换后，共享保持离线，管理员可以重新核对并授权同一路径。目录浏览和发布均拒绝符号链接、上级路径和来源下的额外挂载点。

在 TUI 中操作时，参阅[选择目录和填写共享信息](local-storage.md#在终端界面选择目录)。
