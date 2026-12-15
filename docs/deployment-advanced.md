# 进阶功能

已完成[快速上手](deployment.md)的节点，可以按需选择下面的操作。无法连接 Docker Hub 时，直接从[离线安装](images.md)开始。

```{toctree}
:hidden:

configuration
commands
images
```

- [批量配置磁盘与共享](configuration.md)　编辑 `nido.toml`，用 `doctor` 检查状态，用 `plan` 预览变更，再执行 `apply`。
- [节点命令与热插拔](commands.md)　查看 CLI、TUI 和 JSON 接口，管理盘位、共享和本机目录授权。
- [离线安装与镜像切换](images.md)　导入镜像，构建阿里云盘续播补丁，切换或回退 OpenList。

## 节点如何运行

OpenList 通过命名卷保存配置与状态。启用 Tailscale 私有入口时，Serve 经 Unix socket 把请求交给 Caddy，再由 Caddy 经内部网络转发给 OpenList。该配置不发布宿主机端口。云盘接入需要为 OpenList 增加出站网络。

安装节点管理功能后，启动和周期性磁盘检查分别由 `nido-boot.service` 和 `nido-disk-refresh.timer` 管理。盘位只管理宿主机挂载，OpenList 通过显式共享访问目录，阿里云盘由 OpenList 独立配置为 `/Cloud/Aliyun`。播放器设置见[浏览器与播放器](clients.md)。

## 迁移注意事项

当前版本只发布显式登记的共享。若节点仍自动发布盘根，直接替换启动脚本可能使原有 WebDAV 入口失效。请先备份节点配置和 OpenList 状态，记录存储 ID、路径与权限，再单独安排迁移。[快速上手](deployment.md)中的首次初始化步骤不会转换旧存储。新节点需要共享整个盘时，在目录浏览器中选中盘位后按空格，或在[配置文件](configuration.md)中指定盘根。
