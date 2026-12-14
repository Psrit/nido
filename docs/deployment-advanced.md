# 进阶部署

[部署手册](deployment.md)覆盖首次安装与日常挂载。本页用于离线安装、构建和切换镜像、迁移已有节点、验证网络和查询命令接口。

## 部署环境与运行结构

选择具备 Docker Engine 和 Compose v2 的 Linux 主机。在线部署从固定的多架构镜像索引选择主机支持的平台。离线部署时，按目标主机的平台拉取并核对镜像。若使用自动开机和磁盘管理功能，节点还需要 systemd、Python 3.11 或更新版本和本地管理员权限。实机验证环境见[项目状态](project-status.md)。

OpenList 通过命名卷保存配置与状态。启用 Tailscale 私有入口时，Serve 经 Unix socket 把请求交给 Caddy，再由 Caddy 经内部网络转发给 OpenList。该配置不发布宿主机端口。云盘接入需要为 OpenList 增加出站网络。

安装节点管理功能后，启动和周期性磁盘检查分别由 `nido-boot.service` 和 `nido-disk-refresh.timer` 管理。实际硬盘按盘位校验后发布只读出口，阿里云盘由 OpenList 独立配置为 `/Cloud/Aliyun`。播放器设置见[使用指南](user-guide.md)。

## V0.1 隔离实例

此模板用于首次验证 OpenList。容器在 Compose 内部网络运行，状态保存在独立命名卷，合成文件目录以只读方式挂载。容器网络仅供受控测试访问。生产 LAN 和 Tailscale 入口的验收见 [Phase 0 计划](phase-0.md)。

### 启动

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

