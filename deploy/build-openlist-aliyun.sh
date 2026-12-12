#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 ]]; then
    printf 'Usage: bash %s <OpenList fork checkout> <build context directory>\n' "$0" >&2
    exit 2
fi

deploy_dir=$(cd -- "$(dirname -- "$0")" && pwd -P)
checkout=$(cd -- "$1" && pwd -P)
mkdir -p -- "$2"
context=$(cd -- "$2" && pwd -P)
source_commit=2896c0eb8785fd9f0762db0b5f3538e819048fb3
frontend_version=v4.2.10
frontend_sha=4e137046ef350ca847bff145824ed2ffe9948a05c39a6e269b80c69eb13fc636

export GOTOOLCHAIN=local
if [[ $(go env GOVERSION) != go1.27.3 ]]; then
    printf 'Go 1.27.3 is required.\n' >&2
    exit 1
fi

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git -C "$checkout" archive "$source_commit" | tar -xf - -C "$work"
cd "$work"
if [[ -n ${NIDO_OPENLIST_FRONTEND_ARCHIVE:-} ]]; then
    cp -- "$NIDO_OPENLIST_FRONTEND_ARCHIVE" frontend.tar.gz
else
    frontend_url="https://github.com/OpenListTeam/OpenList-Frontend/releases/download/$frontend_version/openlist-frontend-dist-$frontend_version.tar.gz"
    curl --fail --silent --show-error --location --retry 3 "$frontend_url" -o frontend.tar.gz
fi
printf '%s  frontend.tar.gz\n' "$frontend_sha" | sha256sum --check
tar -xzf frontend.tar.gz -C public/dist

export GOOS=linux GOARCH=arm64 CGO_ENABLED=0
conf=github.com/OpenListTeam/OpenList/v4/internal/conf
built_at=$(git -C "$checkout" show -s --format=%ci "$source_commit")
short_commit=${source_commit:0:12}
ldflags="-s -w -buildid= -X '$conf.BuiltAt=$built_at' -X '$conf.Version=v4.2.10-nido'"
ldflags+=" -X '$conf.GitCommit=$short_commit' -X '$conf.WebVersion=$frontend_version'"
go build -mod=readonly -buildvcs=false -trimpath -tags=jsoniter -ldflags "$ldflags" -o "$context/openlist" .

cp -- "$deploy_dir/openlist-aliyun.Dockerfile" "$context/Dockerfile"
printf '%s\n' "$source_commit" > "$context/revision"
(cd "$context" && sha256sum openlist Dockerfile revision > SHA256SUMS)
