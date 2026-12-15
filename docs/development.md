# 开发指南

## 仓库结构

| 路径 | 职责 |
| --- | --- |
| `nido/` | Python 节点管理 CLI、JSON 命令接口和终端界面。 |
| `deploy/` | Compose、systemd、磁盘校验与共享发布、OpenList 镜像构建脚本。 |
| `tests/` | 节点命令和磁盘管理的 Python 单元测试。 |
| `docs/` | 部署步骤、日常操作、验收记录和路线图。 |

## 本地环境与验证

Python 3.11 或更新版本可运行维护工具。通过 `uv` 从仓库根目录运行单元测试。普通单元测试可在 Windows 或 Linux 上运行。真实挂载、systemd、Docker 和 Tailscale 验收在 Linux 节点上进行。

```sh
uv run --no-project python -m unittest discover -s tests
```

在支持挂载命名空间的隔离 Linux 测试环境内，可用合成目录检查真实 bind mount 的权限切换、撤销授权和文件保留。该测试模拟 systemd、容器检查和 OpenList API。

```sh
sudo unshare --mount --propagation private env PYTHONPATH=. python3 tests/mount_smoke.py
```

有空闲 loop 设备、`mkfs.ext4` 和 `losetup` 时，在隔离测试机运行下面的磁盘测试。它在临时镜像上创建 ext4，检查首次挂载没有共享、盘根与子目录的读写权限互相独立，以及弹出、重接和重启后的恢复。测试只替换设备和宿主机路径，使用内核实际挂载。

```sh
sudo unshare --mount --propagation private env PYTHONPATH=. python3 tests/disk_smoke.py
```

盘位 JSON 中的 `verified` 表示宿主机身份和模式校验通过。需要检查发布状态时，请在 `share list` 中按来源和共享名读取 `published`、`container_path` 和 `mode`。启动脚本只挂载共享树。

`nido.cli.execute` 给 CLI、TUI 和 Python 调用者提供相同的版本化结果。`nido.config` 解析和生成 TOML，`nido.reconcile` 比较期望配置和节点状态。`Node` 在配置目录上加会话锁，单项登记写回配置，批量应用复用 `Storage` 的操作并保留手写 TOML。刷新服务只使用磁盘锁，调用 systemd reload 前必须释放它。

