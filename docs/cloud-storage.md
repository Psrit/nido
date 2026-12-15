# 云盘接入与停用

## 启用出站访问

云盘在 OpenList 管理页挂载。如果[初始化节点](deployment.md#2-初始化并启动节点)时还未启用云盘出站，在 `/etc/nido/boot.env` 加入 `NIDO_CLOUD_EGRESS=yes`，再运行 `sudo systemctl restart nido-boot.service`。现有 WebDAV 连接会短暂中断。

该设置仅为 OpenList 增加出站网络。Caddy 继续使用内部网络和 Unix socket，云盘授权信息由 OpenList 保存。

## 挂载阿里云盘

1. 登录 OpenList 管理页，进入「存储」并添加网盘对应的驱动。以阿里云盘为例，选择 `AliyundriveOpen`，挂载路径填 `/Cloud/Aliyun`。按驱动文档完成授权，选择要共享的盘类型和目录。[阿里云盘驱动说明](https://pages.doc.oplist.org/guide/drivers/aliyundrive_open)
2. 保存后从网页打开该挂载路径，确认能列出文件。用 WebDAV 播放时，按需将该存储的 WebDAV 策略设为本机代理。[OpenList 存储设置](https://doc.oplist.org/guide/drivers/common)
3. 创建一个根路径为 `/Cloud/Aliyun` 的 WebDAV 只读账号。用它连接相同的 `https://NIDO_HOST/dav/`，先列目录，再验证播放、拖动和退出续播。不同网盘各用自己的挂载路径和账号。

客户端的协议和路径见[浏览器与播放器](clients.md)。遇到续播失败时，先[检查播放问题](troubleshooting.md#排查访问与播放问题)。

## 停用与移除

要暂时卸下云盘，先结束正在播放的文件，再在 OpenList「存储」列表中禁用该条目。原配置会保留，想重新挂载时启用同一条目并复查目录。长期退役时，可在确认后删除对应的 OpenList 存储配置。网盘授权的撤销在网盘侧单独管理。
