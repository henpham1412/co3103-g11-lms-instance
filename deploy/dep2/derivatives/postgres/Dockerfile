# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Production proposal only. The output requires new exact-artifact admission.
FROM ghcr.io/henpham1412/co3103-g11-lms-instance-postgres@sha256:89327ec099bd510571c0aade07850b82a717f1d0a306ef1cd334df36dc107f78 AS gosu-build

ADD --checksum=sha256:7226736c2339719cda28fbf3a54d71aa63bcefe376e98cef00034268dab24840 https://go.dev/dl/go1.27.4.linux-amd64.tar.gz /tmp/go.tar.gz
ADD --checksum=sha256:2b70da8a5480fafedc16bb1fc91b572f064d03df736cbd91a616af2f1b66ab51 https://codeload.github.com/tianon/gosu/tar.gz/29b939aa5bd4dc588af765b8248f6e39150d2565 /tmp/gosu.tar.gz
RUN mkdir -p /build/src /build/output \
    && tar -xzf /tmp/go.tar.gz -C /build \
    && tar -xzf /tmp/gosu.tar.gz --strip-components=1 -C /build/src
WORKDIR /build/src
ENV GOTOOLCHAIN=local CGO_ENABLED=0 GOOS=linux GOARCH=amd64
RUN /build/go/bin/go version \
    && /build/go/bin/go mod download \
    && /build/go/bin/go mod verify \
    && /build/go/bin/go build -mod=readonly -trimpath -buildvcs=false -o /build/output/gosu . \
    && /build/go/bin/go version -m /build/output/gosu > /build/output/gosu-build-info.txt \
    && grep -F go1.27.4 /build/output/gosu-build-info.txt \
    && grep -E 'github\.com/moby/sys/user[[:space:]]+v0\.4\.1[[:space:]]' /build/output/gosu-build-info.txt \
    && sha256sum /build/output/gosu

FROM ghcr.io/henpham1412/co3103-g11-lms-instance-postgres@sha256:89327ec099bd510571c0aade07850b82a717f1d0a306ef1cd334df36dc107f78 AS reviewed_runtime
ENV GOSU_VERSION=1.20
COPY --from=gosu-build --chmod=0755 /build/output/gosu /usr/local/bin/gosu
COPY --from=gosu-build /build/src/LICENSE /usr/share/doc/gosu/LICENSE
RUN /usr/local/bin/gosu --version \
    && /usr/local/bin/gosu postgres true \
    && test "$(postgres --version)" = "postgres (PostgreSQL) 18.7"

# Local review proposal. Copy the assembled rootfs without carrying parent layer history.
FROM scratch
COPY --from=reviewed_runtime / /
ENV PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
ENV GOSU_VERSION="1.20"
ENV LANG="en_US.utf8"
ENV PG_MAJOR="18"
ENV PG_VERSION="18.7"
ENV PG_SHA256="441dfae4280cae3e0425e5f876f80559fb0731c140f1aae22b3e5a54d0411bfd"
ENV DOCKER_PG_LLVM_DEPS="llvm21-dev 		clang21"
ENV PGDATA="/var/lib/postgresql/18/docker"
WORKDIR /
VOLUME ["/var/lib/postgresql"]
EXPOSE 5432/tcp
STOPSIGNAL SIGINT
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["postgres"]
