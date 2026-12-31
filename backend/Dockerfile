FROM ghcr.io/astral-sh/uv:0.13.17@sha256:8378047194bd6f361220fb1a9af9cebb3f348ae967f2c7d5997d47fc3dd64fe9 AS uv
FROM gcr.io/distroless/cc-debian13:nonroot@sha256:e792ab3d241a468a4fd7519ddbbebe66b49b5f365771716ea688ad40b6c6f1c2 AS runtime-base
FROM scratch AS agent-native-sources
ADD --checksum=sha256:a99e5beb8f568765d191f3d0d074cf6b60d2c89dec84f2f4bb70573e52e0a835 https://deb.debian.org/debian/pool/main/g/glibc/glibc_2.43-7.dsc /glibc_2.43-7.dsc
ADD --checksum=sha256:b8f0d50a7d4255658efe1f608cacdc4be82bb3c009875626df5968cc64c58880 https://deb.debian.org/debian/pool/main/g/glibc/glibc_2.43.orig.tar.xz /glibc_2.43.orig.tar.xz
ADD --checksum=sha256:9f62b90fb4c7423ed5023698c9014ad0086d26f9b6f46b2a163afcea7e581a02 https://deb.debian.org/debian/pool/main/g/glibc/glibc_2.43-7.debian.tar.xz /glibc_2.43-7.debian.tar.xz
ADD --checksum=sha256:7db1e202cce66617e9134a662c877a3a773de5b612fd52179815877e0ecfb847 https://ftp.debian.org/debian/pool/main/g/gcc-14/gcc-14_14.2.0-19.dsc /gcc-14_14.2.0-19.dsc
ADD --checksum=sha256:e162a5ef3f0077ecae598c6556908d2ab80841532df3398072a96a6df6e6aa29 https://ftp.debian.org/debian/pool/main/g/gcc-14/gcc-14_14.2.0.orig.tar.gz /gcc-14_14.2.0.orig.tar.gz
ADD --checksum=sha256:31cbab4bafa48aa1c540497bd8098cbcf98e673778f927651ed944709f687781 https://ftp.debian.org/debian/pool/main/g/gcc-14/gcc-14_14.2.0-19.debian.tar.xz /gcc-14_14.2.0-19.debian.tar.xz
ADD --checksum=sha256:809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03 https://github.com/openssl/openssl/releases/download/openssl-3.5.10/openssl-3.5.10.tar.gz /openssl.tar.gz

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS native-toolchain
RUN apt-get -o APT::Update::Error-Mode=any update \
    && apt-get install -y --no-install-recommends build-essential linux-libc-dev binutils bison gawk dpkg-dev texinfo python3 ca-certificates \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' linux-libc-dev)" ge 6.12.123-1 \
    && test "$(gcc -dumpfullversion)" = 14.2.0 && rm -rf /var/lib/apt/lists/*
ENV SOURCE_DATE_EPOCH=1794873600 TZ=UTC LC_ALL=C

# Build only the shared library with Debian flags and the pinned production changes.
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS sqlite-security
ENV SOURCE_DATE_EPOCH=1794873600 TZ=UTC LC_ALL=C
RUN apt-get -o APT::Update::Error-Mode=any update \
    && apt-get install -y --no-install-recommends build-essential linux-libc-dev tcl8.6-dev pkg-config patch xz-utils \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' linux-libc-dev)" ge 6.12.123-1 \
    && test "$(gcc -dumpfullversion)" = 14.2.0
