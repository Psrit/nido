# 安装与快速上手

按本页可把一台 Linux 主机初始化成私有 WebDAV 节点。先启动服务并验证一个样本共享，再按需接入本地硬盘和云盘。示例使用 Tailscale Serve 提供私有 HTTPS。

> 已有自动共享整盘的实验节点？请先阅读[迁移注意事项](deployment-advanced.md#迁移注意事项)，避免原有入口失效。

## 1. 准备主机

准备一台有 systemd 的 Linux 主机，安装 Docker Engine、Compose v2、Python 3.11 或更新版本、`curl` 和 Tailscale。用有 `sudo` 权限、能直接访问系统 Docker 的普通账号登录。

```sh
/usr/bin/python3 --version
docker info >/dev/null
docker compose version
tailscale status
```

确认部署主机和用于验收的客户端已加入同一个有权访问该节点的 Tailscale 网络。部署主机无法从 Docker Hub 拉取时，先按[离线准备镜像](images.md#docker-hub-不可达时)导入对应平台的 OpenList 和 Caddy 镜像，然后使用其中的离线配置初始化节点。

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

通过 `node status` 确认启动服务和磁盘计时器均处于活动状态，最后一个命令应成功退出。开机恢复机制请参阅[开机自动恢复](commands.md#开机自动恢复)。

初始化会创建或保留 `/etc/nido/nido.toml`。可以在[使用指南](user-guide.md)中选择要接入的存储，或按[配置管理](configuration.md)通过 TOML 批量配置盘位和共享。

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

## 接入自己的文件

确认能看到 `range.bin` 后，选择[共享本地硬盘](local-storage.md)或[接入云盘](cloud-storage.md)。如果想先试播，可参考[浏览器与播放器](clients.md)配置客户端，换用包含视频文件的共享账号。
