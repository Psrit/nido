# 隔离环境验证

在独立的测试目录和 Compose 项目中运行，避免复用正式节点的状态卷、账号或 HTTPS 入口。

此模板用于首次验证 OpenList。容器在 Compose 内部网络运行，状态保存在独立命名卷，合成文件目录以只读方式挂载。容器网络仅供受控测试访问。生产 LAN 和 Tailscale 入口的验收见 [Phase 0 计划](phase-0.md)。

## 启动隔离实例

在具备 Docker Compose 的 Linux 主机上进入项目目录。生成合成样本，再按网络条件选择一种启动方式。

```sh
mkdir -p deploy/sample
python3 -c 'from pathlib import Path; Path("deploy/sample/range.bin").write_bytes(bytes(range(256)) * 16)'
```

### 在线启动

```sh
docker compose -f deploy/compose.yaml config --quiet
docker compose -f deploy/compose.yaml up -d --wait
docker compose -f deploy/compose.yaml ps
```

### 离线启动

离线测试时，先[导入 OpenList 镜像](images.md)，启动命令改为以下形式。

```sh
compose() { docker compose -f deploy/compose.yaml -f deploy/compose.offline.yaml "$@"; }
compose config --quiet
compose up -d --wait
compose ps -a
```

## 初始化测试账号

`init-state` 将独立状态卷的根目录设为 UID/GID 1001。OpenList 本身以镜像内的 `openlist` 用户运行。

首次启动后，从部署主机访问该容器在 Compose 网络上的地址和 `5244` 端口。可使用 OpenList 初始化页面，或向 `POST /api/public/init/setup` 提交新建的管理员 `username` 和 `password`。使用管理员账户创建指向 `/mnt/nido-sample` 的 `Local` 存储，逻辑挂载点为 `/Sample`。禁用访客并创建根路径为 `/Sample`、仅有 WebDAV 读权限的媒体账号。该账号的 WebDAV 根路径映射到 `/Sample`。 [OpenList v4.2.10 初始化实现](https://github.com/OpenListTeam/OpenList/blob/v4.2.10/server/handles/setup.go) · [WebDAV 权限说明](https://doc.oplist.org/guide/advanced/webdav)

## 验证 WebDAV 与权限

- Web 首页可响应，管理员能登录，访客无法枚举样本。
- 只读账号向 `/dav/` 发出 `PROPFIND` 获得 `207`，列表包含 `range.bin`。
- 向该文件请求 `Range: bytes=1024-2047` 返回 `206` 和 `Content-Range: bytes 1024-2047/4096`，响应字节与样本一致。
- 只读账号无法上传文件。服务重启后账号与样本挂载仍可使用。

使用启动时的同一组 Compose 文件执行 `stop` 可以暂停实例，执行 `up -d --wait` 恢复。保留命名卷可在容器重建后继续使用现有配置。项目的实际验证结果见 [项目状态](project-status.md)。

## 从 Windows 验证私有访问

通过已有 SSH 登录建立临时本地端口转发。将 `NIDO_SSH_ALIAS` 替换为部署主机已验证主机密钥的 SSH 别名，将 `OPENLIST_CONTAINER` 换成隔离实例的容器名。以下命令适用于只有一个 Compose 网络的隔离实例。重建容器后重新读取地址。

```powershell
$sshOptions = @('-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
    '-o', 'UpdateHostKeys=no', '-o', 'ExitOnForwardFailure=yes')
$nodeSsh = 'NIDO_SSH_ALIAS'
$containerIp = ssh @sshOptions $nodeSsh 'docker inspect OPENLIST_CONTAINER --format "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"'
if ($LASTEXITCODE -ne 0 -or -not $containerIp) { throw 'Cannot resolve the OpenList lab container address' }
$forward = "127.0.0.1:15244:$($containerIp.Trim()):5244"
ssh @sshOptions -N -L $forward $nodeSsh
```

在另一个窗口连接 `http://127.0.0.1:15244/dav/`，使用隔离实例的媒体账号执行上面的读取检查。按 Ctrl+C 关闭隧道后，本机端口应不可访问。

要走 tailnet，先关闭 LAN 隧道。将 `HostName` 设为同一部署主机的 Tailscale IPv4，将 `HostKeyAlias` 设为已验证的 LAN 主机密钥在 `known_hosts` 中的名称，继续使用严格主机密钥校验。

```powershell
ssh @sshOptions -N -L $forward -o "HostName=$nodeTailnetIp" -o "HostKeyAlias=$verifiedHostKeyName" $nodeSsh
```

`$nodeTailnetIp` 可从可信的 `tailscale status` 获取，`$verifiedHostKeyName` 使用同一部署主机的已知密钥名称。使用相同的本机 URL 复测。SSH 仅在 Windows 的回环地址监听，部署主机保留隔离 Compose 配置。这一步验证各网络路径上的 WebDAV，稳定 HTTPS 入口另行验证。

## 配置私有 Tailscale Serve 入口

在基础隔离实例上叠加 `deploy/compose.serve.yaml`。Caddy 在同一 Compose 内部网络中连接 `openlist:5244`，通过仅属主可写的 Unix socket 接收 Serve 请求。HTTPS 由 Tailscale 终止。两个容器均无需发布宿主机 TCP 端口。

```sh
install -d -m 700 deploy/serve-run
export NIDO_SERVE_UID=$(id -u) NIDO_SERVE_GID=$(id -g)
compose() { docker compose -f deploy/compose.yaml -f deploy/compose.serve.yaml "$@"; }
compose config --quiet
compose run --rm --no-deps --entrypoint caddy serve-proxy validate \
  --config /etc/caddy/Caddyfile --adapter caddyfile
compose up -d --no-deps serve-proxy
curl --fail --unix-socket deploy/serve-run/openlist.sock http://localhost/
```

继续使用离线 OpenList 时，`compose` 也需包含 `-f deploy/compose.offline.yaml`。Caddy 可用相同的离线流程处理，使用 `deploy/compose.serve.yaml` 中的索引和目标主机平台，校验后将 `NIDO_SERVE_IMAGE` 设为导入的本地标签。

先用 `tailscale serve status` 检查部署主机上已有的 Serve 配置。获得授权并确认 443 根路径可用后执行以下命令。Linux 上注册 Unix socket 需要主机管理员权限。若 CLI 提示 tailnet 未启用 Serve，先由管理员根据 CLI 的链接完成 HTTPS 授权。

```sh
sudo tailscale serve --bg --https=443 "unix:$PWD/deploy/serve-run/openlist.sock"
tailscale serve status
```

从已授权的 Tailscale 客户端打开 Serve 输出的 `https://…ts.net/`，WebDAV 路径为 `/dav/`。客户端须通过系统信任验证 HTTPS，并复测匿名访问、只读权限和 Range。关闭本次入口时，在确认 443 根路径为本次配置后执行 `sudo tailscale serve --https=443 off`，再用相同的 Compose 文件执行 `stop serve-proxy`。 [Tailscale Serve CLI](https://tailscale.com/docs/reference/tailscale-cli/serve) · [Caddy Unix socket 地址](https://caddyserver.com/docs/conventions#network-addresses)
