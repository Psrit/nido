FROM nido-local/openlist:v4.2.10-arm64-1781f1255a78
ARG OPENLIST_REVISION
LABEL org.opencontainers.image.source="https://github.com/Psrit/OpenList" \
      org.opencontainers.image.revision="$OPENLIST_REVISION"
COPY --chmod=755 --chown=1001:1001 openlist /opt/openlist/openlist
