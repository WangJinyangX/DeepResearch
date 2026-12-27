# Milvus Noble glibc security continuation (2026-12-24)

The Ubuntu Noble glibc source and libc6/libc-bin binaries are fixed to
2.39-0ubuntu8.14 from the official Ubuntu security snapshot. The build uses the
[upstream tarball and signature](../runtime-20261202/glibc/) together with
[the 8.14 packaging](glibc/). It retains the signed base-package indexes
for all other packages. The new
signed security index is a separate input for the two exact glibc upgrades;
the package plan rejects any additional upgrade or removal.

- [Ubuntu security notice USN-9923-1](https://ubuntu.com/security/notices/USN-9923-1)
- [Official Ubuntu snapshot](https://snapshot.ubuntu.com/ubuntu/20261224T000000Z/)
- [Ubuntu Noble CVE-2026-126765](https://ubuntu.com/security/CVE-2026-126765)
- [Ubuntu Noble CVE-2026-121757](https://ubuntu.com/security/CVE-2026-121757)
- [Ubuntu Noble CVE-2026-145112](https://ubuntu.com/security/CVE-2026-145112)

The signed source index identifies the new Debian patch archive and source
description and the same upstream source tarball retained in
[runtime-20261202/glibc](../runtime-20261202/glibc/).
The recipe verifies the archive signature, the exact signed source/binary
index digests, and the actual source files before its normal complete source
build. Only source material and signed public indexes are maintained here;
the official binary packages are obtained from Ubuntu and verified against
their signed metadata.

The previous locally applied security patches remain in their original source
locations for historical review. Five complete patches and one original
production section are already present in the signed Ubuntu patch series, as
confirmed by exact source comparison. Ubuntu's maintained fixes for
CVE-2026-126765 and CVE-2026-146837 replace the earlier different local
implementations; this is a supported vendor fix, not a claim of identical
patch bytes. The original still-required CVE-2026-121757 production section is
retained byte-for-byte, and the original CVE-2026-145112 patch remains active.
The old and new source evidence are separate.

All checks for the actual rebuilt glibc, loader, conversion modules, native
payload, signed package inventory, scanner findings and application runtime
remain required. Source correspondence alone is not a completed build,
security acceptance, or runtime distribution approval.
