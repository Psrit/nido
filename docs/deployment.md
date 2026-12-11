# V0.1 隔离实例

此模板用于验证部署主机上的 OpenList。容器在 Compose 内部网络运行，状态保存在独立命名卷，合成文件目录始终只读挂载。容器网络仅供受控测试访问。生产 LAN 和 Tailscale 入口的验收见 [Phase 0 计划](phase-0.md)。

## 启动

在具备 Docker Compose 的 Linux 主机上进入项目目录。生成一次合成样本，再校验和启动 Compose。

```sh
mkdir -p deploy/sample
python3 -c 'from pathlib import Path; Path("deploy/sample/range.bin").write_bytes(bytes(range(256)) * 16)'
docker compose -f deploy/compose.yaml config --quiet
docker compose -f deploy/compose.yaml up -d --wait
docker compose -f deploy/compose.yaml ps
```

`init-state` 将独立状态卷的根目录设为 UID/GID 1001。OpenList 本身以镜像内的 `openlist` 用户运行。

首次启动后，从部署主机访问该容器在 Compose 网络上的地址和 `5244` 端口。可使用 OpenList 初始化页面，或向 `POST /api/public/init/setup` 提交新建的管理员 `username` 和 `password`。使用管理员账户创建指向 `/mnt/nido-sample` 的 `Local` 存储，逻辑挂载点为 `/Sample`。禁用访客并创建根路径为 `/Sample`、仅有 WebDAV 读权限的媒体账号。该账号的 WebDAV 根路径映射到 `/Sample`。 [OpenList v4.2.10 初始化实现](https://github.com/OpenListTeam/OpenList/blob/v4.2.10/server/handles/setup.go) · [WebDAV 权限说明](https://doc.oplist.org/guide/advanced/webdav)

## Docker Hub 不可达时

从能访问 Docker Hub 的机器下载同一固定索引中的 ARM64 镜像，然后通过 SSH 文件传输将归档复制到部署主机。传输后比较源和目标归档的 SHA-256。

```sh
crane pull --platform linux/arm64 \
  'index.docker.io/openlistteam/openlist:v4.2.10@sha256:a014c4d7c9ea4960a57eb22d0541c1753d141016846e8e0f67f3547d573d4547' \
  openlist-arm64.tar
```

在部署主机的项目目录导入并核对镜像，再用离线覆盖配置校验、启动和查看状态。

```sh
set -eu
docker load -i openlist-arm64.tar
image_id=sha256:1781f1255a7816206e77b8475674cb2fc93be1ebbac9d90af7aab3fa8cd12e69
test "$(docker image inspect --format '{{.Id}}/{{.Os}}/{{.Architecture}}' "$image_id")" = "$image_id/linux/arm64"
docker tag "$image_id" nido-local/openlist:v4.2.10-arm64-1781f1255a78
compose() { docker compose -f deploy/compose.yaml -f deploy/compose.offline.yaml "$@"; }
compose config --quiet
compose up -d --wait
compose ps -a
```

## 验收

- Web 首页可响应，管理员能登录，访客无法枚举样本。
- 只读账号向 `/dav/` 发出 `PROPFIND` 获得 `207`，列表包含 `range.bin`。
- 向该文件请求 `Range: bytes=1024-2047` 返回 `206` 和 `Content-Range: bytes 1024-2047/4096`，响应字节与样本一致。
- 只读账号无法上传文件。服务重启后账号与样本挂载仍可使用。

使用启动时的同一组 Compose 文件执行 `stop` 可以暂停实例，执行 `up -d --wait` 恢复。保留命名卷可在容器重建后继续使用现有配置。项目的实际验证结果见 [项目状态](project-status.md)。

## 从 Windows 验证私有访问

通过已有 SSH 登录建立临时本地端口转发。PowerShell 示例假定 `storage-node` 已指向部署主机的 LAN 地址，且已验证主机密钥。先读取当前容器地址，重建容器后需重新读取。

```powershell
$sshOptions = @('-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
    '-o', 'UpdateHostKeys=no', '-o', 'ExitOnForwardFailure=yes')
$containerIp = ssh @sshOptions storage-node 'docker inspect nido-lab-openlist-1 --format "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"'
if ($LASTEXITCODE -ne 0 -or -not $containerIp) { throw 'Cannot resolve the OpenList lab container address' }
$forward = "127.0.0.1:15244:$($containerIp.Trim()):5244"
ssh @sshOptions -N -L $forward storage-node
```

在另一个窗口连接 `http://127.0.0.1:15244/dav/`，使用隔离实例的媒体账号执行上面的读取检查。按 Ctrl+C 关闭隧道后，本机端口应不可访问。

要走 tailnet，先关闭 LAN 隧道。将 `HostName` 设为同一台部署主机的 Tailscale IPv4，将 `HostKeyAlias` 设为已验证的 LAN 主机密钥在 `known_hosts` 中的名称，继续使用严格主机密钥校验。

```powershell
ssh @sshOptions -N -L $forward -o "HostName=$nodeTailnetIp" -o "HostKeyAlias=$verifiedHostKeyName" storage-node
```

`$nodeTailnetIp` 可从可信的 `tailscale status` 获取，`$verifiedHostKeyName` 使用已知的同一台部署主机的密钥名称。使用相同的本机 URL 复测。SSH 仅在 Windows 的回环地址监听，部署主机侧保留隔离 Compose 配置。这一步验证各网络路径上的 WebDAV，稳定 HTTPS 入口需另行验证。
