# dsh-Go 目录与引用关系

对照 [文件索引](inventory.tsv) 和 [引用明细](imports.tsv)。每条明细可从第一列文件的第二列行号跳到第三列文件。目录链接指向电脑上的参考仓库。

本次复核 8,605 个源码、测试与生成文件的内容摘要，识别 29,816 处库内显式引用。按目录分组，行数含测试、生成文件和注释。依赖按引用处数列出前三项。

只统计可在本库解析到文件的字面引用，含 Dart 的 part 和 export。Java/Kotlin 仅匹配已知同名文件，Python 仅检查同级路径。运行时注入、频道协议、补丁、平台隐式绑定和第三方包需另查。空白不代表没有依赖。引用也不等于函数调用。

| 目录 | 源码 | 测试 | 生成 | 行数 | 主要引用目录 |
|---|---:|---:|---:|---:|---|
| [.github/scripts](../../../../../reference/dsh-Go/.github/scripts) | 4 | 0 | 0 | 189 |  |
| [app/android](../../../../../reference/dsh-Go/app/android) | 475 | 500 | 0 | 197180 |  |
| [app/assets](../../../../../reference/dsh-Go/app/assets) | 43 | 0 | 0 | 21289 |  |
| [app/integration_test](../../../../../reference/dsh-Go/app/integration_test) | 0 | 4 | 0 | 1097 | app/lib/ui (8)、app/lib/desktop (6)、app/lib/companion (5) |
| [app/ios](../../../../../reference/dsh-Go/app/ios) | 79 | 0 | 0 | 30581 |  |
| [app/lib](../../../../../reference/dsh-Go/app/lib) | 2 | 0 | 0 | 432 | app/lib/ui (14)、app/lib/state (12)、app/lib/companion (4) |
| [app/lib/clipboard](../../../../../reference/dsh-Go/app/lib/clipboard) | 3 | 0 | 0 | 235 | app/lib/l10n (1)、app/lib/state (1) |
| [app/lib/companion](../../../../../reference/dsh-Go/app/lib/companion) | 92 | 0 | 0 | 36367 | packages/dsh_client (44)、app/lib/state (35)、app/lib/l10n (7) |
| [app/lib/desktop](../../../../../reference/dsh-Go/app/lib/desktop) | 28 | 0 | 0 | 6681 | app/lib/ui (53)、app/lib/state (19)、app/lib/l10n (11) |
| [app/lib/dev](../../../../../reference/dsh-Go/app/lib/dev) | 6 | 0 | 0 | 1609 | app/lib/state (6)、app/lib/pets (5)、packages/dsh_client (3) |
| [app/lib/diagnostics](../../../../../reference/dsh-Go/app/lib/diagnostics) | 14 | 0 | 0 | 3213 | app/lib/state (15)、app/lib/runtime (6)、app/lib/l10n (2) |
| [app/lib/feel](../../../../../reference/dsh-Go/app/lib/feel) | 2 | 0 | 0 | 853 |  |
| [app/lib/forum](../../../../../reference/dsh-Go/app/lib/forum) | 9 | 0 | 1 | 3627 | app/lib/l10n (5)、app/lib/share_code (4)、app/lib/state (3) |
| [app/lib/l10n](../../../../../reference/dsh-Go/app/lib/l10n) | 2 | 0 | 7 | 304437 |  |
| [app/lib/launch](../../../../../reference/dsh-Go/app/lib/launch) | 8 | 0 | 0 | 2622 | app/lib/plugins (2)、app/lib/runtime (1) |
| [app/lib/links](../../../../../reference/dsh-Go/app/lib/links) | 10 | 0 | 0 | 1249 | app/lib/state (8)、app/lib/ui (6)、app/lib/l10n (4) |
| [app/lib/media](../../../../../reference/dsh-Go/app/lib/media) | 4 | 0 | 0 | 1016 | app/lib/state (4)、app/lib/l10n (2)、packages/dsh_client (2) |
| [app/lib/notify](../../../../../reference/dsh-Go/app/lib/notify) | 6 | 0 | 0 | 2410 | app/lib/pets (5)、app/lib/state (4)、packages/dsh_client (3) |
| [app/lib/performance](../../../../../reference/dsh-Go/app/lib/performance) | 3 | 0 | 0 | 692 | app/lib/state (1) |
| [app/lib/pets](../../../../../reference/dsh-Go/app/lib/pets) | 18 | 0 | 2 | 6523 | app/lib/state (23)、app/lib/workshop (3)、app/lib/l10n (3) |
| [app/lib/phone](../../../../../reference/dsh-Go/app/lib/phone) | 29 | 0 | 0 | 8208 | packages/dsh_client (8)、app/lib/state (6)、app/lib/secrets (1) |
| [app/lib/plugins](../../../../../reference/dsh-Go/app/lib/plugins) | 21 | 0 | 0 | 5324 | app/lib/state (20)、app/lib/ui (13)、packages/dsh_client (9) |
| [app/lib/remote](../../../../../reference/dsh-Go/app/lib/remote) | 21 | 0 | 0 | 6128 | packages/dsh_client (9)、app/lib/l10n (7)、packages/dsh_remote (6) |
| [app/lib/runtime](../../../../../reference/dsh-Go/app/lib/runtime) | 17 | 0 | 0 | 3264 | app/lib/state (20)、packages/dsh_client (4)、app/lib/l10n (2) |
| [app/lib/secrets](../../../../../reference/dsh-Go/app/lib/secrets) | 1 | 0 | 0 | 73 |  |
| [app/lib/share_code](../../../../../reference/dsh-Go/app/lib/share_code) | 18 | 0 | 1 | 6999 | app/lib/state (13)、app/lib/l10n (7)、packages/dsh_client (6) |
| [app/lib/share_hosted](../../../../../reference/dsh-Go/app/lib/share_hosted) | 5 | 0 | 0 | 887 | app/lib/l10n (2)、app/lib/links (1)、app/lib/secrets (1) |
| [app/lib/speech](../../../../../reference/dsh-Go/app/lib/speech) | 14 | 0 | 0 | 3722 | app/lib/state (12)、app/lib/companion (6)、packages/dsh_client (3) |
| [app/lib/state](../../../../../reference/dsh-Go/app/lib/state) | 197 | 0 | 0 | 59702 | packages/dsh_client (103)、app/lib/l10n (59)、app/lib/runtime (33) |
| [app/lib/tavern](../../../../../reference/dsh-Go/app/lib/tavern) | 52 | 0 | 0 | 15966 | packages/dsh_tavern (23)、app/lib/wallpaper (4)、app/lib/state (2) |
| [app/lib/themes](../../../../../reference/dsh-Go/app/lib/themes) | 8 | 0 | 0 | 5351 | app/lib/workshop (4)、app/lib/pets (3)、app/lib/l10n (1) |
| [app/lib/ui](../../../../../reference/dsh-Go/app/lib/ui) | 939 | 0 | 2 | 344194 | app/lib/state (1203)、app/lib/l10n (631)、app/lib/feel (269) |
| [app/lib/ui_config](../../../../../reference/dsh-Go/app/lib/ui_config) | 13 | 0 | 0 | 4074 | app/lib/state (10)、app/lib/ui (9)、app/lib/l10n (7) |
| [app/lib/update](../../../../../reference/dsh-Go/app/lib/update) | 9 | 0 | 0 | 1974 |  |
| [app/lib/usage](../../../../../reference/dsh-Go/app/lib/usage) | 4 | 0 | 0 | 1649 | app/lib/state (6)、app/lib/runtime (2)、packages/dsh_client (1) |
| [app/lib/voice](../../../../../reference/dsh-Go/app/lib/voice) | 12 | 0 | 0 | 1872 | app/lib/state (3) |
| [app/lib/wallpaper](../../../../../reference/dsh-Go/app/lib/wallpaper) | 7 | 0 | 0 | 1598 | app/lib/themes (5)、app/lib/launch (4)、app/lib/runtime (1) |
| [app/lib/whale_island](../../../../../reference/dsh-Go/app/lib/whale_island) | 4 | 0 | 0 | 1013 |  |
| [app/lib/workshop](../../../../../reference/dsh-Go/app/lib/workshop) | 8 | 0 | 0 | 2372 | app/lib/update (7)、app/lib/pets (5)、app/lib/themes (3) |
| [app/ohos](../../../../../reference/dsh-Go/app/ohos) | 125 | 0 | 0 | 20878 | runtime/ohos (2) |
| [app/test](../../../../../reference/dsh-Go/app/test) | 0 | 1 | 0 | 16 | app/test/support (2) |
| [app/test/access](../../../../../reference/dsh-Go/app/test/access) | 0 | 12 | 0 | 2405 | app/lib/ui (30)、app/lib/state (27)、app/lib/runtime (15) |
| [app/test/account](../../../../../reference/dsh-Go/app/test/account) | 0 | 7 | 0 | 2143 | app/lib/state (19)、app/lib/ui (16)、packages/dsh_client (6) |
| [app/test/agents](../../../../../reference/dsh-Go/app/test/agents) | 0 | 11 | 0 | 4522 | app/lib/state (50)、app/lib/ui (47)、packages/dsh_client (10) |
| [app/test/arch](../../../../../reference/dsh-Go/app/test/arch) | 0 | 2 | 0 | 236 | app/tool (2)、app/lib/companion (2) |
| [app/test/bots](../../../../../reference/dsh-Go/app/test/bots) | 0 | 47 | 0 | 7380 | app/lib/ui (117)、app/lib/state (87)、app/test/chat (39) |
| [app/test/chat](../../../../../reference/dsh-Go/app/test/chat) | 0 | 258 | 0 | 65839 | app/lib/ui (815)、app/lib/state (458)、packages/dsh_client (153) |
| [app/test/clipboard](../../../../../reference/dsh-Go/app/test/clipboard) | 0 | 6 | 0 | 788 | app/lib/state (4)、app/lib/ui (3)、app/lib/clipboard (3) |
| [app/test/common](../../../../../reference/dsh-Go/app/test/common) | 0 | 19 | 0 | 4125 | app/lib/ui (87)、app/lib/state (17)、app/test/shell (5) |
| [app/test/community](../../../../../reference/dsh-Go/app/test/community) | 0 | 3 | 0 | 459 | app/lib/ui (5)、app/lib/state (4)、packages/dsh_client (1) |
| [app/test/companion](../../../../../reference/dsh-Go/app/test/companion) | 0 | 154 | 0 | 93172 | app/lib/companion (535)、app/lib/ui (158)、app/lib/state (144) |
| [app/test/cordis](../../../../../reference/dsh-Go/app/test/cordis) | 0 | 3 | 0 | 478 | app/lib/ui (9)、app/lib/state (7)、app/test/shell (3) |
| [app/test/desktop](../../../../../reference/dsh-Go/app/test/desktop) | 0 | 22 | 0 | 7936 | app/lib/ui (68)、app/lib/desktop (66)、app/lib/state (51) |
| [app/test/dev](../../../../../reference/dsh-Go/app/test/dev) | 0 | 1 | 0 | 76 | app/lib/dev (1) |
| [app/test/diagnostics](../../../../../reference/dsh-Go/app/test/diagnostics) | 0 | 31 | 0 | 5815 | app/lib/diagnostics (72)、app/lib/state (50)、app/lib/runtime (27) |
| [app/test/drawer](../../../../../reference/dsh-Go/app/test/drawer) | 0 | 17 | 0 | 3703 | app/lib/state (61)、app/lib/ui (48)、packages/dsh_client (11) |
| [app/test/engine](../../../../../reference/dsh-Go/app/test/engine) | 0 | 8 | 0 | 1982 | app/lib/ui (26)、app/lib/state (16)、app/lib/runtime (13) |
| [app/test/engine_settings](../../../../../reference/dsh-Go/app/test/engine_settings) | 0 | 29 | 0 | 5473 | app/lib/ui (70)、app/lib/state (27)、packages/dsh_client (24) |
| [app/test/features](../../../../../reference/dsh-Go/app/test/features) | 0 | 24 | 0 | 5806 | app/lib/state (73)、app/lib/ui (73)、packages/dsh_client (19) |
| [app/test/feel](../../../../../reference/dsh-Go/app/test/feel) | 0 | 1 | 0 | 511 | app/lib/feel (1) |
| [app/test/files](../../../../../reference/dsh-Go/app/test/files) | 0 | 14 | 0 | 3448 | app/lib/ui (30)、app/lib/state (21)、app/test/chat (9) |
| [app/test/forum](../../../../../reference/dsh-Go/app/test/forum) | 0 | 15 | 0 | 2762 | app/lib/forum (45)、app/lib/ui (20)、app/lib/remote (7) |
| [app/test/fx](../../../../../reference/dsh-Go/app/test/fx) | 0 | 28 | 0 | 7898 | app/lib/ui (76) |
| [app/test/hive](../../../../../reference/dsh-Go/app/test/hive) | 0 | 12 | 0 | 5035 | app/lib/ui (41)、app/lib/state (33)、app/test/chat (8) |
| [app/test/icons](../../../../../reference/dsh-Go/app/test/icons) | 0 | 1 | 0 | 130 | app/lib/ui (2) |
| [app/test/integration](../../../../../reference/dsh-Go/app/test/integration) | 0 | 1 | 0 | 455 | app/lib/ui (15)、app/lib/state (7)、app/test/chat (3) |
| [app/test/ios_tour](../../../../../reference/dsh-Go/app/test/ios_tour) | 0 | 1 | 0 | 262 | app/lib/ui (11)、app/lib/state (6)、app/test/chat (2) |
| [app/test/l10n](../../../../../reference/dsh-Go/app/test/l10n) | 0 | 3 | 0 | 362 | app/lib/ui (5)、app/lib/l10n (4)、app/lib/state (4) |
| [app/test/landscape](../../../../../reference/dsh-Go/app/test/landscape) | 0 | 4 | 0 | 973 | app/lib/ui (44)、app/lib/state (13)、app/test/shell (6) |
| [app/test/launch](../../../../../reference/dsh-Go/app/test/launch) | 0 | 16 | 0 | 3062 | app/lib/launch (37)、app/lib/ui (14)、app/lib/plugins (3) |
| [app/test/links](../../../../../reference/dsh-Go/app/test/links) | 0 | 9 | 0 | 1547 | app/lib/ui (16)、app/lib/links (14)、app/lib/state (10) |
| [app/test/media](../../../../../reference/dsh-Go/app/test/media) | 0 | 16 | 0 | 4579 | app/lib/ui (47)、app/lib/state (26)、packages/dsh_client (8) |
| [app/test/modes](../../../../../reference/dsh-Go/app/test/modes) | 0 | 2 | 0 | 268 | app/lib/ui (8)、app/lib/tavern (4)、app/lib/state (3) |
| [app/test/motion](../../../../../reference/dsh-Go/app/test/motion) | 0 | 3 | 0 | 1743 | app/lib/ui (21)、app/test/chat (2)、app/lib/clipboard (1) |
| [app/test/notify](../../../../../reference/dsh-Go/app/test/notify) | 0 | 20 | 0 | 6279 | app/lib/state (63)、app/lib/ui (23)、app/lib/pets (18) |
| [app/test/ohos](../../../../../reference/dsh-Go/app/test/ohos) | 0 | 3 | 0 | 572 | app/lib/state (4)、app/lib/l10n (3)、app/lib/runtime (2) |
| [app/test/onboarding](../../../../../reference/dsh-Go/app/test/onboarding) | 0 | 12 | 0 | 3305 | app/lib/ui (63)、app/lib/state (40)、app/lib/runtime (24) |
| [app/test/performance](../../../../../reference/dsh-Go/app/test/performance) | 0 | 6 | 0 | 1940 | app/lib/ui (16)、app/lib/performance (6)、app/lib/state (5) |
| [app/test/pets](../../../../../reference/dsh-Go/app/test/pets) | 0 | 27 | 0 | 7416 | app/lib/pets (83)、app/lib/ui (45)、app/lib/state (20) |
| [app/test/phone](../../../../../reference/dsh-Go/app/test/phone) | 0 | 81 | 0 | 27076 | app/lib/ui (109)、app/lib/phone (84)、app/lib/state (83) |
| [app/test/plugin_config](../../../../../reference/dsh-Go/app/test/plugin_config) | 0 | 22 | 0 | 5792 | app/lib/ui (61)、app/lib/state (39)、packages/dsh_client (17) |
| [app/test/plugins](../../../../../reference/dsh-Go/app/test/plugins) | 0 | 133 | 0 | 32807 | app/lib/ui (312)、app/lib/state (163)、app/lib/plugins (87) |
| [app/test/providers](../../../../../reference/dsh-Go/app/test/providers) | 0 | 18 | 0 | 5612 | app/lib/ui (48)、app/lib/state (43)、app/test/shell (15) |
| [app/test/remote](../../../../../reference/dsh-Go/app/test/remote) | 0 | 73 | 0 | 17342 | app/lib/remote (139)、app/lib/state (99)、app/lib/ui (61) |
| [app/test/remote_web](../../../../../reference/dsh-Go/app/test/remote_web) | 0 | 2 | 0 | 746 | app/lib/state (7)、app/lib/ui (4)、packages/dsh_remote (2) |
| [app/test/replay](../../../../../reference/dsh-Go/app/test/replay) | 0 | 5 | 0 | 870 | app/lib/ui (9)、app/lib/share_code (6)、app/lib/state (5) |
| [app/test/runtime](../../../../../reference/dsh-Go/app/test/runtime) | 0 | 18 | 0 | 2450 | app/lib/runtime (26)、app/lib/state (16)、app/lib/ui (8) |
| [app/test/safe_mode](../../../../../reference/dsh-Go/app/test/safe_mode) | 0 | 8 | 0 | 1433 | app/lib/ui (27)、app/lib/runtime (12)、app/lib/state (11) |
| [app/test/search](../../../../../reference/dsh-Go/app/test/search) | 0 | 9 | 0 | 2538 | app/lib/state (30)、app/lib/ui (7)、packages/dsh_client (7) |
| [app/test/secrets](../../../../../reference/dsh-Go/app/test/secrets) | 0 | 3 | 0 | 416 | app/lib/share_hosted (4)、app/lib/state (3)、app/lib/ui (2) |
| [app/test/session](../../../../../reference/dsh-Go/app/test/session) | 0 | 8 | 0 | 2178 | app/lib/ui (34)、app/lib/state (24)、app/test/chat (12) |
| [app/test/settings](../../../../../reference/dsh-Go/app/test/settings) | 0 | 37 | 0 | 8903 | app/lib/ui (162)、app/lib/state (79)、app/lib/runtime (27) |
| [app/test/share](../../../../../reference/dsh-Go/app/test/share) | 0 | 18 | 0 | 4441 | app/lib/ui (60)、app/lib/state (16)、packages/dsh_client (7) |
| [app/test/share_code](../../../../../reference/dsh-Go/app/test/share_code) | 0 | 25 | 0 | 4266 | app/lib/share_code (90)、app/lib/ui (30)、app/lib/state (18) |
| [app/test/share_hosted](../../../../../reference/dsh-Go/app/test/share_hosted) | 0 | 9 | 0 | 1466 | app/lib/share_hosted (24)、app/lib/ui (6)、app/lib/state (2) |
| [app/test/shell](../../../../../reference/dsh-Go/app/test/shell) | 0 | 24 | 0 | 5171 | app/lib/ui (104)、app/lib/state (53)、app/test/chat (14) |
| [app/test/speech](../../../../../reference/dsh-Go/app/test/speech) | 0 | 10 | 0 | 2670 | app/lib/speech (25)、app/lib/ui (9)、app/lib/state (9) |
| [app/test/star](../../../../../reference/dsh-Go/app/test/star) | 0 | 1 | 0 | 996 | app/lib/state (7)、app/lib/ui (7)、app/lib/pets (2) |
| [app/test/state](../../../../../reference/dsh-Go/app/test/state) | 0 | 87 | 0 | 22459 | app/lib/state (309)、app/lib/ui (73)、packages/dsh_client (52) |
| [app/test/support](../../../../../reference/dsh-Go/app/test/support) | 0 | 22 | 0 | 3508 | app/lib/state (14)、packages/dsh_client (5)、app/lib/workshop (5) |
| [app/test/system_entry](../../../../../reference/dsh-Go/app/test/system_entry) | 0 | 17 | 0 | 3099 | app/lib/state (32)、app/lib/ui (21)、app/lib/links (11) |
| [app/test/tavern](../../../../../reference/dsh-Go/app/test/tavern) | 0 | 180 | 0 | 35088 | app/lib/ui (388)、app/lib/tavern (376)、app/test/support (102) |
| [app/test/terminal](../../../../../reference/dsh-Go/app/test/terminal) | 0 | 13 | 0 | 2530 | app/lib/ui (12)、app/lib/state (10)、packages/dsh_client (5) |
| [app/test/theme](../../../../../reference/dsh-Go/app/test/theme) | 0 | 7 | 0 | 975 | app/lib/ui (20)、app/lib/state (9)、app/test/chat (2) |
| [app/test/themes](../../../../../reference/dsh-Go/app/test/themes) | 0 | 3 | 0 | 1226 | app/lib/ui (24)、app/lib/state (4)、app/test/chat (4) |
| [app/test/tiles](../../../../../reference/dsh-Go/app/test/tiles) | 0 | 3 | 0 | 606 | app/lib/ui (7)、app/lib/state (2)、app/test/support (1) |
| [app/test/ui](../../../../../reference/dsh-Go/app/test/ui) | 0 | 12 | 0 | 4909 | app/lib/ui (34)、app/lib/state (32)、app/lib/workshop (15) |
| [app/test/ui_config](../../../../../reference/dsh-Go/app/test/ui_config) | 0 | 21 | 0 | 3877 | app/lib/ui_config (22)、app/lib/ui (20)、app/lib/runtime (20) |
| [app/test/update](../../../../../reference/dsh-Go/app/test/update) | 0 | 34 | 0 | 6873 | app/lib/update (77)、app/lib/state (31)、app/lib/ui (15) |
| [app/test/usage](../../../../../reference/dsh-Go/app/test/usage) | 0 | 8 | 0 | 2129 | app/lib/usage (18)、app/lib/state (9)、app/lib/ui (9) |
| [app/test/voice](../../../../../reference/dsh-Go/app/test/voice) | 0 | 9 | 0 | 2385 | app/lib/voice (12)、app/lib/state (6)、packages/dsh_client (3) |
| [app/test/wallpaper](../../../../../reference/dsh-Go/app/test/wallpaper) | 0 | 12 | 0 | 2857 | app/lib/ui (37)、app/lib/wallpaper (23)、app/lib/state (4) |
| [app/test/web](../../../../../reference/dsh-Go/app/test/web) | 0 | 26 | 0 | 5434 | app/lib/ui (35)、app/test/chat (8)、app/lib/state (7) |
| [app/test/whale_island](../../../../../reference/dsh-Go/app/test/whale_island) | 0 | 7 | 0 | 2149 | app/lib/whale_island (11)、app/lib/ui (9)、app/lib/state (7) |
| [app/test/workshop](../../../../../reference/dsh-Go/app/test/workshop) | 0 | 15 | 0 | 3952 | app/lib/workshop (43)、app/lib/companion (9)、app/lib/pets (9) |
| [app/test/workspace](../../../../../reference/dsh-Go/app/test/workspace) | 0 | 7 | 0 | 1828 | app/lib/ui (25)、app/lib/state (18)、app/test/shell (6) |
| [app/tool](../../../../../reference/dsh-Go/app/tool) | 38 | 8 | 0 | 13143 | app/lib/companion (25)、app/test/companion (19)、app/assets (6) |
| [app/windows](../../../../../reference/dsh-Go/app/windows) | 24 | 3 | 0 | 5182 |  |
| [docs/phone-eval](../../../../../reference/dsh-Go/docs/phone-eval) | 1 | 0 | 0 | 43 |  |
| [examples/plugins](../../../../../reference/dsh-Go/examples/plugins) | 25 | 14 | 0 | 3038 | sdk/plugin-kit (16) |
| [infra/forum](../../../../../reference/dsh-Go/infra/forum) | 7 | 0 | 0 | 821 |  |
| [market/scripts](../../../../../reference/dsh-Go/market/scripts) | 8 | 0 | 0 | 984 |  |
| [market/test](../../../../../reference/dsh-Go/market/test) | 0 | 3 | 0 | 885 | market/scripts (9) |
| [packages/dartssh2](../../../../../reference/dsh-Go/packages/dartssh2) | 94 | 78 | 0 | 37315 |  |
| [packages/dsh_client](../../../../../reference/dsh-Go/packages/dsh_client) | 117 | 187 | 0 | 132376 | app/lib/companion (4)、tooling/companion (1) |
| [packages/dsh_remote](../../../../../reference/dsh-Go/packages/dsh_remote) | 37 | 57 | 0 | 26007 | packages/dsh_client (6) |
| [packages/dsh_tavern](../../../../../reference/dsh-Go/packages/dsh_tavern) | 227 | 321 | 0 | 254725 |  |
| [runtime](../../../../../reference/dsh-Go/runtime) | 2 | 0 | 0 | 853 |  |
| [runtime/agent-host](../../../../../reference/dsh-Go/runtime/agent-host) | 58 | 0 | 0 | 48469 |  |
| [runtime/boot](../../../../../reference/dsh-Go/runtime/boot) | 2 | 0 | 0 | 318 |  |
| [runtime/bridge/dsh-go-bridge](../../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge) | 115 | 0 | 0 | 63173 |  |
| [runtime/direct](../../../../../reference/dsh-Go/runtime/direct) | 11 | 0 | 0 | 887 |  |
| [runtime/ios](../../../../../reference/dsh-Go/runtime/ios) | 70 | 4 | 0 | 8784 | runtime/ohos (2) |
| [runtime/lib](../../../../../reference/dsh-Go/runtime/lib) | 5 | 0 | 0 | 2646 |  |
| [runtime/media](../../../../../reference/dsh-Go/runtime/media) | 17 | 36 | 0 | 8051 | runtime/direct (2) |
| [runtime/ohos](../../../../../reference/dsh-Go/runtime/ohos) | 192 | 0 | 0 | 25437 | app/ohos (1) |
| [runtime/patches](../../../../../reference/dsh-Go/runtime/patches) | 151 | 0 | 0 | 16879 |  |
| [runtime/provider-discovery](../../../../../reference/dsh-Go/runtime/provider-discovery) | 2 | 0 | 0 | 303 |  |
| [runtime/session-deletion](../../../../../reference/dsh-Go/runtime/session-deletion) | 2 | 0 | 0 | 621 |  |
| [runtime/tawcroot](../../../../../reference/dsh-Go/runtime/tawcroot) | 3 | 0 | 0 | 311 |  |
| [runtime/tests](../../../../../reference/dsh-Go/runtime/tests) | 0 | 1321 | 0 | 197786 | runtime/bridge/dsh-go-bridge (257)、runtime/ohos (253)、runtime/agent-host (177) |
| [runtime/tools](../../../../../reference/dsh-Go/runtime/tools) | 22 | 0 | 0 | 933 | runtime/tests (2) |
| [sdk/plugin-kit](../../../../../reference/dsh-Go/sdk/plugin-kit) | 30 | 31 | 4 | 8966 |  |
| [services/share-worker](../../../../../reference/dsh-Go/services/share-worker) | 68 | 93 | 0 | 29818 | packages/dsh_remote (1) |
| [site/home](../../../../../reference/dsh-Go/site/home) | 11 | 1 | 0 | 1408 |  |
| [site/share](../../../../../reference/dsh-Go/site/share) | 5 | 2 | 0 | 3981 |  |
| [tooling](../../../../../reference/dsh-Go/tooling) | 27 | 0 | 0 | 6734 |  |
| [tooling/companion](../../../../../reference/dsh-Go/tooling/companion) | 13 | 4 | 0 | 3946 | app/lib/companion (5)、packages/dsh_client (1)、app/assets (1) |
| [tooling/desktop](../../../../../reference/dsh-Go/tooling/desktop) | 5 | 0 | 0 | 364 |  |
| [tooling/ios](../../../../../reference/dsh-Go/tooling/ios) | 101 | 28 | 0 | 20338 | runtime/ios (22)、runtime/ohos (3)、runtime/tests (1) |
| [tooling/ohos](../../../../../reference/dsh-Go/tooling/ohos) | 151 | 74 | 0 | 29989 | runtime/ohos (9)、runtime/tests (1) |
| [tooling/phone_task_benchmark](../../../../../reference/dsh-Go/tooling/phone_task_benchmark) | 16 | 1 | 0 | 2948 | packages/dsh_client (1) |
| [tooling/whale-island](../../../../../reference/dsh-Go/tooling/whale-island) | 13 | 0 | 0 | 11804 |  |