需要在开发环境安装命令时，可用 `uv venv` 创建项目环境，再用 `uv pip install -e .` 安装。节点端的安装见[部署手册](deployment.md)，命令接口见[进阶部署](deployment-advanced.md#nido-命令与终端界面)。

| 变更 | 验证方式 |
| --- | --- |
| 管理命令和磁盘 | 跑 Python 单元测试。涉及实机挂载时，用合成设备覆盖缺盘、错盘、只读和重插。 |
| Compose 或服务启动 | 用实际文件组合执行 `docker compose config --quiet`，再以独立项目、命名卷和合成样本测试。改 systemd 单元时运行 `systemd-analyze verify`。 |
| OpenList 或 WebDAV | 先跑对应 Go 包测试，再构建目标平台镜像。当前仓库提供的是 Linux ARM64 补丁构建脚本。验证首页、匿名与只读权限、Range 响应字节，以及涉及的实际播放器。 |

## 持续集成

GitHub Actions 在向 `dev`、`main` 推送、推送 `v*` 标签或提交拉取请求时执行 CI，也可手动触发。工作流使用只读仓库权限，无需节点令牌、网盘账号或私有网络。

| 作业 | 检查范围 |
| --- | --- |
| tests | Windows 和 Linux 分别用 Python 3.11、3.14 运行单元测试，并通过 CLI 校验示例 TOML。 |
| package-and-docs | Ruff 基础检查、Shell 语法、源码包与 wheel 构建、从仓库外运行安装后的 CLI、Sphinx 严格构建。 |
| compose | 校验基础模板和含代理、共享的四种离线镜像与云盘出站组合。 |
| secrets | Gitleaks 扫描检出的完整可达历史，扫描报告隐藏匹配值。 |

在 Linux 仓库根目录运行 `bash tests/check-compose.sh` 可复查 Compose 配置。默认使用 `docker compose`，也可将 `COMPOSE_BIN` 设为独立 Compose 可执行文件路径。检查只解析配置，不启动容器。挂载、真实网络和播放器验证单独记录。

## 构建文档

文档构建使用 Python 3.14。在仓库根目录运行，Sphinx 将警告视为构建失败。

```sh
uv run --no-project --python 3.14 --with-requirements docs/requirements.txt python -m sphinx -W -E -c docs -b html . docs/_build/html
```

构建成功后打开 `docs/_build/html/index.html`。新增页面时同步更新[文档首页](../index.md)的导航和 Sphinx 目录。

页脚中的 Choco 链接指向项目仓库。字体随 HTML 一起发布，无需访问外部字体服务。Apple 平台优先使用系统字体，其他平台的西文正文和标题使用 Inter，代码使用 JetBrains Mono。中文由系统字体补齐。更新字体时保留 `docs/_static/fonts/` 中对应的 SIL OFL 1.1 许可文件。

### 在 Read the Docs 发布

仓库根目录的 `.readthedocs.yaml` 指定构建环境、依赖和 HTML 命令。入口 `index.md` 位于仓库根目录，配置文件位于 `docs/conf.py`。构建时保留 `-c docs` 和源目录 `.`，输出到 `$READTHEDOCS_OUTPUT/html`。

1. 在 Read the Docs 导入 GitHub 仓库并确认 GitHub App 或 webhook 已连接。`latest` 默认跟踪仓库默认分支 `main`。如需开发预览，在 Versions 中激活 `dev`，并检查自动化规则是否允许该分支触发构建。
2. 在构建记录中核对提交号、Python 版本和依赖安装结果，确认首页、部署手册及交叉链接可访问。
3. 如需按标签发布，激活包含此配置的版本标签。旧标签保留原始文件树，不会自动获得新版配置。

GitHub Actions 的 `package-and-docs` 作业只检查构建。托管站点是否更新，以 Read the Docs 的 [Versions](https://docs.readthedocs.com/platform/stable/versions.html) 和 [Builds](https://docs.readthedocs.com/platform/stable/builds.html) 记录为准。

## 分支与依赖

以 `dev` 为开发基线，功能分支验证后集成回 `dev`。稳定版本验收并得到确认后合入 `main`。按[开发约定](../AGENTS.md)组织原子提交，实际凭据、私有主机名、真实文件和节点状态保留在部署环境。

OpenList fork 的补丁从上游 v4.2.10 出发。`d6123e24` 修正完整读取和单段 Range 遇到暂时容量不足时的 HTTP 状态，`2896c0eb` 在阿里云盘代理驱动中按块释放上游读取名额。两者分别维护。更新上游基线时，检查同类机制是否已变更，按需移植补丁并重新跑回归。 [OpenList 补丁分支](https://github.com/Psrit/OpenList/tree/codex/nido-aliyun-infuse)

Nido 的 `deploy/build-openlist-aliyun.sh` 固定 fork 提交、Go 版本和前端归档摘要。镜像构建及回退见[进阶部署](deployment-advanced.md#构建阿里云盘续播补丁镜像)。

## 当前基线与路线

| 阶段 | 状态与验证重点 |
| --- | --- |
| 当前运行基线 | 已在部署主机验证 Compose 私有部署、硬盘只读接入、缺盘保护和开机恢复。节点 CLI、TUI 和多盘热插拔已有实现。阿里云盘驱动已通过 Infuse、Nova 播放测试。 |
| 管理完善 | [配置管理](configuration.md)已实现 TOML 校验、诊断、计划和受控应用。显式共享迁移与权限提示已在节点验收。完整部署幂等性、实物多盘和长时间播放仍需复测。 |
| 生命周期 | 验证状态备份恢复、跨主机迁移、镜像升级回退、证书续期及自定义域名。 |

按[验收清单](acceptance.md)核对状态，在[项目状态](project-status.md)记录证据。新任务参考[版本路线图](roadmap.md)，变更架构前查阅[决策记录](architecture.md#架构决策记录)。
