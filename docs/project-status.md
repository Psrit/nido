# Nido 项目状态

更新于 2026-12-13。当前处于 Phase 1。测试节点 已运行支持阿里云盘续播的补丁镜像。下文按阶段保留早期隔离验证和后续现场结果。实施顺序见[Phase 0 调查与实施计划](phase-0.md)，现行部署与使用分别见[部署手册](deployment.md)和[使用指南](user-guide.md)。

| 状态 | 项目 | 验证环境与证据 |
| --- | --- | --- |
| 已验证 | 开发工作区 | 已在 Windows 验证 Git 工作流程。 |
| 已验证 | ARM64 Linux 与 SSH | 已验证使用可信主机密钥进行 SSH 连接。 |
| 已验证 | Docker | 已在 ARM64 Linux 上验证 Docker Engine 和 Compose v2。 |
| 部分验证 | 局域网和 Tailscale | 局域网和虚拟专网的访问测试见下文。连接路径与吞吐量随网络环境变化。 |
| 部分验证 | 外接磁盘 | 在 Linux 上验证 USB 外接 NTFS 分区的设备身份与首次只读挂载，服务用户可访问挂载根目录。供电和链路速率需按设备确认。 |
| 已验证 | 隔离部署 | 已验证 OpenList v4.2.10 的 ARM64 离线镜像导入、摘要校验与 Compose 配置。服务使用非特权用户，未发布宿主机端口。 |
| 已验证 | 合成文件与 WebDAV | 使用 Python HTTP 客户端和合成样本验收。首页 `200`，管理员可登录，访客文件列表 `401`，匿名 WebDAV 被拒绝。只读媒体账号 `PROPFIND` 为 `207`，Range 为 `206`，`Content-Range` 和 1024 字节均匹配。只读账号上传为 `403`，无新增文件。 |
| 已验证 | 应用状态持久化 | `docker compose restart openlist` 后复测通过。强制重建 OpenList 容器后确认容器 ID 变化，管理员、媒体账号、`/Sample` 挂载和上述 WebDAV 检查再次通过。带盘重启也已通过，详见开机恢复记录。 |
| 待验证 | 中继吞吐 | 分别测试直连和中继条件下的可用带宽。 |
| 部分验证 | DNS、TLS 和客户端 | Tailscale Serve HTTPS、Infuse 和 Nova 的现场结果见下文。自定义子域分流解析、证书续期、非授权网络外部测试和代理与 Tailscale 共存仍待验证。电视客户端尚待实机验收。 |

Phase 0 依据系统只读检查、公开文档和镜像索引。Phase 1 依据隔离部署、协议测试和设备验收结果。

## Phase 1 私有路径验收

使用 Python HTTP 客户端分别通过局域网和 Tailscale 上的 SSH 隧道验收。两条路径首页均返回 `200`，匿名 `PROPFIND` 返回 `401`，只读媒体账号 `PROPFIND` 返回 `207`，Range 返回 `206` 及 `Content-Range: bytes 1024-2047/4096`，1024 个响应字节与样本一致。关闭隧道后两个本机端口均不可访问。

测试环境未发布容器端口。局域网和 Tailscale 上均无法直接连接宿主机的 `5244/tcp`。HTTPS、非授权网络访问及吞吐测试待完成。

## Phase 1 Tailscale Serve 入口验收

部署主机上已启动可选的 Caddy 转发容器，Caddy 配置校验通过。Caddy 通过内部 Compose 网络寻找 OpenList，入站使用权限为 `0200` 的 Unix socket。OpenList 与 Caddy 均无 Docker 宿主机端口绑定。从部署主机经 socket 验证首页 `200`、匿名 `401`、只读列目录 `207`、Range `206` 且字节匹配、上传 `403` 且未创建文件。

Tailscale Serve 通过 Unix socket 转发 HTTPS。客户端通过 TLS 1.3 证书信任及主机名验证。首页 `200`、匿名 `401`、只读列目录 `207`、Range `206` 且样本字节匹配、上传 `403` 且未创建文件。

