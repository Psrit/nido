# ADR-0004 私有 HTTPS 和稳定入口

**当前入口已采用，跨主机稳定域名待验证**

## 背景与选项

客户端需要可信 HTTPS。可选方案包括直接使用私有 IP、Tailscale Serve 设备名或由分视图 DNS 解析的自有域名。

## 决策

当前使用 Tailscale Serve 和 Unix socket，Caddy 转发到内部网络。保留自定义域名方案用于后续迁移验证，不自动修改主机 DNS 或开放公网端口。

## 影响与限制

避免为内部服务直接发布宿主机端口。设备名仍依赖节点身份，远程吞吐受网络路径影响。匿名请求被拒绝与公网不可达须分别验证。

## 验证

[私有 HTTPS 验收](../project-status.md#phase-1-tailscale-serve-入口验收)和[域名候选方案](../phase-0.md#域名与-https-候选)。