在能访问 Docker Hub 的机器上，从 `deploy/compose.yaml` 里的固定索引下载与部署主机匹配的镜像。下面以 `linux/amd64` 为例，ARM64 主机使用 `linux/arm64`。记录所选平台的镜像 ID，它对应平台清单中的配置摘要。 [crane manifest](https://github.com/google/go-containerregistry/blob/main/cmd/crane/doc/crane_manifest.md)

```sh
platform=linux/amd64
image_ref='docker.io/openlistteam/openlist:v4.2.10@sha256:a014c4d7c9ea4960a57eb22d0541c1753d141016846e8e0f67f3547d573d4547'
crane manifest --platform "$platform" "$image_ref" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["config"]["digest"])'
crane pull --platform "$platform" "$image_ref" openlist-image.tar
sha256sum openlist-image.tar > openlist-image.tar.sha256
```

将镜像和 SHA-256 文件复制到部署主机的项目目录。设置与下载时一致的平台和记录下的镜像 ID，再导入并校验。离线覆盖配置从 `NIDO_OPENLIST_IMAGE` 选择本地镜像。

```sh
set -eu
platform=linux/amd64
image_id='sha256:YOUR_IMAGE_CONFIG_DIGEST'
sha256sum --check openlist-image.tar.sha256
docker load -i openlist-image.tar
test "$(docker image inspect --format '{{.Id}}/{{.Os}}/{{.Architecture}}' "$image_id")" = "$image_id/$platform"
short_id=$(printf '%s' "${image_id#sha256:}" | cut -c1-12)
export NIDO_OPENLIST_IMAGE="nido-local/openlist:v4.2.10-${platform#linux/}-$short_id"
docker tag "$image_id" "$NIDO_OPENLIST_IMAGE"
compose() { docker compose -f deploy/compose.yaml -f deploy/compose.offline.yaml "$@"; }
compose config --quiet
compose up -d --wait
compose ps -a
```

初始化离线节点时，还要按[私有 Tailscale Serve 入口](#配置私有-tailscale-serve-入口)准备 Caddy 本地镜像。回到[部署手册的初始化步骤](deployment.md#2-初始化并启动节点)，保留创建样本文件的命令，跳过在线拉取，并用下面的命令代替 `node init`。把 `YOUR_LOCAL_CADDY_IMAGE` 换成导入的 Caddy 标签。

```sh
sudo /usr/bin/python3 -m nido node init --project-dir "$PWD" --operator "$(id -un)" \
  --offline --serve-image YOUR_LOCAL_CADDY_IMAGE --no-start
```

启动前，在 `/etc/nido/boot.env` 设置 `NIDO_OPENLIST_IMAGE` 为刚导入的本地标签，再按部署手册启动服务和注册入口。

## 构建阿里云盘续播补丁镜像

OpenList 补丁保存在 `Psrit/OpenList` 的 `codex/nido-aliyun-infuse` 分支。构建脚本固定源码提交、Go 1.27.3 和 OpenList 前端 v4.2.10 的归档摘要。使用临时目录从固定提交编译 Linux ARM64 程序，输出独立的 Docker 构建目录。若已有校验过的前端归档，可将其绝对路径设为 `NIDO_OPENLIST_FRONTEND_ARCHIVE`。 [OpenList fork](https://github.com/Psrit/OpenList/tree/codex/nido-aliyun-infuse)

```sh
git clone --branch codex/nido-aliyun-infuse https://github.com/Psrit/OpenList.git openlist-fork
bash deploy/build-openlist-aliyun.sh openlist-fork /tmp/nido-openlist-aliyun-build
```

以下构建配方针对 Linux ARM64。把构建目录复制到已导入原版 ARM64 镜像的构建主机。先校验归档和基础镜像，再构建补丁镜像并保留生成的镜像 ID。

```sh
cd /tmp/nido-openlist-aliyun-build
sha256sum --check SHA256SUMS
base=nido-local/openlist:v4.2.10-arm64-1781f1255a78
test "$(docker image inspect --format '{{.Id}}/{{.Os}}/{{.Architecture}}' "$base")" = \
  'sha256:1781f1255a7816206e77b8475674cb2fc93be1ebbac9d90af7aab3fa8cd12e69/linux/arm64'
revision=$(cat revision)
short_revision=$(cut -c1-12 revision)
image="nido-local/openlist:v4.2.10-nido-$short_revision-arm64"
docker build --platform linux/arm64 --network none --build-arg "OPENLIST_REVISION=$revision" \
  --iidfile image.id --tag "$image" .
docker run --rm --network none "$image" /opt/openlist/openlist version
```

使用独立 Compose 项目和新状态卷先验收补丁。正式节点启用 `NIDO_OFFLINE=yes` 时，可通过支持镜像选择的 `boot.sh` 在 `/etc/nido/boot.env` 设置 `NIDO_OPENLIST_IMAGE`。使用手动 Compose 或仍通过 Compose 项目配置读取变量的安装，可在首个 Compose 文件的目录 `deploy/` 下使用本地 `.env`，并用实际启动命令确认生效。切换与回退均校验 `config --quiet` 和 `config --images`。回退时将 `NIDO_OPENLIST_IMAGE` 指回该主机上之前核对过的本地镜像。切换及回退时只重建 OpenList，保留原状态卷。

## 验收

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

## 只读接入本地硬盘

先在 Linux 部署主机上按文件系统 UUID 只读挂载硬盘。使用 NTFS-3G 时首次挂载加 `ro,norecover`。确认挂载点是目标磁盘后，为挂载点启用内核的 `nosymfollow`，避免 OpenList 沿硬盘中的符号链接读取盘外路径。

```sh
sudo mount -i -o remount,bind,ro,nosymfollow,nodev,nosuid,noexec /mnt/nido/disk
findmnt --mountpoint /mnt/nido/disk -no SOURCE,FSTYPE,OPTIONS
```

在启动 OpenList 前，用现场的 UUID 替换下面的占位值，再核对精确挂载点和设备。该脚本只返回给 Compose 用的挂载标识。它拒绝普通目录、错误 UUID、内嵌挂载和缺少只读或 `nosymfollow` 的挂载。主机特定的 UUID 和实际配置值留在部署环境。

```sh
export NIDO_LOCALDISK_MOUNT=/mnt/nido/disk
if NIDO_LOCALDISK_IDENTITY=$(sh deploy/localdisk-identity.sh 'FILE_SYSTEM_UUID' "$NIDO_LOCALDISK_MOUNT"); then
  export NIDO_LOCALDISK_IDENTITY
  docker compose -f deploy/compose.yaml -f deploy/compose.localdisk.yaml config --quiet &&
    docker compose -f deploy/compose.yaml -f deploy/compose.localdisk.yaml up -d --no-deps openlist
fi
```

已有离线镜像或 Serve 代理时，继续使用启动时的 Compose 文件和变量，并把 `deploy/compose.localdisk.yaml` 追加在最后。容器从自身的 `/proc/self/mountinfo` 复核实际 bind，验证后才在临时内存文件系统中提供 `/run/nido-localdisk/disk`。挂载由独立的只读 bind 固定，变更磁盘后需重新核验并重建 OpenList。

在管理员界面添加 `Local` 存储，逻辑路径用 `/LocalDisk`，根目录用 `/run/nido-localdisk/disk`。关闭该存储的缩略图、目录大小统计和索引。文件账号可限制到 `/LocalDisk`，只授予 WebDAV 读取权限。缺盘时用原来的 Compose 文件重建 OpenList，暂不叠加硬盘配置，其余存储可继续服务。重建完成并确认容器已不再绑定硬盘后，再在主机上卸载。 [Ubuntu 挂载手册](https://manpages.ubuntu.com/manpages/noble/man8/mount.8.html) · [Docker bind mount 文档](https://docs.docker.com/engine/storage/bind-mounts/)

## 开机自动恢复

Linux 上可用 `nido-boot.service` 接管已有 Compose 实例的开机启动。该单元在 Docker 启动后按 UUID 等待 NTFS 设备，最多等待 10 秒。硬盘通过身份和只读检查时才绑定到 OpenList。缺盘、错盘、挂载失败或容器无法验证绑定时，单元启动不带硬盘的 Compose 配置，既有 `/LocalDisk` 无法读取，样本共享仍可使用。服务关闭时先停容器，再正常卸载由该单元挂载的卷。已存在的手动挂载由其原管理方式负责卸载。

在部署主机上用 `deploy/boot.env.example` 填写现场值。迁移已有实例时，项目名、目录与用户须和当前实例一致，才能沿用容器、状态卷及 Serve socket。离线部署先导入与主机平台匹配的镜像，启用 `NIDO_OFFLINE=yes`，并设置 OpenList 和 Caddy 的本地标签。Serve 的路由由现有 `tailscaled` 配置负责。

```sh
sudo install -d -m 0755 /opt/nido-boot /etc/nido
sudo install -m 0644 deploy/boot.sh deploy/localdisk-identity.sh /opt/nido-boot/
sudo install -m 0600 /path/to/local-boot.env /etc/nido/boot.env
sudo install -m 0644 deploy/nido-boot.service deploy/nido-disk-refresh.service \
  deploy/nido-disk-refresh.timer /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/nido-boot.service \
  /etc/systemd/system/nido-disk-refresh.service /etc/systemd/system/nido-disk-refresh.timer
sudo systemctl daemon-reload
sudo systemctl enable --now nido-boot.service
sudo systemctl enable --now nido-disk-refresh.timer
```

从早期版本升级时，安装后重启 `nido-boot.service` 一次，再启用刷新计时器。计时器每隔约 10 秒检查设备。接回原盘后，Nido 校验 UUID 和内核设备代次，使用 `ro,norecover` 挂载并确认保留 `nosymfollow`。绑定变化时只重建 OpenList，Tailscale Serve 和 Caddy 继续运行。出现错误或错盘时 `/LocalDisk` 保持离线。 [systemd 计时器](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)

OpenList 重建期间，正在进行的网页请求、WebDAV 访问和播放可能短暂中断。实物验证时，浏览器在恢复后提示重新登录。

用 `systemctl status nido-boot.service`、`systemctl list-timers nido-disk-refresh.timer` 和 `journalctl -b -u nido-boot.service` 检查状态，再从 Tailscale 客户端验收网页、`/Sample` 和 `/LocalDisk`。做拔插验收时，先 `sudo systemctl stop nido-boot.service`，并用 `findmnt --mountpoint /mnt/nido/disk` 确认已卸载，再拔盘。缺盘时执行 `sudo systemctl start nido-boot.service`，等 `/Sample` 恢复后接回硬盘，观察计时器自动恢复。停止期间，计时器不会启动 Nido。回到手动模式时，先停用计时器和开机服务，再按原 Compose 启动步骤恢复。 [systemd 服务启动和关闭顺序](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html) · [Compose 启动验证](https://docs.docker.com/reference/cli/docker/compose/up/)

### 多盘与热插拔

多盘模式使用 Python 3、Linux 挂载传播和同一个刷新计时器。新的部署和旧版迁移可用下文的 `nido node init`。手动安装时，先停止旧版服务并确认旧磁盘挂载已卸载，再更新项目内的 Compose 文件，安装新的 `boot.sh`、`disks.py` 和 `nido-boot.service`。把 `deploy/disks.conf.example` 复制到 `/etc/nido/disks.conf` 并填写实际配置。两个配置文件由 root 管理，建议权限为 `0600`。在 `boot.env` 里设置 `NIDO_DISKS_CONFIG=/etc/nido/disks.conf`，然后 `daemon-reload` 并启动服务和计时器。运行期间用命令管理盘位，计时器会读取登记变更。切换部署模式需要重建 OpenList 一次，之后插盘和逐盘卸载由宿主机处理。

```sh
sudo install -m 0644 deploy/disks.py /opt/nido-boot/disks.py
sudo install -m 0600 deploy/disks.conf.example /etc/nido/disks.conf
```

每行填写四列，依次是盘位名、文件系统 UUID、文件系统类型（`ntfs` 或 `ext4`）和宿主机挂载模式（`ro` 或 `rw`）。先用 `ro` 接入真实盘，再为获准写入的盘位设置 `rw`。宿主机路径为 `/mnt/nido-disks/<盘位>`。挂载为 `rw` 仍遵循宿主机的文件权限。已由其他工具挂载的磁盘应先从对应工具正常卸载，再交给 Nido 管理。

在 OpenList 为每块盘添加独立的本地存储，根目录填写 `/run/nido-localdisk/<盘位>`，关闭缓存（缓存过期设为 `0`）、目录大小统计和索引。沿用盘位名 `disk` 可保留原来的 `/LocalDisk` 根目录和账号配置。缺盘时该盘位无法列出文件。OpenList 只收到逐盘准备完成的只读挂载，保留 `nosymfollow`。 [OpenList 通用存储设置](https://openlistteam.github.io/OpenList-Docs/guide/drivers/common) · [Linux 挂载传播](https://docs.kernel.org/filesystems/sharedsubtree.html)

安全拔盘时先停止该盘上的宿主机写入和播放。运行下面的命令，把 `backup` 换成所需盘位。命令成功后确认 `findmnt` 无输出，再物理拔盘。计时器会在同一设备连接期间保持盘位离线，重新插入后自动接回。服务停止或重新启动会清除本次弹出状态。

```sh
sudo /usr/bin/python3 -m nido disk unmount backup
findmnt --mountpoint /mnt/nido-disks/backup
```

### Nido 命令与终端界面

从可信的项目检出目录在 Linux 节点运行，以 `sudo` 获得本地管理权限。Python 3.11 或更新版本即可运行。

```sh
sudo /usr/bin/python3 -m nido node init --project-dir "$PWD" --operator YOUR_LINUX_USER
sudo /usr/bin/python3 -m nido tui
```

初始化安装 systemd 单元和磁盘管理脚本，并启动 OpenList、Caddy 和刷新计时器。服务复用本地镜像，按上文的 Compose 安装说明预先准备镜像。使用预载镜像的节点可传入 `--offline --serve-image YOUR_LOCAL_CADDY_IMAGE`。用 `--no-start` 可仅安装配置和单元。旧节点从包含新版部署文件的同一项目目录运行 `node init --migrate-legacy`，将原盘以只读方式保留为 `disk`。迁移期间 OpenList 会短暂离线。已配置节点会保留其项目、镜像设置和磁盘登记。

需要独立的 `nido` 可执行文件时，可以用 `uv pip install --python /opt/nido-cli/bin/python .` 安装到已创建的 root 管理虚拟环境，随后运行 `sudo /opt/nido-cli/bin/nido`。

节点管理命令在本地 Linux 节点运行。零块、一块和多块盘采用相同接口。配置文件、删除保护及诊断退出码见[配置管理](configuration.md)。

| 命令 | 行为 |
| --- | --- |
| `nido node status` | 查看部署、开机服务和计时器状态。 |
| `nido config validate [FILE]` | 离线验证 TOML 结构、路径和权限约束。 |
| `nido doctor` | 检查服务、挂载、共享和期望配置差异。 |
| `nido plan` | 只读预览操作顺序与阻塞原因。 |
| `nido apply [--yes] [--prune]` | 确认后应用配置并复查结果。删除登记另需 `--prune`。 |
| `nido disk scan` | 显示 ext4 或 NTFS 设备的 UUID、容量与现有挂载点。 |
| `nido disk register SLOT UUID FILESYSTEM [--mode MODE]` | 保存盘位，模式可选 `ro` 或 `rw`，默认只读。已连接且空闲的设备由计时器挂载。 |
| `nido disk list` | 逐盘显示设备、宿主机挂载、OpenList 只读出口和最近错误。 |
| `nido disk mount SLOT` | 立即挂载指定盘并发布只读出口，也可撤销本次弹出。 |
| `nido disk unmount SLOT` | 先撤下该盘的所有出口，再正常卸载宿主机挂载，保留登记。 |
| `nido disk forget SLOT` | 安全卸载并删除该盘位登记。 |
| `nido disk mode SLOT ro\|rw` | 安全卸载并切换宿主机模式。如果已挂载的盘拒绝新模式，恢复原来的模式并重新挂载。磁盘有读写共享时，先将相应共享改为只读。 |

脚本可在子命令前加 `--json`。例如 `sudo /usr/bin/python3 -m nido --json disk list`，成功包含 `version`、`command`、`ok` 和 `data`，操作失败时退出码为 `1`，并在 `error` 中返回代码与消息。成功的退出码为 `0`，命令参数错误为 `2`。命令和 TUI 退出后服务继续运行。

TUI 顶部显示「Disk slots」「Devices」「Shared directories」三个标签。按 `Tab` 切换标签，用 `↑/↓` 移动。每个标签可按 `H` 查看对应按键说明，再按 `H` 或 `Esc` 返回。磁盘页用 `A` 登记，`M` 挂载，`U` 弹出，`F` 删除登记，`E` 更改宿主机模式，`I` 初始化。`R` 刷新，`Q` 退出。输入时可按 `Esc` 取消，`Ctrl+U` 清空字段。

### 管理磁盘上的 OpenList 共享

共享可来自已挂载的磁盘，也可来自节点管理员显式授权的本机目录。每个共享有自己的 OpenList 路径和挂载模式。共享默认只读，要开放读写时，来源必须允许读写，底层文件系统也必须以 `rw` 挂载，并允许 OpenList 的 Linux 用户访问对应目录。已存在的整盘只读出口仍可沿用。

升级现有节点时，从包含新版部署文件的节点项目目录执行 `sudo /usr/bin/python3 -m nido node init --no-start` 更新启动脚本，再安排一次 `sudo systemctl restart nido-boot.service`。重启会中断正在运行的播放和传输。新节点初始化时会自动安装共享的 Compose 配置。手动运行 Compose 时，在多盘配置上追加 `deploy/compose.shares.yaml`，并设置 `NIDO_SHARE_EXPORTS` 指向该节点的 `disks/shares` 运行目录。

#### 为 Nido 配置 OpenList 管理令牌

在 TUI 或 CLI 中新增共享时，Nido 会通过本机 Unix socket 调用 OpenList 的管理 API，创建对应的存储条目。例如，把盘位里的 `backup` 发布为 `/Backup` 时，Nido 用此令牌向 OpenList 取得创建该条目的权限。Nido 同步或移除自己管理的条目时也会用到它。WebDAV 客户端仍用各自的账号登录，读取和上传权限在 OpenList 的「用户」页设置。 [OpenList 存储 API](https://openlistteam.github.io/docs/zh/guide/api/admin/storage.html)

使用管理员账号登录节点的 OpenList 网页，进入 **管理 → 设置 → 其他设置**，复制 **Token（令牌）**。在节点的终端中执行以下命令，编辑文件时仅粘贴一行令牌。已有文件可直接编辑。文件应归 root 所有，权限为 `0600`。 [OpenList 令牌说明](https://www.oplist.org/configuration/other)

```sh
sudo test -e /etc/nido/openlist.token ||
  sudo install -o root -g root -m 0600 /dev/null /etc/nido/openlist.token
sudoedit /etc/nido/openlist.token
```

#### 从主机磁盘发布共享

在节点终端访问磁盘时，使用绝对路径 `/mnt/nido-disks/SLOT`，将 `SLOT` 替换为 TUI 显示的盘位名。用 `findmnt --mountpoint /mnt/nido-disks/SLOT` 确认磁盘已挂在该路径。创建测试目录前还需确认挂载为 `rw`，并使用具有目录写权限的 Linux 用户。

以下示例要求 `disk` 已挂载，目录 `Movies` 与 `Backups` 已在盘上建立。

```sh
sudo /usr/bin/python3 -m nido share add media disk Movies /Media
sudo /usr/bin/python3 -m nido share add backup disk Backups /Backup --mode rw
sudo /usr/bin/python3 -m nido share list
sudo /usr/bin/python3 -m nido share mode backup ro
```

共享状态里的 `published` 表示目录已经发布，`offline` 表示当前不可访问。添加时如报告 `needs sync`，解决令牌、目录权限或 OpenList 连接问题后运行 `nido share sync NAME`。卸盘时先撤下各共享出口，配置保留以便重接后恢复。若打开的文件使内核报告挂载忙，请关闭相关文件后重试改权限或弹出。

用 `nido share remove NAME` 移除 Nido 登记和对应 OpenList 条目，保留盘上的文件。如果 OpenList 删除失败，共享保持离线，恢复 API 后可重试移除。盘位仍有共享时，需要先处理共享才能删除盘位登记。

节点管理员可以通过 CLI 授权或撤销本机目录。例如，授权已存在的专用目录 `/srv/backups`：

```sh
sudo nido share allow-root backups /srv/backups --mode rw
sudo nido share sources
sudo nido share browse local backups
sudo nido share add backup backups laptop /Backup/Laptop --source local --mode rw
sudo nido share revoke-root backups
```

`allow-root` 只登记可选范围，不会创建 OpenList 共享。默认最大权限为只读。上例的 `laptop` 必须是现有子目录。撤销权限时，Nido 先撤下该来源的共享出口，保留共享登记和文件。如果有文件仍在使用，撤销命令会报忙，关闭文件后可重试。授权目录被替换后，共享保持离线，管理员可以重新核对并授权同一路径。目录浏览和发布均拒绝符号链接、上级路径和来源下的额外挂载点。

在 TUI 的共享页按 `A` 打开目录浏览器。`↑/↓` 移动，`→` 或回车进入目录，`←` 或 Backspace 返回上一级，空格选中高亮目录。也可以进入目录后选「Select this folder」来共享整个当前目录。浏览器列出已挂载盘位和授权的本机目录。选好目录后输入共享 ID 和 OpenList 路径，再用单选菜单选择读写模式。

共享 ID 用于 Nido 管理，例如 `backup-laptop`。它以小写字母开头，最多 32 个字符，其余可用小写字母、数字和连字符。OpenList 路径是客户端看到的位置，例如 `/Backup/Laptop`。这里的斜杠用于分隔层级。路径需要以单个斜杠开头，不能有空段、`.`、`..`、反斜杠或 `%?#`。`E` 改模式，`S` 重试同步 OpenList，`F` 移除共享。

## 接入互联网网盘

默认情况下，OpenList 和 Caddy 只连接内部 Compose 网络。接入网盘时，经节点管理员同意后，在 `/etc/nido/boot.env` 设置 `NIDO_CLOUD_EGRESS=yes`。新版 `boot.sh` 会叠加 `deploy/compose.cloud.yaml`，仅为 OpenList 增加出站网络，Caddy 继续使用原有的内部网络和 Unix socket。部署前校验 Compose，生效时 OpenList 容器需要一次重建。

在原有 HTTPS 入口的 OpenList 管理页面添加对应驱动，挂载路径使用 `/Cloud/<名称>`。首次接入选定一个允许访问的目录，按该驱动的说明完成授权。将读取网盘的 WebDAV 账号限制在此挂载路径，仅授予 WebDAV 读取权限。驱动认证信息通过管理页面保存。按驱动分别验证列目录、只读权限和文件分段读取，再记录客户端实际走直链或本机代理的结果。 [OpenList 存储通用设置](https://openlistteam.github.io/OpenList-Docs/guide/drivers/common)
