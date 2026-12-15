# Nido

Many places. One home.

Nido 是私人存储基础设施部署与生命周期管理项目。OpenList 提供文件浏览、网盘聚合和 WebDAV，Tailscale 提供授权客户端到家庭主机的远程路径。

部署手册适用于具备 Docker Compose 的 Linux 主机。已在 ARM64 平台验证，实测记录见[项目状态](docs/project-status.md)。完整导航见[项目文档](index.md)。

- [部署手册](docs/deployment.md) 从空白 Linux 主机建立 WebDAV 节点，挂载和卸载本地盘与云盘。
- [配置管理](docs/configuration.md) 维护 `nido.toml`，诊断节点并预览、应用变更。
- [进阶部署](docs/deployment-advanced.md) 离线镜像、升级回退和节点管理。
- [使用指南](docs/user-guide.md) 配置浏览器、Infuse 和 Nova，查询状态或安全弹出硬盘。
- [开发指南](docs/development.md) 查看仓库结构、验证命令、OpenList 补丁和后续路线。
- [系统架构与 ADR](docs/architecture.md) 了解文件服务、管理工具和共享权限的边界。
- [版本路线图](docs/roadmap.md) 与 [v1.0 验收清单](docs/acceptance.md) 查看已验证的能力和仍需完成的工作。

本地 HTML 生成步骤见[构建文档](docs/development.md#构建文档)。

## 许可证

Copyright © 2026 [Choco](https://github.com/Psrit/nido)。除另有注明外，Nido 的原创代码、部署模板和文档采用 [Apache License 2.0](LICENSE)。

- [OpenList 及其补丁分支](https://github.com/Psrit/OpenList/blob/2896c0eb8785fd9f0762db0b5f3538e819048fb3/LICENSE)采用 GNU AGPL v3。分发补丁镜像或提供修改版的网络服务时，请遵守该许可中有关对应源码的要求。
- 文档内置的 [Inter](docs/_static/fonts/Inter-LICENSE.txt) 和 [JetBrains Mono](docs/_static/fonts/JetBrainsMono-LICENSE.txt) 字体采用 SIL Open Font License 1.1。再分发字体时请保留各自的版权和许可声明。
