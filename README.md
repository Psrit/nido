# Nido

Many places. One home.

Nido 是私人存储基础设施部署与生命周期管理项目。OpenList 提供文件浏览、网盘聚合和 WebDAV，Tailscale 提供授权客户端到家庭主机的远程路径。

部署手册适用于具备 Docker Compose 的 Linux 主机。已在 ARM64 平台验证，实测记录见[项目状态](docs/project-status.md)。完整导航见[项目文档](index.md)。

- [部署手册](docs/deployment.md) 从隔离实例开始，建立私有入口、接入存储并管理镜像。
- [使用指南](docs/user-guide.md) 配置浏览器、Infuse 和 Nova，查询状态或安全弹出硬盘。
- [开发指南](docs/development.md) 查看仓库结构、验证命令、OpenList 补丁和后续路线。

本地 HTML 生成步骤见[构建文档](docs/development.md#构建文档)。
