# Milvus Noble runtime libraries (retained 2026-12-02 inputs)

For the current signed glibc security continuation, see [runtime-20261224](../runtime-20261224/README.md). The following records describe the earlier glibc revision and the retained base indexes; the [earlier package sources](https://github.com/WangJinyangX/DeepResearch/tree/b4bd48e0c98536f142c0c15243b377991700c2f5/deployment/vendors/milvus/runtime-20261202/glibc) remain available for historical replay.

The Noble runtime keeps its Ubuntu package database. Its image recipe rebuilds selected ELF files from pinned sources and verifies the resulting file digests against the scanned root filesystem. The security check retains the original Ubuntu scanner results alongside the source and runtime evidence.

- The previous glibc build used Ubuntu `2.39-0ubuntu8.12` from the 2026-12-01 Ubuntu Snapshot. The two patches here contain the production changes from the GNU stable fixes for [CVE-2026-100290](https://sourceware.org/git/?p=glibc.git;a=commit;h=fcfb867c58ab5dc402a072fe23534fa3b8ff2616) and [CVE-2026-115819](https://sourceware.org/git/?p=glibc.git;a=commit;h=063fdd4c7e034dfc1a0f14dbf3a9718a502033cf). The recipe also applies the existing GNU libc production patches in `agent-native-20261122` for glob and the affected conversion modules.
- OpenSSL uses release `3.5.10`. The recipe verifies its archive checksum and the OpenPGP signature against the official primary fingerprint `B146647E45A7B33947AB226B2A2C87D161692D40`. The root filesystem uses the rebuilt shared libraries and provider modules. [OpenSSL source and signing keys](https://www.openssl-library.org/source/).
- Zstandard uses the official `1.6.0` release archive and installs its versioned shared library while preserving the `libzstd.so.1` ABI link. [Zstandard v1.6.0](https://github.com/meta/zstd/releases/tag/v1.6.0).
- The Noble runtime installs Ubuntu's Cyrus SASL `2.1.28+dfsg1-5ubuntu3.2` from the signed Noble repository. [Ubuntu SASL security record](https://ubuntu.com/security/CVE-2026-107161).

## Retained Ubuntu build inputs

`glibc/` preserves the shared upstream source archive and signature. The [current Ubuntu source descriptor and patch archive](../runtime-20261224/glibc/) supply the 8.14 revision. The recipe checks all four SHA-256 digests before `dpkg-source`. The files retain their upstream license notices. [Ubuntu source snapshot](https://snapshot.ubuntu.com/ubuntu/20261201T000000Z/pool/main/g/glibc/) · [Upstream signature in the Ubuntu archive](https://archive.ubuntu.com/ubuntu/pool/main/g/glibc/)

`noble-indexes/` preserves the original `main` amd64 indexes for `noble`, `noble-updates` and `noble-security`. The recipe verifies each `InRelease` with the Ubuntu archive keyring and verifies the corresponding `Packages.xz` using its signed digest. APT and `apt-helper` fetch the packages from public archives with the locked versions and hashes. [Ubuntu package index snapshot](https://snapshot.ubuntu.com/ubuntu/20261202T020000Z/)
