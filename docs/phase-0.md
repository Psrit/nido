# Phase 0 调查与实施计划

V0.1 的首个可运行目标是用 Docker Compose 启动一个独立的 OpenList 实例，以合成样本验证浏览、WebDAV 鉴权、Range 和状态持久化。首轮实机选择 ARM64 Linux 主机。调查证据和未验证项见[项目状态](project-status.md)，适用于 Linux 主机的操作步骤见[部署手册](deployment.md)。

## 架构候选

| 层 | 设计 |
| --- | --- |
| 客户端 | 浏览器和 WebDAV 客户端直接连接家庭主机。Infuse 使用独立的只读账号。 |
| 文件服务 | Compose 管理 OpenList，单独保存 OpenList 的配置和数据库。V0.1 为平台和版本固定镜像，验证应用在进程重启与主机重启后恢复。 |
| 存储 | 临时样本目录用于启动验证。真实盘在身份和挂载检查通过后接入 `/LocalDisk`。网盘在各自的 `/Cloud/<名称>` 下独立配置，逐驱动确认读写、直链和 Range。 |
| 远程路径 | 授权远程客户端经既有 Tailscale 访问部署主机，优先直连，可经 Peer Relay 或 DERP 回退。远端数据进入家庭主机，无需公网入口和云主机反向代理。 |
| 管理层 | V0.2 基于已验证的运维流程实现 Python 3.11+ Package。先做 TOML 配置校验和 `doctor`、`status`，再实现只读 `plan` 和受控 `apply`。CLI 退出后，Compose 管理的服务继续运行。 |

