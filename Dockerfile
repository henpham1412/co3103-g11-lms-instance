# syntax=docker/dockerfile:1
FROM docker.io/library/eclipse-temurin@sha256:e1a6ad3d4280bd8c0e501c240b51c85534caf2322a2ae9156fc64ed263f3892f AS build
# Maven Wrapper distribution (MVNW_REPOURL) and dependency downloads (settings.xml mirror) are
# independently configurable. Both default to Maven Central; set the build args for a mirror.
# The pinned SHA-256 of apache-maven-3.9.12-bin.tar.gz (the Linux wrapper download; verified against archive.apache.org SHA-512)
# makes the wrapper reject any tampered distribution, whatever the source.
ARG MVNW_REPOURL=
ARG MAVEN_MIRROR_URL=
ARG MAVEN_DIST_SHA256=fa2c9948729296c23afd18fd01a90f62cdda09a46191b54a8bc3764c2eee812e
ENV MVNW_REPOURL=$MVNW_REPOURL
WORKDIR /workspace
COPY .mvn .mvn
COPY mvnw pom.xml ./
RUN echo "distributionSha256Sum=${MAVEN_DIST_SHA256}" >> .mvn/wrapper/maven-wrapper.properties \
 && echo '<settings/>' > /root/maven-settings.xml \
 && if [ -n "$MAVEN_MIRROR_URL" ]; then printf '<settings><mirrors><mirror><id>configured-mirror</id><mirrorOf>central</mirrorOf><url>%s</url></mirror></mirrors></settings>' "$MAVEN_MIRROR_URL" > /root/maven-settings.xml; fi
RUN --mount=type=cache,target=/root/.m2 sh ./mvnw -B -q -s /root/maven-settings.xml --strict-checksums dependency:go-offline
COPY src src
RUN --mount=type=cache,target=/root/.m2 sh ./mvnw -B -q -s /root/maven-settings.xml --strict-checksums -DskipTests package \
 && cp target/*.jar /workspace/app.jar

# Source signature and digest verification are recorded in deploy/dep2/FFPROBE.md.
FROM docker.io/library/eclipse-temurin@sha256:e1a6ad3d4280bd8c0e501c240b51c85534caf2322a2ae9156fc64ed263f3892f AS ffprobe-build
RUN apt-get update && apt-get install -y --no-install-recommends gcc make libc6-dev nasm xz-utils \
 && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433 https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz /tmp/ffmpeg-9.1.tar.xz
WORKDIR /src
RUN --network=none tar -xJf /tmp/ffmpeg-9.1.tar.xz --strip-components=1 \
 && ./configure --prefix=/opt/lms-ffprobe --disable-autodetect --disable-network \
     --disable-programs --enable-ffprobe --disable-doc --disable-debug \
     --disable-avdevice --disable-muxers --disable-encoders --disable-filters \
     --disable-demuxers --enable-demuxer=mov,matroska \
     --disable-protocols --enable-protocol=file \
 && make -j2 ffprobe \
 && install -Dm0755 ffprobe /opt/lms-ffprobe/bin/ffprobe \
 && install -Dm0644 COPYING.LGPLv2.1 /opt/lms-ffprobe/COPYING.LGPLv2.1 \
 && printf '%s\n' 'FFmpeg 9.1 (LGPL-2.1-or-later)' \
     'https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz' 'SHA-256 1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433' \
     > /opt/lms-ffprobe/SOURCE
RUN install -Dm0644 /tmp/ffmpeg-9.1.tar.xz /opt/lms-ffprobe/source/ffmpeg-9.1.tar.xz
COPY --chmod=0444 Dockerfile /opt/lms-ffprobe/source/build.Dockerfile

# Export the same standalone binary, license and corresponding source for CI.
FROM scratch AS ffprobe-export
COPY --from=ffprobe-build /opt/lms-ffprobe/ /

FROM docker.io/library/eclipse-temurin@sha256:22979b66470fe2b26bfe2716793388ddcc131cc6965772f1d0383c8154138fdd
RUN apt-get update && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --no-create-home app \
 && mkdir -p /data/lms-files /data/class-thumbnails /data/assignment-files && chown -R app:app /data
WORKDIR /app
COPY --from=build /workspace/app.jar /app/app.jar
COPY --from=ffprobe-build /opt/lms-ffprobe /opt/lms-ffprobe
ENV LMS_FFPROBE_EXECUTABLE=/opt/lms-ffprobe/bin/ffprobe \
    LMS_STORAGE_LOCAL_DIRECTORY=/data/lms-files \
    LMS_CLASS_THUMBNAIL_DIRECTORY=/data/class-thumbnails \
    LMS_STORAGE_ASSIGNMENTS_DIRECTORY=/data/assignment-files \
    JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=75"
USER 10001:10001
EXPOSE 8081
# Secured /api/v1/classes returns HTTP 401 when Spring Security is serving; 5xx or transport errors fail healthcheck.
HEALTHCHECK --interval=15s --timeout=5s --start-period=90s --retries=10 \
  CMD code="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8081/api/v1/classes)" && [ "$code" = "401" ] || exit 1
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
