# FE4-HD 工具

| 用途 | 从仓库根目录运行 | 说明 |
| --- | --- | --- |
| 配音验收 | `python3 voice.py check` | [录音清单、角色替代、发布包、增量复核和峰值](tools/voice/README.md) |
| 同行战斗 | `python3 relay.py check` | [协防、反击、经验与八组实机画面导出](tools/relay/README.md) |
| 手柄通关 | `python3 ai_pad.py check --smoke` | [扩展规则第 3 版，15 章手柄路线和检查点](tools/ai_pad/README.md) |
| 仓库维护 | `python3 history.py --help` | [从完整备份生成瘦身后的 main 包与提交号对照表](tools/history/README.md) |
| 肖像图集 | `python3 portraits.py check` | [核对头像、立绘、出场编号和发布包](#肖像图集) |
| 成长率 | `python3 growth.py check` | [个人成长、圣血、换代与全部升级抽数](tools/growth/README.md) |
| 难度模拟 | `python3 balance.py check` | [序章与第一章通关对照、站位策略、逐局重放](tools/balance/README.md) |
| 序章地图演出 | `python3 field.py check` | [艾婷被掳、两批援军、敌我回血预览及原版重新采集](tools/field/README.md) |
| 战斗镜头 | `python3 battle.py check` | [48 场战斗、资源构建与独立查看器](#战斗工具) |
| ROM 战斗回放 | `python3 battle.py replay --help` | [序章十场实录、逐帧 PNG 和 HD 动作核对](#rom-战斗回放) |

运行检查使用 Python 3.9 以上版本和 Godot 4.8，默认读取同级目录的 `fe4-hd`。快速检查无需 ROM。手柄路线需要有完整历史的游戏仓库，难度模拟需要 `validation/extended/rev3`。仅测试工具本身可运行 `python3 -m unittest discover -v`。

历史清理保留了当前游戏工程。下文链接指向对应的提交记录，旧版本已被替换的部分素材仅在清理前备份中保留。需要完整素材时，请用游戏仓库当前的 `main` 或清理前的完整副本。

## 肖像图集

使用 Python 3.9 或更高版本和 Godot 4.8，配套使用当前 [游戏工程](https://github.com/aca952015/fe4-hd/tree/main)。

```sh
python3 portraits.py check
python3 portraits.py --game ../fe4-hd check --pack /path/to/fe4-hd.zip --pack /path/to/fe4-hd.pck
```

[检查脚本](tools/portraits/check.gd)直接读取游戏加载的纹理，核对尺寸、透明区域、重复图、重复出场编号、单位和对白对应关系。角色有独立图时，回退到通用兵种会报错。旁白和塔中之声无需肖像。检查只比较数据和像素，画风、构图和人物相貌仍需看图确认。

`--pack` 可重复指定已构建的游戏发布包。每个包在空目录下独立启动，校验值必须与工程一致。Godot 不在 PATH 中时可在 `check` 后加 `--godot /path/to/godot`。工具只打印结果，保留原工程和存档。

| 输出项 | 验收参考值 | 含义 |
| --- | ---: | --- |
| `main` | 688 | 正传 344 套独立头像和半身像 |
| `side` | 48 | 外传 24 套独立头像和半身像 |
| `aliases` | 58 | 29 个重复出场编号复用的头像和半身像 |
| `actors` | 569 | 战役角色记录，含按职业选图的普通部队 |
| `classes` | 73 | 职业和性别对应的选图规则 |
| `speakers` | 198 | 191 个数字对白编号和 7 个城内接待编号 |

## 战斗工具

用于原版战斗观测、人物和武器资源构建、镜头对照、逐帧导出及独立查看器打包。[游戏工程](https://github.com/aca952015/fe4-hd)提供 Godot 运行代码和美术资源。已验证 [8d491ff](https://github.com/aca952015/fe4-hd/commit/8d491ff2898b1898c4329289f6e64439db4787d6) 的旧图集和 [5a95a6c](https://github.com/aca952015/fe4-hd/commit/5a95a6c491aed499c67942df4d1a49abb249b1ba) 的重绘图集。

## 快速检查

使用 Python 3.9 或更高版本和 Godot 4.8。将游戏工程 `fe4-hd` 和本仓库 `fe4-hd-tools` 放在同一父目录下。以下命令从本仓库根目录执行。

```sh
python3 battle.py check
```

命令在临时工程中运行 **12 组、48 场关键镜头对照**，再用查看器检查 28 场回放和镜像，共 22,442 帧。完成后自动清理。无需 ROM、模拟器或额外 Python 包。游戏在其他位置时，用 `python3 battle.py --game /path/to/fe4-hd check`。Godot 不在 PATH 中时，在 `check` 后加 `--godot /path/to/godot`。

| 关键对照 | 场次 | 检查内容 |
| --- | ---: | --- |
| 连击和收招 | 30 | 投斧接回、弓箭反击落空、法术收招、连续施法后近身反击、火焰之剑反击、连续回避。分别从左右起手，每一击后单独录制收尾 |
| 反击条件 | 18 | 同人物、地形、首击结果下，比较装备射程不足、射程足够但未反击、实际反击。覆盖龙卷风、两个方向的强雷、投斧、大地之剑和雷电之剑 |

[验证数据](validation/battle/camera_controls.json)和同名二进制文件保存输入、事件与轨迹摘要。比较 15,009 个原版指令帧上的角色横坐标、镜头、地形、出手和反应时点。HD 背景和特效保留项目画风，两场击败演出正常播放时会缩短退场。只检查工具的文件隔离和摘要完整性可运行 `python3 -m unittest -v test_battle`。

## ROM 战斗回放

在工具仓库根目录运行。下面的命令从手柄输入重放第 03 场骑士闪避和第 04 场铁斧命中，输出完整录像和四张关键帧。场次与游戏查看器一致，首击分派为第 0 帧。可选的 `--compare-hd` 调用游戏工程的播放逻辑核对双方动作、坐标、朝向与 HP。

```sh
python3 battle.py --game ../fe4-hd replay --source "$SOURCE" --core "$CORE" \
  --scene 3 4 --frame 86 99 101 102 --compare-hd --out .work/axe
```

- 需要 macOS arm64、C 编译器、Python 3.9 以上版本及 Pillow。设置 `SOURCE` 指向自己的原版 `*.sfc` 与 `06*.csv` 所在目录，`CORE` 指向匹配的 Snes9x libretro 动态库。[原版和内核校验值](#重新观测和构建)在载入前核验。第 01 至 04 场使用 CSV 的 A、B 两段输入，第 05 至 10 场使用内置冷启动按键路线。无需拆帧资料、存档或工作副本。
- 省略 `--game` 时读取同级 `fe4-hd` 的物品表和 `validation/battle/routes.json`。仅 `--compare-hd` 需要 Godot 4.8，可用 `--godot` 指定程序。MP4 需要含 libx264 的 FFmpeg，可用 `--ffmpeg` 指定。加 `--no-video` 可跳过编码。
- `--scene` 接受 1 至 10 的一个或多个编号。`--frame` 对所选场次使用相同的帧号，也可改用 `--frames` 保存全部 256×224 PNG。输出目录须为游戏仓库外的新目录。每次只跑所需的输入路线，保留原版完整退场。

`scene-03/rom.mp4` 来自 Snes9x 的视频回调，按 60.0988 帧每秒逐帧播放，最近邻放大四倍，静音。`scene-03/0099.png` 是此场第 99 帧原尺寸画面，对应路线 B 的第 9770 步。原版界面、场景和特效一并保留。

`scene-03/replay.json` 记录卡带、内核与原始 RGB565 画面流的 SHA-256，以及通过基准核对的战斗事件和逐帧数据。每帧的 `route_frame` 从 1 起算，`tick` 从 0 起算。`displayed` 是该帧显示的对象列表，`submitted` 是本帧提交给下一次垂直消隐的列表。前两项依次为右、左角色，后两项为投射物。每个可见对象按动作编号、横坐标、纵坐标和翻转标志排列。`hp` 也按右、左排列。挥空仍可能有 `hit` 时点，实际命中需看 `impact` 和血量变化。

若 ROM 实测与基准不符，程序报错并丢弃临时结果。启用 HD 对比时，`hd_comparison` 单列共同帧数、原版独有的退场帧数与差异帧。发现共同帧差异会保留报告并返回非零状态。该选项核对的是播放数据，武器轮廓和斧光等画面差异需结合关键帧判断。

## 创建工作副本

```sh
python3 battle.py prepare .work/battle
godot --path .work/battle
```

[准备脚本](battle.py)把游戏资源、运行代码和验证资料复制到新目录，再加入本仓库的工具、测试和关键对照。工作副本使用独立的 Godot 项目名和存档目录。不会写回游戏工程。请预留约 500 MB 磁盘空间。更新游戏或工具后重新准备到新目录，已存在的目录会保留。

查看器按 **L** 选场次，**空格** 暂停，**左右键** 逐帧，**M** 镜像，**V** 查看动作信息，**X** 切换倍速。**T** 查看 TS30 骑乘施法，**C** 查看步兵施法，**J** 查看魔法剑，**H** 查看远攻地形。

### 导出真实渲染画面

```sh
godot --path .work/battle --resolution 1280x720 --fixed-fps 60 --audio-driver Dummy \
  --script res://tools/battle/export_frames.gd -- 28 "$PWD/.work/frames" 34 423 784
```

[导出工具](tools/battle/export_frames.gd)需要图形显示。场次从 1 起算，帧号从 0 起算。输出到新的绝对路径目录，每张 PNG 对应一个实际渲染帧。`frames.json` 记录帧率、帧号和事件。省略帧号时导出事件帧和最后一帧，可加 `--mirror` 镜像，或加 `--fixed-camera` 查看两格固定镜头。仅在需要完整序列时使用 `--all`。

### 打包独立查看器

```sh
python3 .work/battle/tools/battle/pack_viewer.py .work/viewer.zip --compact
```

使用新文件名。`--compact` 会解压生成的 ZIP，比较打包前后的 28 场回放及其镜像。解压后可直接用 Godot 4.8 导入。ZIP 含游戏画面和音效，请妥善保管。

## 重新观测和构建

以下步骤只在重测原版或重建资产时使用。请使用自己持有的资料。脚本从所在工程查找资源，因此要调用 **工作副本内** 的脚本。默认输出位于工作副本，原始观测目录放在副本外。

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
B=.work/battle/tools/battle
OBS="$PWD/.work/observations"
mkdir -p "$OBS"
```

设置环境变量 `SOURCE` 指向自己的源资料目录，`CORE` 指向本地 Snes9x libretro 动态库。原版实测需要 macOS、C 编译器和与[观测器](tools/battle/replay.py)匹配的内核。只做离线查看或运行快速检查时无需准备这些资料。

| 用途 | 输入 |
| --- | --- |
| 原版观测 | 无头 4 MiB 原版 `*.sfc`、`06*.csv` 输入回放序列及 `FE4-01-*.zip` 到 `FE4-06-*.zip` 拆帧资料 |
| 人物及配装构建 | 原版与拆帧资料，另备 `FE4-TS30-Mounted-Magic*.zip`、`FE4-Battle-ROM-Evidence*.xlsx` 和 `FE4-TS30-Pairing-Checks*.xlsx` |
| 武器造型 | 游戏的 `content/fe4.prologue.json`，无需 ROM |

原版 SHA-256 为 `d942514647a0249fbb827a0e292d0fcf8df7fef2b74fbcc31376c70f7d112df1`。内核 SHA-256 为 `f8176c8eb3df1a3bf7a537413e16f13d812227af4bfc8107f7868e427330293a`。不同版本的资料使用不同观测目录，避免混用旧缓存。

### 只采集关键对照

```sh
python3 "$B/camera_survey.py" "$SOURCE" "$CORE" "$OBS/controls" --controls
python3 "$B/camera_matrix.py" "$SOURCE" "$OBS/controls" "$OBS/check" \
  --controls --check-all-pixels --reference "$OBS/reference"
```

两步都保留 `--controls`，省略后会进入大规模总册流程。第一步只记录原版，第二步将同样的战斗条件交给 Godot 独立演出。`--check-all-pixels` 校验原版画面缓存摘要。对照通过后才写入指定的参考目录。可在 `$OBS/check.errors.json` 定位差异。

### 生成离线逐帧对照

```sh
python3 "$B/camera_changes.py" "$SOURCE" "$CORE" "$BEFORE" "$OBS/changes.zip" \
  --cache "$OBS/controls"
python3 "$B/camera_playback.py" "$SOURCE" "$CORE" "$OBS/counter.zip" N05343 --counter \
  --cache "$OBS/controls"
```

- [三栏回放](tools/battle/camera_changes.py)中的 `BEFORE` 是较早的游戏工程根目录，需要带有 `tools/battle/camera_review.gd`。可使用清理前的完整副本，旧代码见 [f376063](https://github.com/aca952015/fe4-hd/commit/f376063)。新版取当前工作副本。脚本分别渲染两版，校验新版与原版的 6 场连击，再生成离线 HTML 和逐帧 CSV。浏览器可跳到首次偏差或最大偏差帧。
- [双栏回放](tools/battle/camera_playback.py)支持镜头 C、时序 T 和条件 N 编号，`--counter` 为选中的条件补充反击对照。未命中的缓存会单独采集。解压后用支持 WebP 和 DecompressionStream 的浏览器打开 HTML。画面包含闪光。

### 资源构建及其他工具

```sh
python3 "$B/build_figures.py" "$SOURCE"
python3 "$B/build_checks.py" "$SOURCE"
python3 "$B/build_weapons.py"
```

也可直接从工具仓库运行 `python3 tools/battle/build_weapons.py --content ../fe4-hd/content/fe4.prologue.json --out .work/weapons.json`。

| 功能 | 工具 |
| --- | --- |
| 观测、测量及压缩动作轨迹 | [capture.py](tools/battle/capture.py)、[build_motion.py](tools/battle/build_motion.py)、[observe.c](tools/battle/observe.c) |
| 魔法分层、时钟和切景 | [capture_magic.py](tools/battle/capture_magic.py)、[build_magic.py](tools/battle/build_magic.py)、[verify_camera.py](tools/battle/verify_camera.py)、[build_cuts.py](tools/battle/build_cuts.py) |
| 命中、信号、人物像素、地形和动作衔接 | [verify 系列](tools/battle/)、[Godot 专项测试](tests/) |
| 镜头总册、反击三方对照与校验 | [camera_book.py](tools/battle/camera_book.py)、[camera_range.py](tools/battle/camera_range.py)、[verify_camera_book.py](tools/battle/verify_camera_book.py) |

各 Python 命令可加 `--help`。动作库采集与镜头对照使用不同的缓存格式。仅做小样本环境检查时，使用 `capture.py "$SOURCE" "$CORE" "$OBS/probe" --probe --workers 1`。完整动作库重建和专题测量见[配套版本说明](https://github.com/aca952015/fe4-hd/blob/8d491ff2898b1898c4329289f6e64439db4787d6/docs/ROM_BATTLE.md#可选的离线重建)。

本仓库只提交工具代码、模板、测试和关键对照摘要。工作副本、原版镜像、拆帧资料、模拟器、画面缓存及打包文件留在本地。
