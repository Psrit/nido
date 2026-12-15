# 本地硬盘与目录共享

以下示例将一块硬盘登记为 `media`，再通过 `/LocalDisk` 只读共享。请在节点的 Nido 项目目录运行命令。

## 登记并挂载硬盘

接入一块 ext4 或 NTFS 硬盘。用 `disk scan` 找到目标分区的文件系统和 UUID，核对后登记为盘位 `media`。下面以 NTFS 为例，ext4 磁盘把 `ntfs` 换成 `ext4`。已经被其他工具挂载的磁盘，应先从原工具正常卸载。NTFS 盘需要主机安装 NTFS-3G。

```sh
sudo /usr/bin/python3 -m nido disk scan
sudo /usr/bin/python3 -m nido disk register media FILE_SYSTEM_UUID ntfs --mode ro
sudo /usr/bin/python3 -m nido disk mount media
sudo /usr/bin/python3 -m nido disk list
```

在 `disk list` 中确认 `media` 为 `online`，宿主机模式为 `ro`。此时只有宿主机能访问这块盘。

## 为 Nido 配置 OpenList 管理令牌

在 TUI 或 CLI 中新增共享时，Nido 会通过本机 Unix socket 调用 OpenList 的管理 API，创建对应的存储条目。例如，把盘位里的 `backup` 发布为 `/Backup` 时，Nido 用此令牌向 OpenList 取得创建该条目的权限。Nido 同步或移除自己管理的条目时也会用到它。WebDAV 客户端仍用各自的账号登录，读取和上传权限在 OpenList 的「用户」页设置。 [OpenList 存储 API](https://openlistteam.github.io/docs/zh/guide/api/admin/storage.html)

使用管理员账号登录节点的 OpenList 网页，进入 **管理 → 设置 → 其他设置**，复制 **Token（令牌）**。在节点的终端中执行以下命令，编辑文件时仅粘贴一行令牌。已有文件可直接编辑。文件应归 root 所有，权限为 `0600`。 [OpenList 令牌说明](https://www.oplist.org/configuration/other)

```sh
sudo test -e /etc/nido/openlist.token ||
  sudo install -o root -g root -m 0600 /dev/null /etc/nido/openlist.token
sudoedit /etc/nido/openlist.token
```

## 发布共享

运行 `sudo /usr/bin/python3 -m nido tui` 打开终端界面。也可以直接使用下面的命令，两种方式任选一种。

### 在终端界面选择目录

用 `Tab` 切换到「Shared directories」。按 `A` 打开目录浏览器。`↑/↓` 移动，`→` 或回车进入目录，`←` 或 Backspace 返回上一级，空格选中高亮目录。也可以进入目录后选「Select this folder」来共享整个当前目录。浏览器列出已挂载盘位和授权的本机目录。选好目录后输入共享 ID 和 OpenList 路径，再用单选菜单选择读写模式。

按本页示例，选中 `media` 盘位后按空格，填写 `localdisk` 和 `/LocalDisk`，选择只读模式。

共享 ID 用于 Nido 管理。它以小写字母开头，最多 32 个字符，其余可用小写字母、数字和连字符。OpenList 路径是客户端看到的位置，例如 `/LocalDisk`。这里的斜杠用于分隔层级。路径需要以单个斜杠开头，不能有空段、`.`、`..`、反斜杠或 `%?#`。`E` 改模式，`S` 重试同步 OpenList，`F` 移除共享。

### 用命令发布整盘

```sh
sudo /usr/bin/python3 -m nido share add localdisk media . /LocalDisk
sudo /usr/bin/python3 -m nido share list
```

上例的 `.` 表示整个盘根，默认只读。只想开放某个目录时，可改用 `share add movies media Movies /Movies`，要求盘上已有 `Movies`。选择的 OpenList 路径不能与已有存储重叠。

## 验证访问和修改权限

确认共享为 `published` 后，按[样本共享](deployment.md#3-建立-webdav-入口并验证)的方式创建一个以对应入口为根路径的 WebDAV 只读账号，用该账号列目录或在播放器中访问。

「Disk slots」中的 `E` 只修改宿主机挂载权限。在「Shared directories」中按 `E` 调整单个入口的权限。要提供读写共享，宿主机挂载、目录权限、共享模式和 WebDAV 账号都需要允许写入。具体命令见[管理共享](commands.md#管理磁盘上的-openlist-共享)。

如果还共享了父目录，子目录的只读设置只约束自己的入口。具体示例见[同一文件通过不同入口访问](configuration.md#同一文件通过不同入口访问)。

## 取消共享与安全拔盘

只想取消共享时，执行 `sudo /usr/bin/python3 -m nido share remove localdisk`，硬盘保持挂载。

拔盘前先结束该盘上的播放和主机写入，再执行下面两条命令。第一条成功，并且第二条不显示挂载记录后，才拔下硬盘。`unmount` 会保留盘位登记。重新插回同一块盘后用 `disk list` 检查恢复情况，必要时运行 `disk mount media`。

```sh
sudo /usr/bin/python3 -m nido disk unmount media
findmnt --mountpoint /mnt/nido-disks/media
```