WORKDIR /src
ADD --checksum=sha256:6d39ea6d031ff37fbc48a1bd3e589f046b745700db0b806b4cf04f2231179f00 https://snapshot.debian.org/file/388993319559627352c5ff1b6c8f9e47f5ba45da /inputs/source.tar.xz
ADD --checksum=sha256:3e2dcb4472f49f0407e93cbfe2854972e5f8d261ac1923dfec18024388542e93 https://snapshot.debian.org/file/dad3c90e291fc174de9cad019d2b64df5e6fef0b /inputs/sqlite3_3.55.0-1.debian.tar.xz
COPY deployment/vendors/sqlite-3.55.0/fts5-production.patch deployment/vendors/sqlite-3.55.0/maintenance.patch /inputs/
RUN tar -xf /inputs/source.tar.xz --strip-components=1 \
    && tar -xf /inputs/sqlite3_3.55.0-1.debian.tar.xz \
    && for p in $(grep '^[^#]' debian/patches/series); do patch --fuzz=0 -p1 < "debian/patches/$p" || exit 1; done \
    && echo '1ccef46fccb3f3bd4be13722192b3074d509515aeceb543988735dd4d4fc149c  /inputs/fts5-production.patch' | sha256sum -c - \
    && patch --fuzz=0 -p1 < /inputs/fts5-production.patch \
    && echo '5f940516cdaa38ea6052023fa9284a12cdfdf4f6a9769d8f8d2eb7eee0a7a5a6  /inputs/maintenance.patch' | sha256sum -c - \
    && patch --fuzz=0 -p1 < /inputs/maintenance.patch \
    && printf '%s\n' \
         '4defb9f3fa039cc95a95746983bdd6b9f111b44d0b386f4e8ffa346219d39db7  ext/fts3/fts3_write.c' \
         '53522694d3bf07d42ad1f744833bf5c2ddce73dc8d2b87be08b7ca4ef5efa899  ext/fts5/fts5Int.h' \
         '9179e2f6e9b2faf3466c072e9f83da0f68811a21e05fb0d503c4b617bf10eb75  ext/fts5/fts5_buffer.c' \
         '5af01ac83d1eccb04bab4713b7fbdcaebf1349f50245e9b632051defc6dcb049  ext/fts5/fts5_config.c' \
         'e73efb77ceedeecb251067e643e78bafd974f9f7e3045e2887e0061d1030cf26  ext/fts5/fts5_expr.c' \
         '01fd67cf056368faa65b824c3ccafbde817709059758ac886f90e47f622b0aa2  ext/fts5/fts5_index.c' \
         '7a0df83fa717c7ac952b796eb13a2886130491548df677780407a4e3b7776c2d  ext/fts5/fts5_main.c' \
         '493867a247b4a4d9b11b692deb5983ff6937f939803b33e18abe437b8a481a63  ext/fts5/fts5_storage.c' \
         '982545d56c222963e5de15513868d7ba7c12d746c90d2a8663470c663ba43b27  ext/fts5/fts5_vocab.c' \
         '66e11a8cd8de8a4a5244a77b212c4436eabcd64307dfe78dd835751a2f455cfd  ext/rtree/rtree.c' \
         'f6923b8a8d3ca5b4af0bf3383e41abd15fbd2663777edc7ef69456e13e95ff49  src/delete.c' \
         'fbf9ab47fdce404f2a5240b4d2b83fef93d18084578cb0f796027095b2e9c1f1  src/expr.c' \
         'b40c7b1757466bff9b3c188c2f70ff3c779b1fbe7df157be9031f0f3bb6fc418  src/json.c' \
       | sha256sum -c -
RUN sed '/^\s*dh_testdir$/d' debian/rules > /tmp/library.mk \
    && printf '\nshared: configure\n\t$(MAKE) -C debian/8.6 -j2 libsqlite3.so\n' >> /tmp/library.mk \
    && make -f /tmp/library.mk TCLV_SECONDARY= shared \
    && install -D -m 0644 debian/8.6/libsqlite3.so /out/usr/lib/x86_64-linux-gnu/libsqlite3.so.3.55.0 \
    && strip --strip-unneeded /out/usr/lib/x86_64-linux-gnu/libsqlite3.so.3.55.0 \
    && echo '4d2f168bac45565b18497d9d76d78cc9a49d24369dc295c969860a8d0b666b05  /out/usr/lib/x86_64-linux-gnu/libsqlite3.so.3.55.0' | sha256sum -c -

