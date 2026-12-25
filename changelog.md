# 更新与适配记录

记录客户端适配版本、构建环境与内容快照。玩法与使用说明见 [文档目录](docs/README.md)。

## 2026-12-25

- 控制台记住的数据目录失效后（例如移动过项目文件夹），改用当前项目的数据目录并提示；此前会一直到旧目录查找存档，导致服务无法启动。
- 启动服务缺少文件时，逐项写明缺的是 Python 环境、主数据结构还是存档数据库，以及对应路径。

## 2026-12-23

- 适配 PC 1.20.2（release 标识 `pc-1.20.2-8548ade6`）：主数据结构、资源目录与协议导出更新到该版本，插件源码无需改动即可对新客户端编译。
- 深渊按新协议处理请求：`api/nether` 改为带查询参数的 GET，新增 `api/nether/all`；结束远征、重抽代码与商店购买的请求带上深渊与地图编号，出发与扫荡的请求带上难度等级。
- 存档记录升到第 7 版：深渊记录新增最高侵蚀值、难度等级等字段，并增加各深渊最近使用的编队。旧存档须先用 `python -m dotabyss_ps.migrations` 迁移。
- 更新前已经出发的深渊远征可以继续：出发时保存的主表快照缺少新版本的表与列时，按当前主表补齐。
- 功能解锁支持「深渊到达指定层数」这一条件。
- 新增「深淵-禁踏領域-」：30 层、难度、可升级的代码、混沌代码、轮盘与祭坛事件、每日累积的免费次数和里程奖励。两个深渊各自保存进度、物品与代码，可以同时进行；旧进度在首次读取时归入原有的深渊。
- 主表没有给出的部分取近似值：每层侵蚀增加难度表中的数值，事件奖励组取同深度商店出售的装备袋，里程按规则「禁踏领域每个代码等级的里程」结算，旧研究点不会自动换成里程。
- 深渊的事件与商店改按主表的权重表抽取；侵蚀进入另一区间后，重新打开地图时尚未到达的楼层换成该区间的事件与商店。更新前已经出发的远征保持原来的地图。
- 秘密楼层支持按钥匙数、金币数与倒下角色数揭示；事件选项按主表的条件检查。
- 深渊可以放弃抽到的代码；代码满员时事件与商店仍会给出代码，由玩家选择替换哪一个，此前直接报错。
- 深渊可以在编队页直接使用跳层票出发，此前返回错误；从编队页或检查点跳层时按界面显示消耗一次入场次数。
- 「深渊到达指定层数」的任务与推荐礼包按实际到达层数判断，此前从未记录这项进度，一直无法达成。
- 连合迎击战的杂兵与掉落改用主表列出的内容：每关出场列表中的敌人（Boss 除外），并按列表给出掉落。此前杂兵取编号属于该关卡的全部敌人，也没有掉落。
- 「ナゾの袋」在从深渊归还时开成装备：武器种类、稀有度与写明的阶级按袋子决定，具体武器从同档的掉落武器中抽取；没有写明阶级的袋子按规则「未写明阶级的ナゾの袋开出 6 阶武器的概率」出 5 阶或 6 阶。里程奖励「rank6武器BOX」在领取时开成 6 阶独特武器。主表没有袋子的内容表，以上抽取范围为近似值。
- 以前归还后留在背包里的「ナゾの袋」在下一次归还时一并打开；装备栏已满时，放不下的装备寄到礼物箱。
- 深渊结算界面的奖励附带界面取图标所用的编号，此前普通物品会按编号 0 显示。
- 繁体翻译补充「深淵-禁踏領域-」代码各等级名称与效果的字段映射，未翻译的条目由 `translate_missing.py` 列出。
- 讨伐、竞速、厄灾与世界 Raid 活动的关卡名和限定条件、支线剧情简介、异常状态说明等主表字段此前没有登记翻译映射，现已补齐；`translate_missing.py` 新增界面文字表的缺口检查，并列出未登记的主表字段。
- 一句界面文字同时符合多条翻译模板时采用固定文字最多的一条，此前译法不同就会保留日文。
- `tools/follow_pc_update.py` 在缓存中存在多个版本的资源目录时取最新的一份：官方客户端更新后会保留旧目录。协议导出包含带查询参数的路由。

### 客户端支持

