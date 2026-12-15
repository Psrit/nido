# 用 nido.toml 管理磁盘和共享

在 Linux 节点上用 `nido node init` 安装运行环境。以后可以在 TUI 中逐项修改，也可以编辑 `/etc/nido/nido.toml` 后一次应用多项变更。两种操作共用磁盘和共享命令，服务在退出终端后继续运行。

本页用 `sudo nido` 表示已安装的 CLI。从可信项目目录运行时，也可以替换为 `sudo /usr/bin/python3 -m nido`。

## 先看现有节点

新节点按[部署手册](deployment.md)完成初始化并启动服务。更新 CLI 后，可以在原部署目录运行以下命令。

```sh
sudo nido node init --no-start
sudo nido doctor
sudo nido plan
```

`node init --no-start` 会更新节点脚本和 systemd 单元。首次生成 TOML 时，它从当前磁盘和共享登记导入，保留已有文件。不要在已经有配置的节点上用示例覆盖整个文件。

`doctor` 检查启动服务、计时器、最近一次刷新结果、OpenList 和 Caddy 容器、挂载树、盘位和共享。对于 Nido 管理的共享，它还会核对容器内权限和 OpenList 存储条目。它不会用 WebDAV 用户登录，也不检查外网播放速度。

`plan` 只读取配置和当前状态。看到 `Configuration is in sync.` 表示无需执行。出现 `Blocked` 时先处理阻塞原因。缺盘时接回对应设备。安全弹出后，确认不再需要拔盘，再执行 `sudo nido disk mount 盘位名`。计划不会自动取消安全弹出。

## 例子：让备份目录可写

假设现有盘位叫 `media`，已经在只读模式验证过设备身份，确认允许开启写入，且盘上已有 `backup` 目录。保留只读整盘入口 `/LocalDisk`，同时单独开放可写的 `/Backups`。不需要整盘访问时，只声明备份共享即可。

**只读限制只对当前入口生效。** 例如，拥有 `/Backups` 写权限的账号可以修改文件，修改结果也会出现在只读的 `/LocalDisk/backup` 下。反过来，若整盘可写、子目录入口只读，拥有整盘写权限的账号仍可通过 `/LocalDisk/backup` 写入。

在 TUI 的 **Shared directories** 中按 `A` 新增共享或按 `E` 更改权限，选定模式后，若源目录相同或存在父子关系，确认页会列出对应的两个访问路径和模式。按 `Y` 继续，按 `Esc` 取消。即使两边模式相同也会提示。

`nido plan` 和 `nido doctor` 只对目标配置中读写模式不同的重叠入口显示警告。JSON 输出中的 `warnings` 不影响健康状态，也不阻止应用配置。检查按盘位和相对目录或本机授权路径进行，不追踪不同挂载别名。

