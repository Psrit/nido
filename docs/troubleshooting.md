# 状态检查与故障排查

## 查看节点与磁盘状态

在 Linux 部署主机的 Nido 项目目录运行。浏览文件和播放视频时无需运行这些命令。

```sh
sudo /usr/bin/python3 -m nido node status
sudo /usr/bin/python3 -m nido disk list
sudo /usr/bin/python3 -m nido share list
sudo /usr/bin/python3 -m nido tui
```

如果磁盘未上线，先[核对盘位和挂载状态](local-storage.md#登记并挂载硬盘)。如果磁盘在线但共享不可见，检查 `share list` 中对应的入口是否为 `published`。

## 排查访问与播放问题

| 现象 | 先检查 |
| --- | --- |
| 浏览器和播放器都无法连接 | 在同一台设备确认 Tailscale 已连接，再打开 HTTPS 首页。使用 Clash 时可临时关闭系统代理做对照。 |
| Nova 正常保存共享但打不开远程目录 | 检查已保存快捷方式的协议。HTTPS 入口需选择 `WEBDAVS`，可删除填错的快捷方式后重新添加。 |
| 只有一个共享打不开 | 检查该共享的只读账号与路径。硬盘账号和阿里云账号分别对应不同目录。 |
| 上传返回 403 或 500 | 先核对账号的 WebDAV 管理和写入权限，再检查共享模式、宿主机模式和目录权限。OpenList v4.2.10 在账号允许上传但共享只读时可能返回 500。 |
| 能列目录，点播放或拖动进度条卡住 | 用同一部片比较从头播放、拖动，以及退出后重进续播。记录播放器、共享、操作和报错，便于核对 WebDAV Range。 |

阿里云盘从头播放正常、拖动或续播返回 `416` 时，检查节点是否使用原版 OpenList。重叠读取可能触发并发限制，管理员可参考[阿里云盘续播补丁](images.md#构建阿里云盘续播补丁镜像)。
