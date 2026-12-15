# 离线安装与镜像切换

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
```

同样处理 `deploy/compose.serve.yaml` 中的 Caddy 镜像，使用对应的镜像索引、文件名和本地标签。单独记录两个镜像标签，保留 `NIDO_OPENLIST_IMAGE` 指向 OpenList。

## 初始化离线节点

回到[初始化步骤](deployment.md#2-初始化并启动节点)，保留创建样本文件的命令，跳过在线拉取，并用下面的命令代替 `node init`。把 `YOUR_LOCAL_CADDY_IMAGE` 换成导入的 Caddy 标签。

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

### 切换与回退

使用独立 Compose 项目和新状态卷先验收补丁。正式节点启用 `NIDO_OFFLINE=yes` 时，可通过支持镜像选择的 `boot.sh` 在 `/etc/nido/boot.env` 设置 `NIDO_OPENLIST_IMAGE`。使用手动 Compose 或仍通过 Compose 项目配置读取变量的安装，可在首个 Compose 文件的目录 `deploy/` 下使用本地 `.env`，并用实际启动命令确认生效。切换与回退均校验 `config --quiet` 和 `config --images`。回退时将 `NIDO_OPENLIST_IMAGE` 指回该主机上之前核对过的本地镜像。切换及回退时只重建 OpenList，保留原状态卷。
