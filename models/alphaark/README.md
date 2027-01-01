# AlphaArk 离线教练组件

作者 Archettto，来源 [AlphaArk v0.3.2](https://github.com/Archettto/alpha-ark/releases/tag/v0.3.2)。仅供个人非商业用途。未经修改的经济网络 econ-v0.3.2 与站位生成器 placement-v0.2.0.genrs 按 [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) 分发。仅包含推理所需权重。

引擎按 GPL-3.0-or-later 提供，见 LICENSE 和 NOTICE.md。engine-source.zip 含Rust 引擎源码（已修改 src/version.rs，使版本表相对于可执行文件加载）、Cargo.toml 和锁文件。StrongholdAssistant 添加独立入口 alpha_snapshot.rs，支持实况快照、候选评分、站位与试战。源码仓库中入口位于 tools/alpha_snapshot.rs。将入口放入解压目录的 src/bin，在该目录运行 cargo build --locked --release --bin alpha_snapshot 即可重新构建。桌面包中的引擎是独立进程。

赛季数据来自 AlphaArk v0.3.2 和 [Stronghold-Protocol](https://github.com/sganggs/Stronghold-Protocol) 的 act3autochess-v3_1_1。游戏及衍生数据权利归原权利人，详见 NOTICE.md。非官方同人项目。