## 被不同文件直接引用较多的接口

| 路径 | 引用它的文件 | 其中为测试 |
|---|---:|---:|
| [packages/dsh_client/lib/dsh_client.dart](../../../../../reference/dsh-Go/packages/dsh_client/lib/dsh_client.dart) | 1216 | 795 |
| [app/lib/l10n/l10n.dart](../../../../../reference/dsh-Go/app/lib/l10n/l10n.dart) | 987 | 225 |
| [app/lib/ui/theme/theme.dart](../../../../../reference/dsh-Go/app/lib/ui/theme/theme.dart) | 757 | 265 |
| [app/lib/ui/theme/app_icons.dart](../../../../../reference/dsh-Go/app/lib/ui/theme/app_icons.dart) | 607 | 135 |
| [app/lib/state/connection_state.dart](../../../../../reference/dsh-Go/app/lib/state/connection_state.dart) | 518 | 348 |
| [app/lib/state/hosts_state.dart](../../../../../reference/dsh-Go/app/lib/state/hosts_state.dart) | 447 | 295 |
| [app/test/chat/support/harness.dart](../../../../../reference/dsh-Go/app/test/chat/support/harness.dart) | 435 | 435 |
| [packages/dsh_tavern/lib/dsh_tavern.dart](../../../../../reference/dsh-Go/packages/dsh_tavern/lib/dsh_tavern.dart) | 395 | 318 |
| [app/lib/feel/feel.dart](../../../../../reference/dsh-Go/app/lib/feel/feel.dart) | 278 | 6 |
| [app/test/shell/golden_harness.dart](../../../../../reference/dsh-Go/app/test/shell/golden_harness.dart) | 272 | 272 |
| [app/lib/state/settings_state.dart](../../../../../reference/dsh-Go/app/lib/state/settings_state.dart) | 259 | 195 |
| [app/lib/runtime/runtime_state.dart](../../../../../reference/dsh-Go/app/lib/runtime/runtime_state.dart) | 248 | 178 |
| [app/lib/state/sessions_state.dart](../../../../../reference/dsh-Go/app/lib/state/sessions_state.dart) | 231 | 146 |
| [app/lib/ui/common/app_sheet.dart](../../../../../reference/dsh-Go/app/lib/ui/common/app_sheet.dart) | 221 | 41 |
| [app/lib/ui/settings/settings_widgets.dart](../../../../../reference/dsh-Go/app/lib/ui/settings/settings_widgets.dart) | 199 | 42 |
| [app/lib/state/chat_state.dart](../../../../../reference/dsh-Go/app/lib/state/chat_state.dart) | 198 | 143 |
| [app/lib/ui/shell/page_frame.dart](../../../../../reference/dsh-Go/app/lib/ui/shell/page_frame.dart) | 196 | 22 |
| [app/lib/state/android_features.dart](../../../../../reference/dsh-Go/app/lib/state/android_features.dart) | 194 | 95 |
| [app/lib/ui/common/list_page_row.dart](../../../../../reference/dsh-Go/app/lib/ui/common/list_page_row.dart) | 181 | 46 |
| [app/lib/runtime/runtime_bridge.dart](../../../../../reference/dsh-Go/app/lib/runtime/runtime_bridge.dart) | 171 | 125 |
| [app/lib/tavern/tavern_provider.dart](../../../../../reference/dsh-Go/app/lib/tavern/tavern_provider.dart) | 165 | 109 |
| [app/test/support/test_fonts.dart](../../../../../reference/dsh-Go/app/test/support/test_fonts.dart) | 134 | 134 |
| [app/lib/ui/common/brief_notice.dart](../../../../../reference/dsh-Go/app/lib/ui/common/brief_notice.dart) | 127 | 6 |
| [app/lib/tavern/tavern_preview.dart](../../../../../reference/dsh-Go/app/lib/tavern/tavern_preview.dart) | 117 | 113 |
| [app/lib/state/plugins_state.dart](../../../../../reference/dsh-Go/app/lib/state/plugins_state.dart) | 114 | 67 |
| [app/lib/ui/common/sheet_title_bar.dart](../../../../../reference/dsh-Go/app/lib/ui/common/sheet_title_bar.dart) | 97 | 7 |
| [app/lib/workshop/workshop_models.dart](../../../../../reference/dsh-Go/app/lib/workshop/workshop_models.dart) | 93 | 47 |
| [packages/dsh_remote/lib/dsh_remote.dart](../../../../../reference/dsh-Go/packages/dsh_remote/lib/dsh_remote.dart) | 93 | 67 |
| [app/lib/ui/common/app_dialog.dart](../../../../../reference/dsh-Go/app/lib/ui/common/app_dialog.dart) | 91 | 2 |
| [app/lib/ui/chat/chat_screen.dart](../../../../../reference/dsh-Go/app/lib/ui/chat/chat_screen.dart) | 89 | 86 |
| [app/lib/remote/secret_store.dart](../../../../../reference/dsh-Go/app/lib/remote/secret_store.dart) | 89 | 82 |
| [app/test/plugins/support/fake_plugin_host.dart](../../../../../reference/dsh-Go/app/test/plugins/support/fake_plugin_host.dart) | 89 | 89 |
| [app/lib/state/artifacts.dart](../../../../../reference/dsh-Go/app/lib/state/artifacts.dart) | 88 | 53 |
| [packages/dsh_tavern/lib/src/engine.dart](../../../../../reference/dsh-Go/packages/dsh_tavern/lib/src/engine.dart) | 83 | 0 |
| [packages/dsh_tavern/test/support/t24_engine_harness.dart](../../../../../reference/dsh-Go/packages/dsh_tavern/test/support/t24_engine_harness.dart) | 83 | 83 |
| [app/lib/ui/features/feature_kit.dart](../../../../../reference/dsh-Go/app/lib/ui/features/feature_kit.dart) | 77 | 3 |
| [app/lib/state/engine_settings_state.dart](../../../../../reference/dsh-Go/app/lib/state/engine_settings_state.dart) | 76 | 41 |
| [app/lib/state/bots_state.dart](../../../../../reference/dsh-Go/app/lib/state/bots_state.dart) | 75 | 46 |
| [app/lib/state/notify_state.dart](../../../../../reference/dsh-Go/app/lib/state/notify_state.dart) | 73 | 40 |
| [app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone/Json.kt](../../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone/Json.kt) | 69 | 48 |