FROM native-toolchain AS glibc-security
COPY --from=agent-native-sources /glibc_2.43-7.dsc /glibc_2.43.orig.tar.xz /glibc_2.43-7.debian.tar.xz /inputs/
COPY deployment/vendors/agent-native-20261122/glibc-local-production-only.patch deployment/vendors/agent-native-20261122/glibc-iso2022-production-only.patch /patches/
COPY deployment/vendors/agent-native-20261122/glibc-stateful-charmaps.patch deployment/vendors/agent-native-20261122/glibc-catalog-locale.patch /patches/
COPY deployment/vendors/agent-native-20261122/glibc-regex-regs.patch deployment/vendors/agent-native-20261122/glibc-res-noaaaa.patch /patches/
WORKDIR /build
RUN echo 'a99e5beb8f568765d191f3d0d074cf6b60d2c89dec84f2f4bb70573e52e0a835  /inputs/glibc_2.43-7.dsc' | sha256sum -c - \
    && dpkg-source -x /inputs/glibc_2.43-7.dsc /src \
    && patch -d /src -p1 --fuzz=0 < /patches/glibc-local-production-only.patch \
    && patch -d /src -p1 --fuzz=0 < /patches/glibc-iso2022-production-only.patch \
    && patch -d /src -p1 --fuzz=0 < /patches/glibc-stateful-charmaps.patch \
    && patch -d /src -p1 --fuzz=0 < /patches/glibc-catalog-locale.patch \
    && patch -d /src -p1 --fuzz=0 < /patches/glibc-regex-regs.patch \
    && patch -d /src -p1 --fuzz=0 < /patches/glibc-res-noaaaa.patch \
    && ln -s x86_64-linux-gnu/asm /usr/include/asm \
    && /src/configure --prefix=/usr --libdir=/usr/lib/x86_64-linux-gnu --with-headers=/usr/include \
        --enable-kernel=4.19 --enable-stack-protector=strong --enable-bind-now --disable-werror \
    && (make -j4 > /build/make.log 2>&1 || { tail -25 /build/make.log; exit 1; }) \
    && install -D /build/libc.so /out/usr/lib/x86_64-linux-gnu/libc.so.6 \
    && install -D /build/elf/ld.so /out/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2 \
    && for module in UHC ISO-2022-CN-EXT IBM1390 IBM1399; do \
         install -D -m 0644 "/build/iconvdata/$module.so" "/out/usr/lib/x86_64-linux-gnu/gconv/$module.so" || exit; \
       done \
    && find /out/usr/lib -type f -name '*.so*' -exec strip --strip-unneeded '{}' + \
    && install -D -m 0644 /src/COPYING.LIB /out/usr/share/licenses/glibc-source/COPYING.LIB

FROM native-toolchain AS stdcxx-security
COPY --from=agent-native-sources /gcc-14_14.2.0-19.dsc /gcc-14_14.2.0.orig.tar.gz /gcc-14_14.2.0-19.debian.tar.xz /inputs/
COPY deployment/vendors/agent-native-20261122/gcc-filebuf-production-only.patch /inputs/gcc-filebuf-production-only.patch
WORKDIR /build
RUN echo '7db1e202cce66617e9134a662c877a3a773de5b612fd52179815877e0ecfb847  /inputs/gcc-14_14.2.0-19.dsc' | sha256sum -c - \
    && dpkg-source -x /inputs/gcc-14_14.2.0-19.dsc /debian-gcc \
    && mkdir /src /build/config-headers \
    && tar -xJf /debian-gcc/gcc-14.2.0-dfsg.tar.xz -C /src --strip-components=1 \
    && patch -d /src -p1 --fuzz=0 < /inputs/gcc-filebuf-production-only.patch \
    && ln -s /src/libgcc/gthr-posix.h /build/config-headers/gthr-default.h \
    && CPPFLAGS='-I/build/config-headers -I/src/libgcc' \
       /src/libstdc++-v3/configure --prefix=/usr --libdir=/usr/lib/x86_64-linux-gnu \
         --disable-multilib --enable-shared --disable-static --disable-libstdcxx-pch --enable-libstdcxx-threads \
    && grep -F '#define _GLIBCXX_HAS_GTHREADS 1' /build/config.h \
    && (make -j4 > /build/make.log 2>&1 || { tail -25 /build/make.log; exit 1; }) \
    && install -D src/.libs/libstdc++.so.6.0.33 /out/usr/lib/x86_64-linux-gnu/libstdc++.so.6.0.33 \
    && strip --strip-unneeded /out/usr/lib/x86_64-linux-gnu/libstdc++.so.6.0.33 \
    && install -D -m 0644 /src/COPYING3 /out/usr/share/licenses/gcc-source/COPYING3 \
    && install -D -m 0644 /src/COPYING.RUNTIME /out/usr/share/licenses/gcc-source/COPYING.RUNTIME

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS openssl-security
# The fixed 3.5.10 release includes the preceding 3.5 fixes.
COPY --from=agent-native-sources /openssl.tar.gz /tmp/openssl.tar.gz
RUN apt-get -o APT::Update::Error-Mode=any update \
    && apt-get install -y --no-install-recommends build-essential linux-libc-dev perl \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' linux-libc-dev)" ge 6.12.123-1 \
    && rm -rf /var/lib/apt/lists/*