| 客户端 | 版本 | 支持范围 | 结构描述 |
| --- | --- | --- | --- |
| Windows x64 PC，`dotabyss_x_cl` | **1.20.2** | 主要适配目标：常驻养成、主线与教程、战斗模式、活动、启动器与管理功能 | [PC schema](artifacts/master-schema-pc-1.20.2.json) |
| Android Google Play，`com.exnoa.abyss` | 1.15.0 | 基础协议与主数据兼容 | [Play schema](artifacts/master-schema-play-1.15.0.json) |
| Android FANZA MOD，`jp.co.fanzagames.dotabyss_x_a.mod` | 1.14.4 | 协议诊断 | [FANZA schema](artifacts/master-schema-fanza-1.14.4.json) |

跟随官方更新的步骤见 [主数据接入与版本更新](docs/masterdata.md#4-跟随官方客户端更新)。

## 2026-12-12

- 新增服装扭蛋（コスチュームガチャ）：每个奖品只出一次，靠后的奖品按已抽次数解锁，每抽所需票券随次数增加；出现概率只计已解锁且尚未抽出的奖品，票券商店按剩余抽数给出缺口。
- 服装扭蛋的票券商品只在票券商店出售，不再列入商店的商品列表：它们所属的分类没有横幅图，商店首页加载不到图会报下载错误并回到标题。
- 插件在游戏解析 JSON 响应后补上可为空的数值字段：Unity 的 JSON 解析读不了这类字段，服装扭蛋的抽取次数与所需票券数、活动 Bonus 关卡的关卡编号此前总是空的，抽取按钮因此显示需要 0 张票券，票券不足时不提示前往票券商店而是直接报错。这类字段按响应类型自动找出，插件启动时自检。
- 响应里的通知只列出实际发生的项目：此前只要出现一种通知，其余各类也以空列表一并下发，游戏读取玩家经验通知的第一条时越界，排在它之后的 VIP 等级提升、活动 Bonus 关卡出现等通知随之丢失。重放已保存的操作回执时同样去掉空列表。
- 玩家经验增加时随响应下发经验变化通知（`player_exp_up`），供游戏显示升级提示。
- 遭遇活动详情按主表的奖励关卡出现条件返回对应关系，每个奖励关卡列出可使其出现的全部普通任务：此前普通任务与奖励关卡按顺序一一配对，游戏按奖励关卡分组后找不到当前探索等级的普通任务，放置探索页的活动详情弹窗报错。
- 遭遇活动的奖励关卡与所通关的普通任务同档：此前按主表的 `exploration_level` 与探索等级比较选档，两者刻度不同，只会出现深度 1 或深度 2 的奖励关卡。
- 奖励关卡出现时随响应下发出现通知（`bonus_encounter_quest_appear`），供游戏显示奖励关卡出现的提示。
- Step-up 礼包的进度按已买完的最后一步下发：此前下发的是下一步的编号，游戏把它当作已买完的步数，每买完一步就把下一步也显示成已购、再下一步显示成可购买，点击后服务端以不在当前步骤拒绝（错误码 4092）。
- 新增世界掉落活动（ワールドドロップ）：活动期间消耗体力按规则「每点体力获得的世界掉落硬币」获得活动硬币，打开活动页时按持有的硬币数发放个人累计奖励；全服累计在本地没有其他玩家参与，视为开局已达成全部目标，对应奖励经礼物箱发放。
- 以世界掉落硬币数为条件的推荐礼包按实际持有的硬币数判断。
- 各玩法消耗体力统一走同一处结算：此前主线、支线、活动关卡与战斗会话各自扣减体力，现在一并计入体力消耗统计与世界掉落硬币。
- 新增连合迎击战（連合迎撃戦／大討伐作戦）：消耗挑战券出击防守战关卡，每次通关获得讨伐点数，首次通关另有奖励，已通关的关卡可以扫荡；打开活动页时按持有的讨伐点数发放个人累计奖励，全服累计与世界掉落相同，视为开局已达成全部目标，对应奖励经礼物箱发放。
- 连合迎击战的等级组在到达开放日期且上一组的最高等级通关后开放，与游戏自身的判定一致；活动页会提示上次打开之后新开放的等级组。
- 连合迎击战使用单独的防守编队，按关卡所参照的厄災的 Boss 保存，各等级共用；出击时按编队中防御单位的消耗扣除燃料。
- 连合迎击战的关卡没有公开的敌人列表，杂兵取编号属于该关卡的全部敌人（Boss 除外），每种的数量随规则「防守战敌人组数」。
- 以连合迎击战关卡通关为条件的推荐礼包按该关卡的实际通关次数判断；控制台的「完成活动已有关卡」支持连合迎击战。
- 商店的已读请求（商品、订阅、推荐）接受重复的编号：游戏把待提交的编号攒在列表里且不去重，连续购买时同一个编号会出现两次，此前服务端以编号重复拒绝（错误码 4007）。
- 任务通行证的高级权限在通行证有效期内都能购买：官方主数据里该商品自身的销售结束日期早于开始日期，购买时改按所属通行证的期间判断。
- 补齐上游译文没有覆盖的文本：主表 3,987 条、剧情 677 份脚本共 28,812 行、189 个说话人名和 11 个开场标题。补译位于 `pc-translation/overrides/` 与 `pc-translation/novels/`，安装时并入本地缓存，上游已有的条目不被覆盖。
- 新增 `pc-translation/translate_missing.py`：对照已暂存的主数据与剧情脚本列出缺口并通过接口补译，译文须通过格式、繁体字形、标点与固定写法检查才会保存，用法见 [缺口补译](pc-translation/README.md#缺口补译)。

## 2026-11-15

### 客户端支持

| 客户端 | 版本 | 支持范围 | 结构描述 |
| --- | --- | --- | --- |
| Windows x64 PC，`dotabyss_x_cl` | **1.16.1** | 主要适配目标：常驻养成、主线与教程、战斗模式、活动、启动器与管理功能 | [PC schema](artifacts/master-schema-pc-1.16.1.json) |
| Android Google Play，`com.exnoa.abyss` | 1.15.0 | 基础协议与主数据兼容 | [Play schema](artifacts/master-schema-play-1.15.0.json) |
| Android FANZA MOD，`jp.co.fanzagames.dotabyss_x_a.mod` | 1.14.4 | 协议诊断 | [FANZA schema](artifacts/master-schema-fanza-1.14.4.json) |

PC release 标识为 `pc-1.16.1-73635c19`，默认本机 release 配置为 `pc/releases/pc-1.16.1.json`，数据目录为 `data-pc`。对应 metadata SHA-256 为 `73635c190058a2687e6718e8cfcf3c41e04b13cfd7b05cadeab3e90294b6afac`。1.15.0 的 PC 构建保留在客户端支持列表中作为历史记录；观察器仍绑定 1.15.0。

### 更新内容

- 适配 PC 1.16.1：登录结果带 `ban_warning`（本地固定为空），新增 `api/ban-warning/confirm`；插件登录钩子改为返回新的 `LoginResultModel`。367 张必需主表的字段布局与 1.15.0 相同。
- 新增 `python -m dotabyss_ps.master_migration --to <revision> --apply`：客户端升级后把已有存档重绑到新主数据版本，先检查存档是否引用被删除的行，执行前整库备份到 `migration-backups/`。`setup-pc.ps1` 在数据目录已有其他版本时给出该命令。
- 礼物箱领取改为部分领取：装备、道具、限时道具按剩余容量领取，领不下的留在礼物箱并由客户端提示所持上限，不再整单报错；交换所换到装备时满仓的部分进礼物箱。装备持有上限集中为一处定义。

### 内容快照

| 活动类型 | 主表记录 |
| --- | --- |
| 采矿 | 6 期、42 关 |
| 狩猎 | 5 期、70 关 |

合计 32 个活动配置（新增第 6 回クリスタルハント、第 5 回鏡影の回廊），86 个卡池组（新增アシュリー、ファリス、エアリエル ピックアップ），85 名角色（新增アシュリー、ファリス），1,778 条任务、120 个任务期，18 期遭遇活动不变。默认规则 `event_open_all=1` 开放全部活动与卡池；控制台可按活动参加、设置次数、重置，并修改卡池计数、保底与里程。

## 2026-11-14

- 本地缓存缺少背景预制体的活动不再加载失败：服务端按资源清单列出缺失名单，插件用同名剧情底图或纯色搭替代背景，`EnableMissingEventBackgrounds` 可关。
- 翻译插件首装时关闭动态马赛克（H 场景运行时叠加的格子；原图里的码不受影响），启动器「繁体中文」栏新增开关，可随时改回并在重开游戏后生效。

## 2026-11-03

- 修复客户端在不同 Windows 启动环境间切换时的缓存目录绑定；启动器自动复制已绑定缓存并保留原目录，迁移前备份绑定文件。
- 启动文件或权限错误返回明确提示，控制台不再统一误报为版本不一致。
- 接入迎击战凱旋币翻倍活动，普通 Boss、特殊 Boss 与扫荡共用倍率。北京时间 11 月 3 日 04:00 至 11 月 10 日 03:59:59 生效，档期与倍率读取主表。

## 2026-11-01

### 客户端支持

| 客户端 | 版本 | 支持范围 | 结构描述 |
| --- | --- | --- | --- |
| Windows x64 PC，`dotabyss_x_cl` | **1.15.0** | 主要适配目标：常驻养成、主线与教程、战斗模式、活动、启动器与管理功能 | [PC schema](artifacts/master-schema-pc-1.15.0.json) |
| Android Google Play，`com.exnoa.abyss` | 1.15.0 | 基础协议与主数据兼容 | [Play schema](artifacts/master-schema-play-1.15.0.json) |
| Android FANZA MOD，`jp.co.fanzagames.dotabyss_x_a.mod` | 1.14.4 | 协议诊断 | [FANZA schema](artifacts/master-schema-fanza-1.14.4.json) |

PC release 标识为 `pc-1.15.0-d38f026a`，定义在 [统一版本清单](pc/releases/manifest.json)；[release 示例](pc/releases/pc-1.15.0.example.json) 为自动生成的旧格式投影。对应 metadata SHA-256 为 `d38f026a769e522b136830785ad2789f834c47127be764f89ab294b4d91f056d`。

### 更新内容

- 集中维护适配版本、运行环境和维护命令参数。
- 统一版本清单分开保存客户端结构与内容快照；Python 直接解析，自动生成旧格式投影与 C# 结构常量。
- 插件改为校验运行时内容关联及结构契约，不再写死主数据或 catalog 内容哈希；安装器复用匹配的构建记录，单纯更新内容时跳过重编译。
- 安装、启动器、翻译准备和资源导入统一读取路径与隔离配置。
- 内容选择器支持单选立即回填关闭、多选确认回填，优化短窗口下的底部按钮布局。
- 内置条款与版本启动接口，修复干净安装时的 `terms/fetch` 4040 错误。
- 首次安装自动准备配置、catalog 索引和资源映射；角色收藏支持保存完整选择。
- 支持任务开放天数、批量完成和领奖独立操作；日常与周期统计对齐重置时间。
- 修复已购一次性推荐礼包重复请求时的扣费与发奖处理。

### 运行与构建环境

| 项目 | 版本与说明 |
| --- | --- |
| Python | `>=3.11`，见 [pyproject.toml](pyproject.toml) |
| PC Unity | `6000.3.8f1` |
| PC BepInEx | `6.0.0-be.791+b782da4`，IL2CPP Windows x64（[下载 ZIP](https://builds.bepinex.dev/projects/bepinex_be/791/BepInEx-Unity.IL2CPP-win-x64-6.0.0-be.791%2Bb782da4.zip) · [构建列表](https://builds.bepinex.dev/projects/bepinex_be)） |
| PC Il2CppInterop | `1.5.3.0` |
| PC 加载器自带 .NET 运行时 | `6.0.7` |
| PC 插件目标框架 | `net6.0`，直接引用客户端自身的 core 与 interop 编译 |
| 兼容库构建 SDK | `8.0.0`（`rollForward=latestFeature`），见 [global.json](third_party/Il2CppInterop/global.json) |
| 兼容库输出目录 | `third_party/Il2CppInterop/bin/Il2CppInterop.Runtime/net6.0/`、`third_party/Il2CppInterop/bin/Il2CppInterop.HarmonySupport/net6.0/` |
| catalog 格式 | Addressables 二进制 catalog v2（基于 [Unity Addressables 2.7.4](https://download.packages.unity.com/com.unity.addressables/-/com.unity.addressables-2.7.4.tgz)） |
| Android 诊断环境 | LemonLoader / MelonLoader `0.7.4`，构建目标 `net10.0` |

### 维护命令参数

日常首次安装直接运行 `setup-pc.ps1` 即可。以下变量供文档中的独立维护命令使用（在仓库根目录 PowerShell 中执行）：

```powershell
$releaseManifest = Get-Content -LiteralPath '.\pc\releases\manifest.json' -Raw | ConvertFrom-Json
$releaseProfile = $releaseManifest.releases.PSObject.Properties[$releaseManifest.default_release].Value
$dataDirectory = Join-Path $PWD.Path $releaseProfile.paths.data_directory
$schemaPath = Join-Path $PWD.Path $releaseProfile.build.schema.path
$catalogRelativePath = $releaseProfile.build.transport.catalog_path
$catalogHashRelativePath = $releaseProfile.build.transport.catalog_hash_path
```

默认本机 release 配置为 `pc/releases/pc-1.15.0.json`，未生成时读取同目录的 `.example.json`。资源索引和缺失报告保存在数据目录的 `setup/` 下。

### 兼容库指纹

上游基线为 [BepInEx/Il2CppInterop](https://github.com/BepInEx/Il2CppInterop) 提交 `dbda1cb353b0f4253345dc45136d170b9e50a5a0`。替换步骤见 [兼容说明](third_party/Il2CppInterop/COMPATIBILITY.md)，清单见 [manifest.json](third_party/Il2CppInterop/manifest.json)。

| 文件 | 状态 | SHA-256 |
| --- | --- | --- |
| `Il2CppInterop.Runtime.dll` | 原版 | `65ab051a681c2c1e52df7596ff738be401aae72cff882ff18241cf54a3ea38a4` |
| `Il2CppInterop.Runtime.dll` | 修补版 | `9bd74dc51718bfb4ba7b92d36db6104d651d7083adca9d6dd378847eb74f0bcb` |
| `Il2CppInterop.HarmonySupport.dll` | 原版 | `f7612ea2e5a4d473b771f34ee3b20cf32dc0c4ecea0185416474999a17fbcc07` |
| `Il2CppInterop.HarmonySupport.dll` | 修补版 | `bd77755f1525cb46fc408e2f2ac3df962e657c82dd01feac6a48f08bf3c754d8` |

### 翻译基线

- [AbyssMod](https://github.com/s88037zz/AbyssMod)：`1.2.0`（提交 `88357b9757414cc2a07913be90a6f7b2c3f28d08`），提取上游发布包的 `Utility.dll` 和 `TTCuYuanJ` 字体。
- [繁体译文](https://github.com/s88037zz/dotabyss-translation)：基线提交 `028834fe5f6801cfde54270b1419355168ae5a52`，安装信息记录于 `artifacts/translation/installed.json`。
- 包含 1,029 个 JSON（1 份清单、1,028 份字典，含 887 份剧情字典），共 52,003 条记录。
- 通用补译覆盖 20 份教程资源中的 233 段文本，以及技能、菜单、任务、商店等界面词条。

### 内容快照

| 常驻模式 | 主表记录 |
| --- | --- |
| 深渊 | 1 个地图、150 层、706 个格子模板、157 个战斗定义 |
| 厄灾 | 36 个等级、11 个 Boss、269 个战斗定义 |
| 训练中心 | 9 个教学、15 个回想挑战、1 个试打 |
| 普通遭遇战 | 527 个关卡定义、31,129 行掉落记录 |
| 势力战 | 5 个阵营，各 70 关 |
| 常驻外传 | 1 篇《白き焔の継承者》，8 个剧情节点、4 场战斗 |

| 活动类型 | 主表记录 |
| --- | --- |
| 采矿 | 5 期、35 关 |
| 凶化厄灾 | 2 期、10 关 |
| 剧情活动 | 6 期、144 节点（96 场战斗） |
| 寻宝棋盘 | 1 期、12 种 25 格模板 |
| 狩猎 | 4 期、56 关 |
| 箱池 | 3 期、32 个箱模板 |
| 委托 | 5 期、50 关 |
| 养成 | 3 期、13 节点（10 场战斗） |
| 竞速 | 1 期、9 关 |

合计 30 个活动配置，另有 18 期遭遇活动及 67 个奖励关战场定义。活动任务共 236 条（208 条限时任务、28 条限时日任务）。
