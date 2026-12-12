# Nido

Many places. One home.

Nido 是私人存储基础设施部署与生命周期管理项目。OpenList 提供文件浏览、网盘聚合和 WebDAV，Tailscale 提供授权客户端到家庭主机的远程路径。

当前开发目标是用 ARM64 Linux 主机 验证 V0.1 部署。按 [部署手册](docs/deployment.md) 启动隔离实例，验收进度见 [项目状态](docs/project-status.md)，架构与后续路线见 [Phase 0 计划](docs/phase-0.md)。

在 Linux 节点上可以用 Nido 命令和终端界面初始化节点、登记磁盘、挂载或安全弹出。安装方式、JSON 命令接口和键位见 [节点管理](docs/deployment.md#nido-命令与终端界面)。

日常开发与集成在 `dev`，`main` 保留已固化的版本。具体提交与集成约定见 [AGENTS.md](AGENTS.md)。