COPY deployment/vendors/agent-native-20261122/CVE-2026-95690.patch deployment/vendors/agent-native-20261122/CVE-2026-121481.patch deployment/vendors/agent-native-20261122/CVE-2026-120664.patch deployment/vendors/agent-native-20261122/CVE-2026-133887.patch deployment/vendors/agent-native-20261122/CVE-2026-72896.patch deployment/vendors/agent-native-20261122/CVE-2026-107495.patch deployment/vendors/agent-native-20261122/CVE-2026-136763.patch /patches/
WORKDIR /src
RUN echo '809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03  /tmp/openssl.tar.gz' | sha256sum -c - \
    && tar -xzf /tmp/openssl.tar.gz --strip-components=1 \
    && patch -p1 --fuzz=0 < /patches/CVE-2026-95690.patch \
    && patch -p1 --fuzz=0 < /patches/CVE-2026-121481.patch \
    && patch -p1 --fuzz=0 < /patches/CVE-2026-120664.patch \
    && patch -p1 --fuzz=0 < /patches/CVE-2026-133887.patch \
    && patch -p1 --fuzz=0 < /patches/CVE-2026-72896.patch \
    && patch -p1 --fuzz=0 < /patches/CVE-2026-107495.patch \
    && patch -p1 --fuzz=0 < /patches/CVE-2026-136763.patch \
    && printf '%s\n' \
         'fecae64f51bfe03af5460e84d94a0e33bbfb404c3148935611b55aaea9c36ebf  crypto/rsa/rsa_ossl.c' \
         '302d3087dbacf37ae85fca1d7e6685fe7941fd83972123f91d68f4717fd62508  providers/implementations/ciphers/cipher_aes_ccm_hw_s390x.inc' \
         'c903d5754868133c9f0836486e015c0d1454ba96b46ac4ae93b49d7aee149b89  providers/implementations/ciphers/ciphercommon_ccm.c' \
         '0cf00ea9f3599b04b46c58b93762bf262bda7e3ac93120259caa5f45e5544df9  providers/implementations/ciphers/ciphercommon_ccm_hw.c' \
         'b8896e45ad51a717e1e781e6fbeb605bf62f56b2b4d8dee2733b484a4af1f672  providers/implementations/include/prov/ciphercommon_ccm.h' \
         '76947587a096f3066f1270a6af9a4b09d7400caed53d459fad5f764fb2fe07c0  ssl/statem/statem_lib.c' \
       | sha256sum -c - \
    && ./Configure linux-x86_64 shared no-tests --prefix=/usr --libdir=lib/x86_64-linux-gnu --openssldir=/usr/lib/ssl \
    && SOURCE_DATE_EPOCH=1794873600 make -j4 build_libs \
    && strip --strip-unneeded libcrypto.so.3 libssl.so.3 \
    && install -m 0644 -D libcrypto.so.3 /out/usr/lib/x86_64-linux-gnu/libcrypto.so.3 \
    && install -m 0644 -D libssl.so.3 /out/usr/lib/x86_64-linux-gnu/libssl.so.3 \
    && install -m 0644 -D LICENSE.txt /out/usr/share/licenses/openssl-source/LICENSE.txt \
    && mkdir -p /out/usr/share/deepresearch \
    && printf '%s\n' openssl-3.5.10 > /out/usr/share/deepresearch/openssl-revision \
    && cd /out && sha256sum usr/lib/x86_64-linux-gnu/libcrypto.so.3 usr/lib/x86_64-linux-gnu/libssl.so.3 > usr/share/deepresearch/openssl-libraries.sha256
