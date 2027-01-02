# Etcd 的固定 Debian 时区包

Etcd 使用 Debian 官方的 `tzdata` 和 `tzdata-legacy`，版本均为 `2026f-0+deb13u1`。构建从 Git 上下文复制两个原包，安装前校验 SHA256，打包时核对两份真实版本记录。旧版 2026e 在更新后的构建环境会触发 APT 降级保护。共享打包脚本和历史锁保持原样，当前版本由 Etcd 配方显式指定。

`provenance.json` 记录包大小、散列、来源及对应源码。用同目录的 Debian archive keyring 复核 `InRelease.20270102` 的两份签名，再按其中的 SHA256 校验 `Packages.20270102.xz` 和包条目。签名索引只证明这批固定输入的来源。其余构建工具继续使用实时认证的 APT 索引并检查有效期。

两个原包的版权文件分别保存在同名的 `.copyright` 文件中。IANA 时区数据属于公有领域。本目录的 `.gitattributes` 防止父目录的文本规则改写包和签名材料。
