# 部署手册

按本页可把一台 Linux 主机初始化成私有 WebDAV 节点。先启动服务并验证一个样本共享，再按需接入本地硬盘和云盘。示例使用 Tailscale Serve 提供私有 HTTPS。

> **已有实验节点升级前请先检查整盘共享。** 当前版本只发布显式登记的共享。若节点仍自动发布盘根，直接替换启动脚本可能使原有 WebDAV 入口失效。请先备份节点配置和 OpenList 状态，记录存储 ID、路径与权限，再单独安排迁移。下文的首次初始化步骤不会转换旧存储。新节点需要共享整个盘时，在目录浏览器中选中盘位后按空格，或在[配置文件](configuration.md)中指定盘根。

## 1. 准备主机

准备一台有 systemd 的 Linux 主机，安装 Docker Engine、Compose v2、Python 3.11 或更新版本、`curl` 和 Tailscale。用有 `sudo` 权限、能直接访问系统 Docker 的普通账号登录。

```sh
/usr/bin/python3 --version
docker info >/dev/null
docker compose version
tailscale status
```

确认部署主机和用于验收的客户端已加入同一个有权访问该节点的 Tailscale 网络。部署主机无法从 Docker Hub 拉取时，先按[离线准备镜像](deployment-advanced.md#docker-hub-不可达时)导入对应平台的 OpenList 和 Caddy 镜像，然后使用其中的离线配置初始化节点。

获取与本手册对应的 Nido 源码，并放在打算长期保留的目录。用 Git 下载时，将 `NIDO_REF` 替换为包含本手册的分支或版本标签。已有源码时直接进入仓库根目录。

```sh
git clone --branch NIDO_REF https://github.com/Psrit/nido.git nido
cd nido
```

## 2. 初始化并启动节点

下面是可以联网拉取镜像的首次安装示例。创建一个合成文件用于验收，然后下载启动所需的固定版本镜像。初始化会安装系统服务，并将当前目录登记为节点项目目录。

```sh
mkdir -p deploy/sample
/usr/bin/python3 - <<'PY'
from pathlib import Path

sample = Path("deploy/sample/range.bin")
if not sample.exists():
    sample.write_bytes(bytes(range(256)) * 16)
PY

export NIDO_SERVE_UID="$(id -u)" NIDO_SERVE_GID="$(id -g)"
docker compose -f deploy/compose.yaml -f deploy/compose.serve.yaml config --quiet
docker compose -f deploy/compose.yaml -f deploy/compose.serve.yaml pull openlist serve-proxy

sudo /usr/bin/python3 -m nido node init --project-dir "$PWD" --operator "$(id -un)" --no-start
```

如果这台主机要接入云盘，用 `sudoedit /etc/nido/boot.env` 加入 `NIDO_CLOUD_EGRESS=yes`，再启动服务。只用本地存储时，可直接启动。

```sh
sudo systemctl enable --now nido-boot.service nido-disk-refresh.timer
sudo /usr/bin/python3 -m nido node status
curl --fail --noproxy '*' --unix-socket deploy/serve-run/openlist.sock http://localhost/ -o /dev/null
```

通过 `node status` 确认启动服务和磁盘计时器均处于活动状态，最后一个命令应成功退出。开机恢复机制请参阅[进阶部署](deployment-advanced.md#开机自动恢复)。

初始化会创建或保留 `/etc/nido/nido.toml`。可以继续按下文逐项操作，或按[配置管理](configuration.md)通过 TOML 批量配置盘位和共享。

## 3. 建立 WebDAV 入口并验证

先查看已有 Serve 配置。确认有权使用该主机的 HTTPS 根路径且 `/` 未被占用，再注册 Nido 入口。如果 Tailscale 提示需要授权 HTTPS，请由 tailnet 管理员完成授权。[Tailscale Serve 命令说明](https://tailscale.com/docs/reference/tailscale-cli/serve)

```sh
tailscale serve status
sudo tailscale serve --bg --https=443 "unix:$PWD/deploy/serve-run/openlist.sock"
tailscale serve status
```

1. 在已连接 Tailscale 的客户端打开输出的 HTTPS 地址，完成 OpenList 首次设置并创建管理员。
2. 在 OpenList 管理页停用访客。在「存储」中添加 `Local`，挂载路径填 `/Sample`，根目录填 `/mnt/nido-sample`。打开该共享应看到 `range.bin`。
3. 在「用户」中创建专用媒体账号，根路径设为 `/Sample`，只授予 WebDAV 读取权限。播放器使用这个账号连接同一主机的 HTTPS `443` 端口，路径填 `/dav`。[OpenList WebDAV 权限说明](https://doc.oplist.org/guide/advanced/webdav)

也可以在客户端终端发起一次列目录请求。把 `NIDO_HOST` 和 `YOUR_WEBDAV_USER` 换成 Serve 输出的主机名和刚创建的用户名，`curl` 会提示输入密码。预期输出 `HTTP 207`。

```sh
curl --user 'YOUR_WEBDAV_USER' --request PROPFIND --header 'Depth: 1' \
  --silent --show-error --output /dev/null --write-out 'HTTP %{http_code}\n' \
  https://NIDO_HOST/dav/
```

## 4. 挂载和卸载本地硬盘

接入一块 ext4 或 NTFS 硬盘。用 `disk scan` 找到目标分区的文件系统和 UUID，核对后登记为盘位 `media`。下面以 NTFS 为例，ext4 磁盘把 `ntfs` 换成 `ext4`。已经被其他工具挂载的磁盘，应先从原工具正常卸载。NTFS 盘需要主机安装 NTFS-3G。

```sh
sudo /usr/bin/python3 -m nido disk scan
sudo /usr/bin/python3 -m nido disk register media FILE_SYSTEM_UUID ntfs --mode ro
sudo /usr/bin/python3 -m nido disk mount media
sudo /usr/bin/python3 -m nido disk list
```

在 `disk list` 中确认 `media` 为 `online`，宿主机模式为 `ro`。此时盘只挂载到宿主机。若要提供 WebDAV，先[配置管理令牌](deployment-advanced.md#为-nido-配置-openlist-管理令牌)，再发布需要的目录。

```sh
sudo /usr/bin/python3 -m nido share add localdisk media . /LocalDisk
sudo /usr/bin/python3 -m nido share list
```

上例的 `.` 表示整个盘根，默认只读。只想开放某个目录时，可改用 `share add movies media Movies /Movies`，要求盘上已有 `Movies`。选择的 OpenList 路径不能与已有存储重叠。

确认共享为 `published` 后，按样本共享的方式创建一个以对应入口为根路径的 WebDAV 只读账号，用该账号列目录或在播放器中访问。只想取消共享时，执行 `sudo /usr/bin/python3 -m nido share remove localdisk`，硬盘保持挂载。

拔盘前先结束该盘上的播放和主机写入，再执行下面两条命令。第一条成功，并且第二条不显示挂载记录后，才拔下硬盘。`unmount` 会保留盘位登记。重新插回同一块盘后用 `disk list` 检查恢复情况，必要时运行 `disk mount media`。

```sh
sudo /usr/bin/python3 -m nido disk unmount media
findmnt --mountpoint /mnt/nido-disks/media
```

## 5. 挂载和卸载云盘

云盘在 OpenList 管理页挂载。如果第 2 步还未启用云盘出站，在 `/etc/nido/boot.env` 加入 `NIDO_CLOUD_EGRESS=yes`，再运行 `sudo systemctl restart nido-boot.service`。现有 WebDAV 连接会短暂中断。

1. 登录 OpenList 管理页，进入「存储」并添加网盘对应的驱动。以阿里云盘为例，选择 `AliyundriveOpen`，挂载路径填 `/Cloud/Aliyun`。按驱动文档完成授权，选择要共享的盘类型和目录。[阿里云盘驱动说明](https://pages.doc.oplist.org/guide/drivers/aliyundrive_open)
2. 保存后从网页打开该挂载路径，确认能列出文件。用 WebDAV 播放时，按需将该存储的 WebDAV 策略设为本机代理。[OpenList 存储设置](https://doc.oplist.org/guide/drivers/common)
3. 创建一个根路径为 `/Cloud/Aliyun` 的 WebDAV 只读账号。用它连接相同的 `https://NIDO_HOST/dav/`，先列目录，再验证播放、拖动和退出续播。不同网盘各用自己的挂载路径和账号。

要暂时卸下云盘，先结束正在播放的文件，再在 OpenList「存储」列表中禁用该条目。原配置会保留，想重新挂载时启用同一条目并复查目录。长期退役时，可在确认后删除对应的 OpenList 存储配置。网盘授权的撤销在网盘侧单独管理。

## 后续操作

- [使用指南](user-guide.md)有 Infuse、Nova 的字段填写和常见故障排查。
- [进阶部署](deployment-advanced.md)有离线镜像、升级回退、隔离验证和节点命令参考。
- [项目状态](project-status.md)记录了已实际验证的主机、网盘、播放和拔插结果。