# DockerHub3.11.18 tags were not published at verification time. Build the
# official signed CPython release using its pinned upstream slim recipe.
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS python-toolchain
# Keep the compiler packages inspectable before CPython removes its build dependencies.
RUN apt-get -o APT::Update::Error-Mode=any update \
    && apt-get install -y --no-install-recommends ca-certificates netbase tzdata \
    && apt-mark showmanual > /tmp/python-runtime-packages \
    && apt-get install -y --no-install-recommends \
        dpkg-dev g++ gcc gnupg libbluetooth-dev libbz2-dev libc6-dev libdb-dev libffi-dev \
        libgdbm-dev liblzma-dev libncursesw5-dev libreadline-dev libsqlite3-dev libssl-dev \
        make tk-dev uuid-dev wget xz-utils zlib1g-dev linux-libc-dev \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' linux-libc-dev)" ge 6.12.123-1 \
    && apt-get dist-clean

FROM python-toolchain AS python-security
# CPython embeds its compiler date in the shared library. Pin it for the runtime byte check.
ARG PYTHON_BUILD_JOBS=4
ARG SOURCE_DATE_EPOCH=1794873600
ENV PATH=/usr/local/bin:$PATH LANG=C.UTF-8 \
    PYTHON_RELEASE_FINGERPRINT=A035C8C19219BA821ECEA86B64E628F8D684696D \
    PYTHON_VERSION=3.11.18 \
    PYTHON_SHA256=9120e0a653868f6e3698d36cdd99e5a58903ec9469e448f21d98f7b16d8fa290
ADD --checksum=sha256:9120e0a653868f6e3698d36cdd99e5a58903ec9469e448f21d98f7b16d8fa290 https://www.python.org/ftp/python/3.11.18/Python-3.11.18.tar.xz /tmp/Python.tar.xz
COPY deployment/vendors/python311/release-key.asc /tmp/python-release-key.asc
COPY deployment/vendors/python311/build-python.sh /tmp/build-python.sh
RUN sh /tmp/build-python.sh

# Keep the native build dependencies out of the Agent runtime.
FROM scratch AS meteor-tools
ADD --checksum=sha256:e74edd2cf7d0f1f1383b4f00eb90c843750bc489e2ccf7214e6476678a907425 https://static.rust-lang.org/dist/2026-04-16/cargo-1.95.0-x86_64-unknown-linux-gnu.tar.xz /tools/cargo-1.95.0-x86_64-unknown-linux-gnu.tar.xz
ADD --checksum=sha256:047ea7098803d3500fa1072e9cee5392697e21525559e4458128a2bf874aa382 https://static.rust-lang.org/dist/2026-04-16/rust-std-1.95.0-x86_64-unknown-linux-gnu.tar.xz /tools/rust-std-1.95.0-x86_64-unknown-linux-gnu.tar.xz
ADD --checksum=sha256:8426a3d170a5879f5682f5fbdd024a1779b3951e7baba685af2d6dc32a6dfc15 https://static.rust-lang.org/dist/2026-04-16/rustc-1.95.0-x86_64-unknown-linux-gnu.tar.xz /tools/rustc-1.95.0-x86_64-unknown-linux-gnu.tar.xz
ADD --checksum=sha256:9b00f3605010486727a61e13927c01ea67f2028a1af50c6f72624c4726a4104f https://files.pythonhosted.org/packages/dd/7f/108d9e0315119c8fb771d96ed4c883007ef539c26cb8348c8e4771c20ee2/maturin-1.17.3-py3-none-manylinux2010_x86_64.manylinux_2_12_x86_64.musllinux_1_1_x86_64.whl /tools/maturin-1.17.3-py3-none-manylinux2010_x86_64.manylinux_2_12_x86_64.musllinux_1_1_x86_64.whl

FROM native-toolchain AS python-deps
COPY --from=python-security /usr/local/ /usr/local/
COPY --from=uv /uv /usr/local/bin/uv
ENV LD_LIBRARY_PATH=/usr/local/lib PATH=/opt/rust/bin:/usr/local/bin:$PATH \
    CARGO_HOME=/cargo CARGO_BUILD_JOBS=3 CARGO_NET_OFFLINE=true \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON=/usr/local/bin/python3.11
