# Nido 项目文档

Nido 管理私人存储节点的部署和生命周期。OpenList 提供文件浏览、网盘聚合和 WebDAV。使用 Tailscale 私有入口时，授权客户端通过部署主机上的 Caddy 连接 OpenList。Nido 的 CLI 和 TUI 用于管理节点，退出后播放与文件服务继续运行。

```{toctree}
:hidden:

docs/deployment
docs/configuration
docs/deployment-advanced
docs/user-guide
docs/development
docs/project-status
docs/phase-0
AGENTS
```

## 配置与运行

- [部署手册](docs/deployment.md) 从空白 Linux 主机建立 WebDAV 节点，挂载和卸载本地盘与云盘。
- [配置管理](docs/configuration.md) 用 TOML 规划磁盘和共享，检查并应用变更。
- [进阶部署](docs/deployment-advanced.md) 离线安装、镜像升级回退、旧版迁移和节点命令参考。
- [使用指南](docs/user-guide.md) 接入播放器，管理磁盘，排查目录加载或播放问题。

## 开发与验收

- [开发指南](docs/development.md) 本地环境、测试、分支和 OpenList fork 的维护方式。
- [项目状态](docs/project-status.md) 部署主机上的实际部署与验证记录。
- [Phase 0 调查与实施计划](docs/phase-0.md) 初始架构、网络方案和版本路线。