1. 按[管理令牌说明](deployment-advanced.md#为-nido-配置-openlist-管理令牌)给 Nido 配置本机 API 令牌。
2. 用 `sudoedit /etc/nido/nido.toml` 修改对应盘位的 `mode` 并添加共享。保留真实 UUID、文件系统类型及其他登记。以下 UUID 仅作演示。

```toml
version = 1

[[disks]]
name = "media"
uuid = "0123456789ABCDEF"
filesystem = "ntfs"
mode = "rw"

[[shares]]
name = "localdisk"
source = "media:/"
path = "/LocalDisk"
mode = "ro"

[[shares]]
name = "backups"
source = "media:/backup"
path = "/Backups"
mode = "rw"
```

3. 校验并预览。切换宿主机模式会卸载并重新挂载磁盘，先停止该盘上的播放和文件写入。

```sh
sudo nido config validate
sudo nido plan
```

4. 核对计划里的盘位、路径和模式。确认无误后再执行。

```sh
sudo nido apply --yes
sudo nido doctor
sudo nido plan
```

5. 在 OpenList 管理页为备份用户单独设置根目录和 WebDAV 写权限。宿主机、容器和账号都允许写入后才能上传。磁盘模式设为 `rw` 后，`localdisk` 共享仍按自己的 `ro` 模式发布。

如果已经在 TUI 添加过相同共享，直接查看配置和计划即可。再次执行已完成的计划不会重复注册、重新挂载或重复创建条目。

## 字段与边界

| 字段 | 含义 |
| --- | --- |
| `version` | 必填整数 `1`。空节点只需这一行。 |
| `[[disks]]` | 每块盘一组。必填 `name`、`uuid` 和 `filesystem`。用 `nido disk scan` 查 UUID 和类型，可选类型为 `ntfs`、`ext4`。 |
| `[[shares]]` | 每个共享一组。必填 `name`、`source` 和 `path`。 |
| `name` | 盘位名或共享名，各自唯一。用小写字母开头，限 1 到 32 个小写字母、数字和短横线。 |
| `source` | `media:/` 表示整盘，`media:/backup` 表示子目录。目录必须存在，拒绝上级目录、符号链接和跨挂载点访问。 |
| `path` | OpenList 中展示的绝对路径，例如 `/Family/Backups`。不同共享的路径不能相同或互相包含。 |
| `mode` | 两种表都默认 `ro`。盘位控制宿主机权限，共享控制容器出口。共享的 `rw` 要求来源允许写入。 |

本机目录需要管理员先用 `sudo nido share allow-root home /srv/data --mode rw` 授权。共享中填写 `source = "local:home:/backup"` 和 `local_path = "/srv/data"`。Nido 同时核对名称、路径和已授权的目录身份。迁移到新机器后须重新授权。用 `sudo nido share revoke-root home` 撤销后，共享保持离线，TOML 无法自行恢复授权。

TOML 只管理盘位和 Nido 共享。部署参数仍在 `boot.env`，本机目录授权保存在 `share-roots.json`，服务从 `disks.conf` 和 `shares.json` 读取已登记状态。不要手改这些登记文件。网盘、手工创建的存储和账号继续在 OpenList 管理。不要把密码或令牌写入 TOML。

## 同一文件通过不同入口访问

共享的 `ro` 或 `rw` 只对该入口生效。源目录可以互相包含，各入口的权限独立，不相互继承或覆盖。OpenList 中展示的挂载路径仍须彼此独立。

例如，把 `disk:/dir` 发布为可写的 `/Files`，再把 `disk:/dir/subdir` 发布为只读的 `/Photos`。两个入口指向同一份数据。假设宿主机允许 OpenList 进程写入该文件，且账号能访问两个入口并有相应的写权限：

| OpenList 访问路径 | 入口模式 | 能否修改文件 |
| --- | --- | --- |
| `/Files/subdir/a.jpg` | `rw` | 可以 |
| `/Photos/a.jpg` | `ro` | 不可以 |

通过 `/Files` 修改文件后，从 `/Photos` 也能看到修改。要让某个账号只能查看照片，应将它的访问范围限制在 `/Photos`，并关闭该账号的写权限。

## 修改和恢复

- 系统文件由 root 持有，建议权限 `0600`。可在开发机运行 `nido config validate deploy/nido.toml.example` 离线检查格式。实际应用只读取节点上的 `/etc/nido/nido.toml`。
- TUI 和单项命令修改登记后会原子替换 TOML，重新排版并移除注释。挂载、弹出和重试同步不会改写期望配置。若手改内容尚未应用，登记操作会停止，先运行 `nido plan` 或撤回手动编辑。
- `apply` 每次重新计算计划。存在变更时需要 `--yes`。移除表项会列出 `share.remove` 或 `disk.forget`，确认后才用 `sudo nido apply --yes --prune`。这会删除对应的 Nido 共享条目或盘位登记，保留源文件。更换 UUID、共享来源或路径时，先单独移除旧登记，再添加新登记。
- 每一步按依赖顺序执行。收紧权限时先调整共享，放开权限时先调整磁盘。出现错误即停，之前完成的步骤保留。修复问题后重新运行 `plan` 和 `apply`，已登记但未发布的共享会通过 `share.sync` 重试。要恢复原配置，可将事先保存的 TOML 放回原处，重新预览并确认差异。
- 脚本可运行 `sudo nido --json plan`。检查 `ok` 后读取 `data.changes`、`data.problems` 和 `data.requires_prune`。诊断成功返回报告时 `ok` 为真，健康状态看 `data.healthy`。有待执行变更时 `plan` 仍可返回 0，存在阻塞时返回 1。`doctor` 发现异常或配置尚未同步时返回 1。
