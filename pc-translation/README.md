# 繁体翻译集成

繁体译文源自 [s88037zz/dotabyss-translation](https://github.com/s88037zz/dotabyss-translation)，翻译插件基于 [s88037zz/AbyssMod](https://github.com/s88037zz/AbyssMod)（[MIT 许可](LICENSE.AbyssMod)）。集成方案采用完整本地字典缓存，无需在游戏运行时请求外部 CDN。

## 启动器一键安装

准备好本地 PC 客户端、Git 和 .NET SDK 后，打开启动器，在“繁体中文”栏点击“一键安装”或“更新翻译”（安装前请先退出游戏）。启动器会自动拉取插件源码、兼容补丁、字体依赖与译文仓库，编译并安装到本地客户端，重开游戏即可生效。

## 安装路径与配置

基线版本与统计记录见 [翻译基线](../changelog.md#翻译基线)。插件直接基于本地客户端的 BepInEx core 与 interop 编译：

- 插件路径：`dotabyss_pc/local-client/BepInEx/plugins/AbyssMod/`
- 配置文件：`dotabyss_pc/local-client/BepInEx/config/AbyssMod.cfg`

默认启用 `zh_Hant` 本地翻译，关闭在线 CDN、实时机翻与文本采集。项目维护的补充译文位于 `overrides/`。

首装同时把 `[General] DynamicMosaic` 写成 `false`：这是插件在游戏运行时叠在 H 场景上的那层格子，关掉后只剩原图里画好的码，无法再少。更新翻译不改这一项；启动器「繁体中文」栏的「动态马赛克」开关可以随时改回去，改完重开游戏生效。

## 通用文本补译

除上游剧情与主表字典外，本地补译覆盖了以下内容：

- 被动、觉醒和主动技能说明、技能名称、魔力水晶及深渊代码效果。
- 教程资源文本、训练帮助与过场提示。
- 界面按钮、确认弹窗、菜单与系统提示（保留数值与角色名等动态格式化参数）。
- 任务条件、商品与礼包说明、订阅说明、兑换分类。
- 设施、研究、酒馆提案、道具用途，以及补充的角色、服装和武器外观名称。

安装脚本在合并补译前会自动校验格式化变量、数字、富文本标签与换行符。`mapping-overrides.json` 用于补充主表字段映射，`corrections.json` 用于修正已知词条。

## 缺口补译

官方更新后上游译文还没跟上的主表文本和剧情台词，用 `translate_missing.py` 找出并补齐。剧情脚本读自已暂存的客户端资源，需要先装好可选依赖（`pip install -e ".[analysis]"`）。

```powershell
.\.venv\Scripts\python.exe pc-translation\translate_missing.py
```

```powershell
.\.venv\Scripts\python.exe pc-translation\translate_missing.py --novels
```

第一条列出主表缺口，第二条列出剧情台词、说话人名和开场标题的缺口，都只出报告。加上 `--translate` 才会调用接口补译：密钥放在环境变量 `DEEPSEEK_API_KEY` 里（变量名、接口地址和模型可用 `--key-variable`、`--endpoint`、`--model` 更换，接口需兼容 OpenAI 的 chat completions），`--only` 可限定字典或脚本。

- 第一条同时检查客户端自带的界面文字表（按钮、弹窗与提示，写入 `overrides/ui_texts`），并在 `unmapped_fields` 列出有日文但尚未登记到 `mapping-overrides.json` 的主表字段；登记之后才会计入缺口。
- 主表补译写入 `overrides/<字典>/zh_Hant.json`，剧情补译写入 `novels/<脚本>/zh_Hant.json`，安装时并入本地缓存；上游已有的条目始终优先。
- 译文通过检查才会保存：占位符、数字、富文本标签与换行必须对得上；不得残留假名，汉字须是繁体字形；剧情台词去掉注音只留正文、全角数字改写、不整句加引号、拖长音和引号用中文标点。
- `spellings.json` 是统一用字表（如「妳」写作「你」），跟随上游译文的用字。
- `wording.json` 列出称呼与世界观用词的几种写法。每个角色沿用上游里自己已有的写法，没有先例时取多数角色的写法，再没有才用表里的默认写法；只剩一种写法可选时工具直接改写，其余情况附上原因退回重译。
- 现有补译不符合当前规则时视为缺口，下次带 `--translate` 运行时连同旧译文和原因一起送修。

## 本地兼容补丁

- 排除主表 `MNgWords`（屏蔽词表）的翻译映射，避免影响起名过滤规则。
- `input-text-compat.patch`：保护 `TMP_InputField` 的玩家输入值不被 UI 翻译覆盖，仅翻译占位提示文本。
- `general-text-compat.patch`：修复空字典屏蔽新技能字典、带参数技能描述无法命中、以及纯汉字词条被跳过的问题，精准保留技能固定秒数、HIT 数与触发条件。

## 命令行更新与快捷键

也可在退出游戏后，于项目根目录手动执行更新：

```powershell
.\update-translation.ps1 -Fetch
```

该命令会拉取最新译文、合并补译、重建本地清单并编译安装插件（省略 `-Fetch` 则仅用本地缓存重新安装）。安装记录保存在 `artifacts/translation/installed.json`，备份位于 `artifacts/translation/backups/`。

游戏内快捷键：`F8` 切换翻译开关，`F10` 重载配置文件。