官方 Docker 文档给出数据目录 `/opt/openlist/data` 和端口 `5244`。该版本镜像默认使用 UID/GID 1001，样本和状态卷应分别验权限。OpenList 文档中的 WebDAV 默认路径为 `/dav/`，媒体账号可以仅启用 WebDAV 读取权限，实际授权效果需测试。 [OpenList Docker 文档](https://doc.oplist.org/guide/installation/docker) · [WebDAV 文档](https://doc.oplist.org/guide/advanced/webdav) · [配置参考](https://doc.oplist.org/configuration/configuration)

经 Docker Hub Registry API 核实，`docker.io/openlistteam/openlist:v4.2.10` 的多架构索引摘要为 `sha256:a014c4d7c9ea4960a57eb22d0541c1753d141016846e8e0f67f3547d573d4547`，其中 `linux/arm64` 平台清单摘要为 `sha256:474f5cebd1b728407f7885f6abb5a5f461aabf3e4e41939a7890b7ec2929627d`。首轮部署模板可固定标签与 ARM64 摘要，实际拉取和运行属于 V0.1 验收。 [OpenList v4.2.10 发布记录](https://github.com/OpenListTeam/OpenList/releases/tag/v4.2.10) · [Docker Hub 镜像标签](https://hub.docker.com/r/openlistteam/openlist/tags)

## 域名与 HTTPS 候选

| 方案 | 适用阶段与验证条件 |
| --- | --- |
| 私有 IP 验证 | 最初在隔离环境验证协议。服务访问范围、端口转发和凭据传输安全确认后，再分别从 LAN 和 tailnet 测试。 |
| MagicDNS | 用于支持 Tailscale DNS 的客户端以设备名访问部署主机。设备名和 Tailscale 自带证书适用于其 `ts.net` 名称，主机迁移与 Apple TV 的纯 LAN 访问还需单独验证。 |
| 自定义域名分视图 DNS + DNS-01 | 长期首选。家庭 DNS 将 `nido.<用户域名>` 指向部署主机的 LAN 地址，tailnet 的受限 DNS 将同名指向 tailnet 私有地址。HTTPS 入口使用自定义子域证书，由 DNS-01 验证域控和续期。迁移时变更私有解析目标。需要确认家庭 DNS 能力、DNS 托管商、证书续期方式和最小权限凭据。 |

分别验证 LAN、tailnet 和无权限的外网访问，记录是否解析及是否能建连。实际客户端加测 Clash DNS、DNS 缓存、DNS rebinding 防护、证书信任和 Apple TV 局域网解析。云端通过已有 Tailscale 路径参与中继，记录连接类型和吞吐。 [Tailscale DNS](https://tailscale.com/docs/reference/dns-in-tailscale) · [MagicDNS](https://tailscale.com/docs/features/magicdns) · [Tailscale HTTPS](https://tailscale.com/docs/how-to/set-up-https-certificates) · [连接类型](https://tailscale.com/docs/reference/connection-types) · [Let's Encrypt DNS-01](https://letsencrypt.org/docs/challenge-types/)

## 部署前的两个约束

- **磁盘必须验证挂载和设备身份。** 真盘接入时对精确挂载点使用 Linux 挂载表检查，并把该挂载对应的设备与预期文件系统 UUID 核对。Compose 的 `create_host_path: false` 可避免自动创建缺失目录，已有空目录仍须通过挂载检查。初次只读 bind mount。先用模拟挂载或专用介质验证启动缺盘、旧目录残留、掉线、重新插入、容器重建和主机重启。仅启动前检查无法覆盖意外断开。V0.1 的验收要求是 `/LocalDisk` 离线或拒绝读写，且云盘仍可服务。若单实例方案无法满足，维持真实盘只读，继续验证存储单独下线的方案。 [Docker bind mount 与传播](https://docs.docker.com/engine/storage/bind-mounts/) · [Compose 挂载选项](https://docs.docker.com/reference/compose-file/services/#volumes)
- **首轮使用容器网络内的 HTTP 检查。** Docker 官方记录 28.0.0 之前同一二层网络上的主机也可能访问发布到回环地址的端口。首轮 Compose 留空 `ports`，用同容器或同一项目网络中的受控客户端检查。进入 LAN 或 tailnet 前，逐一验证监听与可达范围，涉及 Docker 升级或系统网络变更时先确认。为避免影响其他容器，部署和清理均用独立 Compose 项目名及独立卷。 [Docker 端口发布文档](https://docs.docker.com/engine/network/port-publishing/)

## 实施顺序与验收

1. **V0.1 建立仓库和隔离实例。** 初始化本地 Git，建立 README、AGENTS.md、运行时忽略规则和最小 Compose 模板。用 `docker compose config --quiet` 校验后，在测试主机上启动固定镜像，以样本文件验证管理员登录、禁用匿名、只读媒体账号和命名卷持久化。验证 `PROPFIND` 返回 `207`，对样本发起 `Range: bytes=0-1023` 并检查 `206`、`Content-Range` 和实际响应字节。用只读账号在样本区确认写请求被拒绝。
2. **V0.1 验证访问与存储。** 在确认私有访问方式后，从 LAN 和 tailnet 各测一遍，确认未授权路径不可达。用当前网络实测 Tailscale 直连或中继及吞吐。硬盘连接后先读取设备、文件系统、UUID 和挂载状态，用户确认后只读接入。授权的独立目录用于写入测试。用模拟介质测试缺盘与安全卸载，再验证选定网盘驱动和 Infuse 拖动、续播。服务和状态持久化通过后，再安排部署主机重启验收。
3. **V0.2 实现管理 CLI。** 以仓库和实测行为为依据收敛 TOML Schema，实现状态探测、无副作用的计划、幂等应用、安全卸载和配置恢复。用模拟环境覆盖错误磁盘、挂载丢失、服务启动失败和写入排空，加入单元测试及 CI。
4. **V0.3 至 V1.0 验证迁移和生命周期。** 验证分视图 DNS、证书续期、配置备份恢复和跨主机迁移，逐步补齐版本更新与回滚。把用户文件、OpenList 状态和凭据的恢复分别验收。后续只在实际设备上确认各平台、NAS 或 Apple TV 支持状态。

当前可直接推进本地仓库基线与合成文件方案。真实部署验收尚需磁盘连接和主机侧检查、DNS 托管与家庭 DNS 能力、云端 Relay 配置和带宽资料。配置正式子域、改动现有网络或使用网盘和 DNS 凭据前取得用户确认。
