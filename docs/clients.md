# 浏览器与播放器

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

例如，[本地硬盘](local-storage.md)和[阿里云盘](cloud-storage.md)分别使用限制在 `/LocalDisk` 和 `/Cloud/Aliyun` 的账号。两个共享都填 `/dav`，账号的根路径决定播放器看到的目录。使用时可以将两条共享分别命名为「本地硬盘」和「阿里云盘」。播放器设置说明见 [Nova 官方 WebDAV 指南](https://github.com/nova-video-player/aos-AVP/blob/nova/faq/faq.md#i-cannot-connect-to-a-webdav-server)。