LAN 客户端直连、非授权网络外部测试、吞吐、移动端和 Infuse 仍待验。长期按 [Phase 0 的分视图 DNS 方案](phase-0.md#域名与-https-候选) 验证 LAN 和 tailnet 共用的自定义域名。

## Phase 1 本地硬盘保护

已在部署主机验证 `deploy/compose.localdisk.yaml` 与离线配置组合。宿主机检查拒绝普通目录和错 UUID。隔离 OpenList 实例中，以含有合成文件的普通目录模拟缺盘后，`/LocalDisk` 的列表 API 拒绝访问，`/Sample` 列表仍返回 `200`。合成只读文件系统启用 `nosymfollow` 后，容器能读普通文件，无法跟随指向盘外的符号链接。

外接磁盘只读验收通过。Docker bind 保留 `ro` 和 `nosymfollow`。经私有 HTTPS 入口验证，匿名 WebDAV 请求返回 `401`，只读账号列目录返回 `207`，两次 Range 均返回 `206` 和预期字节数。

Infuse 已通过局域网浏览和播放测试。真实盘写入仍待验证，写入验收需用户确认独立测试目录。

## Phase 1 开机恢复

已在部署主机的独立 Compose 项目验证启动脚本和三个 Compose 叠加配置。使用当前已验证的只读挂载时，容器获得只读 bind、OpenList 能初始化 `/LocalDisk`，Caddy socket 和样本共享可用。以不存在的设备及路径模拟缺盘，停止并重新启动同一测试项目后，容器无真实盘 bind，`/LocalDisk` 拒绝访问，`/Sample` 仍可列目录。`systemd-analyze verify` 已检查单元文件。

2026-12-12 完成带盘真实重启。通过启动 ID 变化确认本次是新启动，`nido-boot.service` 为 `enabled`、`active (exited)`，并记录了自己挂载的 ID。真实盘由该服务挂载成 `ro`、`nosymfollow`，Docker bind 也验证为只读。服务端和独立客户端 经 Tailscale HTTPS 入口均能打开首页并通过 `/Sample`、`/LocalDisk` 的 WebDAV 列目录检查，服务端匿名请求返回 `401`。

同日完成物理缺盘启动。正常关机并拔出 USB 硬盘后，新的启动 ID、设备 UUID 不存在和无对应挂载均通过检查。`nido-boot.service` 正常结束并明确记录缺盘，OpenList 无硬盘 bind。服务端和独立客户端 经 Tailscale HTTPS 入口均实测首页 `200`、`/Sample` 列目录 `207`、`/LocalDisk` 列目录 `500`。列目录使用 WebDAV `PROPFIND Depth: 1`。

接回原硬盘并重启 `nido-boot.service` 后，主机启动 ID 与缺盘启动一致。已核对挂载源 UUID、服务记录的挂载 ID、`ro`、`nosymfollow` 及 Docker bind 的只读标志。服务端和独立客户端 经原 HTTPS 入口复测两个 WebDAV 共享，列目录均返回 `207`。网页复查确认硬盘已恢复可见。

## Phase 1 插盘自动恢复

已在部署主机的独立 Compose 项目验证刷新脚本。缺盘和错 UUID 均保持离线。选中已验证的只读盘后，刷新仅重建 OpenList，Caddy 容器 ID 保持一致。重复检查同一挂载时两个容器 ID 均不变化。模拟旧挂载对应的设备代次已变化时，OpenList 退回无盘配置，系统仍能通过 Caddy 打开网页，现场原有挂载未受影响。`systemd-analyze verify` 检查了开机服务、刷新服务和计时器。

部署主机上还用隔离的用户级 systemd 单元验证了调度行为。计时器跳过未启动的服务，服务启动后恢复周期性刷新，手动停止服务后保持停机。

2026-12-12 在部署主机上安装刷新计时器并完成安全拔插验证。先停服务、确认卸载、拔盘，再在缺盘时启动服务。原盘 UUID 不存在、精确挂载点为空、OpenList 无硬盘 bind，运行状态为离线。经原有 Tailscale HTTPS 入口，首页返回 `200`，`/Sample` 和 `/LocalDisk` 的 WebDAV 列目录分别返回 `207` 和 `500`。

接回原盘后，计时器自动挂载并核对设备 UUID。宿主机挂载保留 `ro`、`nosymfollow`，容器 bind 为只读、`rprivate`。主机启动 ID、Nido 开机服务的调用 ID 和 Caddy 容器 ID 均保持一致，OpenList 容器 ID 发生变化。恢复后经同一入口复测，首页仍为 `200`，两个 WebDAV 共享均返回 `207`。测试中观察到切换时短暂断开并需重新登录，浏览器会话失效的具体原因尚未核实。

## Phase 1 多盘热插拔

新增可选的多盘模式。每个盘位按 UUID 独立管理，宿主机可逐盘指定 `ro` 或 `rw`。OpenList 使用单向挂载传播，接收到的是预先设为只读并禁止跟随符号链接的逐盘绑定。计时器只更新盘位挂载，弹出命令先撤下该盘的只读出口，再正常卸载宿主机上的磁盘。

在部署主机上以独立 Docker Compose 项目验证，使用合成的只读 NTFS 盘和宿主机可写的 ext4 盘。初始缺盘、错 UUID 和已由其他工具挂载的设备均无法从 OpenList 列目录。两盘上线后，经 Caddy 的 WebDAV 列目录均为 `207`。宿主机可写盘接受新文件，OpenList 的 WebDAV 上传返回 `403` 且未创建文件。合成 NTFS 盘也单独通过了宿主机可写、容器只读的验证。逐盘弹出、断开和接回合成块设备期间，另一盘的列目录持续可用，OpenList、Caddy 容器 ID 以及 OpenList 启动时间均保持一致。OpenList 的磁盘绑定保留 `ro` 和 `nosymfollow`，读取盘内指向盘外的符号链接失败。Compose 配置和 systemd 单元校验通过。实物多盘测试待做。

## Phase 1 节点管理命令

本地命令支持节点初始化与旧配置迁移、设备发现、盘位登记、挂载、安全弹出、删除登记和状态查询，提供版本化 JSON 输出。计时器读取同一份盘位登记，并和管理操作共用磁盘锁。

在部署主机的隔离环境中使用合成块设备验证了初始化文件、旧配置迁移、运行中登记、缺盘提示以及挂载占用时拒绝弹出。隔离验证的初始化和迁移使用服务控制替身，正式单元单独通过了 `systemd-analyze verify`。独立 Compose 项目实测命令挂载和弹出时，OpenList、Caddy 和另一盘的 WebDAV 保持可用，两个容器 ID 保持一致。

TUI 复用同一命令接口，显示节点、设备和盘位的实时状态。在部署主机的隔离环境使用伪终端发送实际按键，验证了设备与盘位切换、登记、弹出、重新挂载、删除登记和退出。退出后服务仍处于运行状态。

NTFS 盘位迁移验证通过。宿主机和容器侧均保留 `ro` 和 `nosymfollow`。状态卷和镜像可复用，HTTPS 首页和两个 WebDAV 入口通过检查。本轮未测试拔插。

## Phase 1 网盘驱动接入

已在隔离出站网络模式下验证阿里云盘 OAuth2 驱动与 WebDAV 本机代理。代理与文件服务均未向宿主机发布端口。曾遇到驱动初始化权限错误，重新创建存储条目后恢复。

只读云盘验收通过。WebDAV 列目录返回 `207`，两次 Range 均返回 `206` 且偏移和长度正确。越权访问本地路径返回 `404`，匿名请求返回 `401`。未测试云盘写入，长时间播放和吞吐仍待验证。

### 阿里云盘续播补丁

在原版 v4.2.10 上复现了 Infuse 将首个读取保持打开时，后续合法尾部 Range 因阿里云回调并发名额占用而收到 `416`。关闭首个读取后，同一尾部请求返回 `206`。

补丁从 v4.2.10 开发。OpenList 在打开完整读取或单段 Range 时遇到暂时容量不足会返回 `503` 与 `Retry-After: 1`。阿里云盘代理按最多 1 MiB 的段读取并及时释放上游名额，回调并发上限仍为 1。部署主机上的模拟阿里云回归测试验证了首个播放读取保持打开期间，尾部 Range 返回 `206` 且字节正确，首个读取随后仍能读完。驱动及 `ServeHTTP` 相关竞态检查通过。全量 `internal/net` 竞态检查发现的下载测试竞态也在原版 v4.2.10 复现。 [固定的补丁源码](https://github.com/Psrit/OpenList/tree/2896c0eb8785fd9f0762db0b5f3538e819048fb3)

已构建并核验 ARM64 补丁镜像。隔离 Compose 使用新状态卷和合成文件验证首页 `200`、匿名 WebDAV `401`、只读列目录 `207`、字节匹配的 Range `206`、越界 Range `416` 和上传拒绝 `403`，宿主机端口发布数为零。

补丁镜像支持通过 Compose 的本地配置切换。只重建 OpenList，保留原状态卷和代理服务。验证重叠读取时，尾部 Range 返回 `206` 且字节匹配，首个响应仍可读。Infuse 续播验证通过。Nova 使用 `WEBDAVS` 连接 HTTPS 入口时验证通过。播放器配置见[使用指南](user-guide.md#浏览文件和播放视频)。

## 第二台 Linux 主机实验

在另一台 ARM64 Linux 测试主机上，Python 3.13 通过 7 项单元测试，CLI 能显示节点初始化和磁盘挂载帮助。此轮未验证其他处理器架构。

已校验离线 Docker 依赖和服务镜像归档的 SHA-256。此轮仅完成预检，仍需在独立 Compose 项目中用合成文件验证 WebDAV、挂载和重启恢复。