WORKDIR /tmp/rust
RUN --network=none --mount=type=bind,from=meteor-tools,source=/tools,target=/tools \
    set -eu; for archive in /tools/*.tar.xz; do \
        tar xJf "$archive"; \
        "./$(basename "$archive" .tar.xz)/install.sh" --prefix=/opt/rust --disable-ldconfig; \
    done
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY deployment/vendors/pillow-13.0.0/pillow-13.0.0.tar.gz ./deployment/vendors/pillow-13.0.0/
COPY deployment/vendors/meteorjson-3.13.0/meteorjson-3.13.0.tar.gz deployment/vendors/meteorjson-3.13.0/rustc-wrapper.sh ./deployment/vendors/meteorjson-3.13.0/
RUN chmod 755 deployment/vendors/meteorjson-3.13.0/rustc-wrapper.sh
ENV RUSTC_WRAPPER=/app/deployment/vendors/meteorjson-3.13.0/rustc-wrapper.sh
RUN --mount=type=bind,from=meteor-tools,source=/tools,target=/tools \
    uv sync --frozen --no-dev --no-install-project --no-python-downloads --link-mode=copy \
        --no-index --find-links=/tools \
    && echo "4bf90bef91efc0379bc57f6b2690a058a414a9b97124aba610330f6d0f582b36  /opt/venv/lib/python3.11/site-packages/PIL/_imagingmath.cpython-311-x86_64-linux-gnu.so" | sha256sum -c - \
    && uv pip check --python /opt/venv/bin/python \
    && /opt/venv/bin/python -B -c "from importlib.util import find_spec; import meteorjson; assert find_spec('orjson') is None"

FROM python-security AS builder
# Debian 13 has no fixed SQLite package yet. This official Debian package keeps
# the same SONAME and needs libc >=2.38 (the pinned Debian 13 runtime has 2.41).
ADD --checksum=sha256:ffc824ffcf0031d997987da0fcca9991bf0e58b650e96f7f1625bef18d1ebfb0 https://snapshot.debian.org/file/3497aa47974951a3d9385beb9bd7f4559a13a4f5 /tmp/sqlite.deb
ADD --checksum=sha256:8506ce550a81ac14b047608e0df121037d9cbb10c3cc28446f68cf8c1d9d31ce https://deb.debian.org/debian/pool/main/z/zlib/zlib1g_1.3.dfsg+really1.3.2-4_amd64.deb /tmp/zlib.deb
# Debian's fixed liblzma retains the SONAME and requires glibc >=2.38.
ADD --checksum=sha256:90a74c66778460125de9ad0858edb122567177f60c0a6d7ec37bbb563a392dc4 https://deb.debian.org/debian/pool/main/x/xz-utils/liblzma5_5.8.5-1_amd64.deb /tmp/liblzma.deb
RUN dpkg -i /tmp/sqlite.deb /tmp/zlib.deb /tmp/liblzma.deb \
    && test "$(dpkg-query -W -f='${Version}' libsqlite3-0)" = '3.55.0-1' \
    && test "$(dpkg-query -W -f='${Version}' zlib1g)" = '1:1.3.dfsg+really1.3.2-4' \
    && test "$(dpkg-query -W -f='${Version}' liblzma5)" = '5.8.5-1' \
    && python3 -c 'import sqlite3,zlib; assert sqlite3.sqlite_version == "3.55.0"; assert zlib.ZLIB_RUNTIME_VERSION == "1.3.2"'
RUN apt-get update && apt-get upgrade -y \
    && cd /tmp && apt-get download ca-certificates=20250419+deb13u1 \
    && echo 'c10585ac22c7f617a73d394eea29ba71d0356f350ae973b19043d1b017f80f54  ca-certificates_20250419+deb13u1_all.deb' | sha256sum -c - \
    && apt-get install -y --no-install-recommends /tmp/ca-certificates_20250419+deb13u1_all.deb \
    && update-ca-certificates --fresh && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" DATA_DIR=/data
COPY --from=python-deps /opt/venv/ /opt/venv/
RUN mkdir /data && chown 10001:10001 /data
COPY deployment/vendors/python311/source-lock.json /usr/local/share/deepresearch-python-source.json
COPY scripts/prepare_python_runtime.py /tmp/prepare_python_runtime.py
COPY scripts/prepare_runtime_trust.py /tmp/prepare_runtime_trust.py
# The interpreter is already linked. Its development startup object stays out of the runtime.
RUN python /tmp/prepare_python_runtime.py \
    && rm /usr/local/lib/python3.11/config-*/python.o

