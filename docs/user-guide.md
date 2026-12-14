# 使用指南

浏览器和播放器共用同一个私有 HTTPS 入口。使用 Tailscale Serve 时，设备先加入有权访问节点的 Tailscale 网络，再使用部署主机的 `.ts.net` 名称。下文用 `NIDO_HOST` 代表节点的 HTTPS 主机名。

## 浏览文件和播放视频

在浏览器打开 `https://NIDO_HOST/`，使用获准访问目标目录的 OpenList 账号。在播放器内添加 WebDAV 共享，按表填写。

| 字段 | Infuse | Nova Video Player |
| --- | --- | --- |
| 协议 | WebDAV (HTTPS) | `WEBDAVS` |
| 服务器地址 | `NIDO_HOST` | `NIDO_HOST` |
| 端口 | `443` | `443` |
| 路径 | `/dav` | `/dav` |
| 用户名和密码 | 对应共享的 OpenList 只读账号 | 对应共享的 OpenList 只读账号 |

硬盘和阿里云盘分别使用限制在 `/LocalDisk` 和 `/Cloud/Aliyun` 的账号。两个共享都填 `/dav`，账号的根路径决定播放器看到的目录。使用时可以将两条共享分别命名为「本地硬盘」和「阿里云盘」。播放器设置说明见 [Nova 官方 WebDAV 指南](https://github.com/nova-video-player/aos-AVP/blob/nova/faq/faq.md#i-cannot-connect-to-a-webdav-server)。

## 查看节点与磁盘状态

在 Linux 部署主机的 Nido 项目目录运行。浏览文件和播放视频时无需运行这些命令。

```sh
sudo /usr/bin/python3 -m nido node status
sudo /usr/bin/python3 -m nido disk list
sudo /usr/bin/python3 -m nido tui
```

安全拔盘前先停止该盘的播放与宿主机写入。用 `sudo /usr/bin/python3 -m nido disk unmount SLOT` 弹出该盘，确认 `findmnt --mountpoint /mnt/nido-disks/SLOT` 无输出后再拔盘。把 `SLOT` 换成实际盘位名。重新插入已登记的磁盘后，可用 `disk list` 确认自动上线。首次登记和挂载见[部署手册](deployment.md#4-挂载和卸载本地硬盘)，JSON 接口及 TUI 键位见[进阶部署](deployment-advanced.md#nido-命令与终端界面)。

「Disk slots」中的 `E` 只修改宿主机挂载权限。新登记的盘默认不共享。用 TUI 的 `Tab` 打开「Shared directories」，按 `A` 从目录浏览器选取已挂载盘位或管理员已授权的本机目录。在盘位上直接按空格可选择盘根，按 → 或 Enter 进入子目录。选择后填写共享名和 OpenList 路径。用共享页的 `E` 修改该入口的读写模式。比如同一块盘的 `Movies` 可发布为只读 `/Media`，`Backups` 可发布为读写 `/Backup`。首次配置和目录授权命令见[管理磁盘上的 OpenList 共享](deployment-advanced.md#管理磁盘上的-openlist-共享)。

如果还共享了父目录，子目录的只读设置只约束自己的入口。具体示例见[同一文件通过不同入口访问](configuration.md#同一文件通过不同入口访问)。

## 排查访问与播放问题

| 现象 | 先检查 |
| --- | --- |
| 浏览器和播放器都无法连接 | 在同一台设备确认 Tailscale 已连接，再打开 HTTPS 首页。Windows 曾复现系统代理超时、直接访问成功。使用 Clash 时可临时关闭系统代理做对照。 |
| Nova 正常保存共享但打不开远程目录 | 检查已保存快捷方式的协议。现场出现过旧快捷方式保存成 `WebDAV`。删除填错的快捷方式并用 `WEBDAVS` 重新添加，远程访问已恢复。 |
| 只有一个共享打不开 | 检查该共享的只读账号与路径。硬盘账号和阿里云账号分别对应不同目录。 |
| 上传返回 403 或 500 | 先核对账号的 WebDAV 管理和写入权限，再检查共享模式、宿主机模式和目录权限。OpenList v4.2.10 在账号允许上传但共享只读时可能返回 500。 |
| 能列目录，点播放或拖动进度条卡住 | 用同一部片比较从头播放、拖动，以及退出后重进续播。记录播放器、共享、操作和报错，便于核对 WebDAV Range。 |

原版 OpenList 对阿里云盘的重叠读取曾返回 `416`。部署了 fork 补丁的节点在上游并发上限为 1 时会按块释放名额，兼容性测试已确认 Infuse 恢复可用。版本和实测数据见[阿里云盘续播补丁](project-status.md#阿里云盘续播补丁)。