FROM builder AS runtime-package
COPY --from=runtime-base / /runtime-root/
COPY --from=openssl-security /out/ /runtime-root/
# The Debian 13 base still carries affected glibc 2.41. Keep the compiler and
# build environment unchanged; stage the complete matched official runtime.
ADD --checksum=sha256:5c71715c51103beb4fbba9fe9f8dff604af6610dfa71c70bff342f54a7860803 https://snapshot.debian.org/file/d3b47ff25250d1e0065ca0b39417fc55b4e8e341 /tmp/glibc/libc6_2.43-7_amd64.deb
ADD --checksum=sha256:8abae40b5e2bfca58fbc838329b48f525c98463e930b8d3ed075d0c9e960a57a https://snapshot.debian.org/file/f7353c567e8d0af7a69e8c3773ca112730c61e88 /tmp/glibc/libc-gconv-modules-extra_2.43-7_amd64.deb
COPY scripts/stage_glibc_runtime.py /tmp/stage_glibc_runtime.py
RUN python /tmp/stage_glibc_runtime.py --runtime-root /runtime-root --archives /tmp/glibc
COPY --from=glibc-security /out/ /runtime-root/
COPY --from=stdcxx-security /out/ /runtime-root/
# Replace complete trust trees before flattening: an overlay on runtime-base
# alone would retain obsolete named/hashed certificate files that were removed.
RUN python /tmp/prepare_runtime_trust.py --runtime-root /runtime-root --kind ca

COPY backend /agent-source/
RUN rm -f /agent-source/Dockerfile

FROM scratch
COPY --from=runtime-package /runtime-root/ /
COPY --from=builder /usr/local /usr/local
COPY deployment/vendors/meteorjson-3.13.0/meteorjson-3.13.0.tar.gz deployment/vendors/meteorjson-3.13.0/meteorjson-notices.zip /app/deployment/vendors/meteorjson-3.13.0/
COPY --from=builder /opt/venv /opt/venv
# Keep Debian package metadata and SONAME links. Replace the payload after staging.
COPY --from=builder /runtime/ /
COPY --from=sqlite-security /out/ /
COPY --from=builder /usr/share/doc/liblzma5/copyright /usr/share/doc/liblzma5/copyright
COPY deployment/security/agent-glibc-runtime-20261110.json /usr/local/share/deepresearch-glibc-source.json
COPY deployment/vendors/agent-native-20261122/source.lock.json /usr/local/share/deepresearch-agent-native-source.json
COPY --from=builder --chown=10001:10001 /data /data
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:/usr/local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt LD_LIBRARY_PATH=/usr/local/lib DATA_DIR=/data
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY deployment/vendors/pillow-13.0.0/pillow-13.0.0.tar.gz ./deployment/vendors/pillow-13.0.0/
COPY alembic.ini ./
COPY migrations ./migrations
COPY --from=runtime-package /agent-source/ ./backend
COPY scripts/migrate_legacy_sqlite.py ./scripts/migrate_legacy_sqlite.py
COPY scripts/alert_relay_service.py ./scripts/alert_relay_service.py
COPY scripts/bootstrap_services.py scripts/migrate_services.py scripts/ops_metrics.py scripts/rebuild_lexical_index.py ./scripts/
COPY scripts/embedding_migration.py scripts/openai_smoke.py ./scripts/
USER 0:0
RUN ["python", "-c", "import pathlib,hashlib,json; root=pathlib.Path('/app'); manifest={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and '__pycache__' not in p.parts}; (root/'source-fingerprint.json').write_text(json.dumps(manifest,sort_keys=True),encoding='utf-8')"]
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]
CMD ["uvicorn", "backend.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
