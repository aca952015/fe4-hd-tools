# 序章地图演出对照

从工具仓库根目录运行 [field.py](../../field.py)。快速检查需要 Python 3.9+ 和 Godot 4.8，位置误差参考 [0e9d875](https://github.com/aca952015/fe4-hd/commit/0e9d875d291cbc443b3ae5e1c6a8be022a9fefe4)，运行时使用完整的游戏工程。默认读取同级目录的 `fe4-hd` 源码工程。单独发行的游戏包缺少测试脚本和操作记录。

```sh
python3 field.py check
python3 field.py --game /path/to/fe4-hd check --godot /path/to/godot --out .work/run-01
python3 field.py compare .work/run-01/hd.json --strict
```

`check` 在临时用户目录中驱动游戏，沿用游戏自己的序章操作记录，逐帧采集地图上可见的角色。省略 `--out` 时只打印结果。指定输出目录时请选择游戏工程外的新目录，工具会拒绝覆盖旧结果。

`compare` 只需 Python 和已有的 `hd.json`。它和 `check` 都默认使用仓库内的[原版测量数据](../../validation/field/prologue.json)，也可以用 `--reference` 读取先前录制的 `reference.json`。重新分析时加 `--out` 可另存报告和逐帧表格。

## 检查范围

| 原版事件 | 片段 | 按出场顺序列出的单位 | 相对领队的首次位移延迟 |
| --- | --- | --- | --- |
| 318168 | gate · 出城 | 冈多尔夫、艾婷 | 0、43 帧 |
| 318168 | road · 赶往桥头 | 冈多尔夫、艾婷 | 0、4 帧 |
| 318168 | bridge · 过桥 | 冈多尔夫、艾婷、桥头士兵 | 0、3、60 帧 |
| 318168 | south · 南行 | 冈多尔夫、艾婷、桥头士兵 | 0、3、20 帧 |
| 318344 | turn2 · 援军 | 阿塞尔 D010、雷克斯 D014 | 0、22 帧 |
| 3182E2 | turn3 · 援军 | 乔安 D006、菲恩 D005、艾斯琳 D017 | 0、27、56 帧 |

每段以领队首次位移前一帧为 0，保留同段其他角色的时间差。原版用移动脚本的放行点分段，HD 用对应的对白边界定位各段。对白等待时长不参与比较。每格为 16 个坐标单位，HD 的插值可有小数。原版的启动槽位可早于人物可见时间，表中记录的是实际位移。

- `hd.json` 保存 HD 的时间轴、计划路径、可见角色的坐标、动画帧、左右翻转、脚底投影和镜头信息。
- `frames.csv` 每行对应一名角色在某一时刻的采样。两侧同时可见时才计算位置误差，空白表示该侧尚未出现或已离场。采样中断、缺少参与角色或移动中缺帧会中止检查。
- `report.json` 按角色列出首末位移帧、配对帧数、差异帧数、最大距离、首个偏差与峰值所在帧。还记录脚本镜头最大偏差、原版转向指令和 HD 停步时的姿态。原版北、东分别记作 N、E。

默认检查按 [0e9d875 的实测误差上限](compare.py) 判断。出城段两人分别最多提前 1 帧、4 帧到达，位置偏差上限分别为 1/16 格、3/16 格。两批援军的中间插值允许小于 1/16 格的已知误差。其余片段要求配对坐标一致。所有片段均检查起步时差和参与者。

`--strict` 将坐标与首末位移时差的允许偏差归零，当前验证版本会报出上述已知差异。退出码 0 表示符合所选限值，1 表示超出限值，2 表示输入、采集或工具执行失败。镜头构图和人物实际面向需要看画面确认。尤其是城门前的朝北回望，HD 计划中存在朝北指令，仅凭左右翻转无法判断美术是否表现了背身。

## 录制 HD 预览

```sh
python3 field.py preview .work/hd-01
```

需要可用的图形环境和支持 libx264 的 FFmpeg。可用 `--ffmpeg` 指定路径。`preview.mp4` 依次播放开场布阵、两批援军、敌方和我方回复。回复使用游戏 [test_turn_recovery.gd](https://github.com/aca952015/fe4-hd/blob/0e9d875d291cbc443b3ae5e1c6a8be022a9fefe4/tests/test_turn_recovery.gd) 的受伤场景，`recovery.json` 记录每帧的亮度和累计回血量，负帧号表示镜头仍在移动。该段用于检查 HD 表现，不参与原版坐标判定。

## 重新测量原版与并排录制

```sh
python3 field.py record .work/measure-01 --rom "$ROM" --core "$CORE"
python3 -m pip install 'Pillow>=9.1'
python3 field.py record .work/video-01 --rom "$ROM" --core "$CORE" --video
```

将 `ROM` 和 `CORE` 分别设为自己持有的原版镜像和本地 Snes9x libretro 动态库。使用已验证版本的游戏工程内的 [probe_field.py](https://github.com/aca952015/fe4-hd/blob/0e9d875d291cbc443b3ae5e1c6a8be022a9fefe4/tools/campaign/probe_field.py) 运行手柄回放并读取 WRAM。ROM 和实测内核的 SHA-256 见原版测量数据的 `rom`、`core`。支持 4 MiB 原版及带 512 字节文件头的同一镜像。录制会先校验原版坐标、放行点、镜头与四次转向，成功后在本次输出目录写入 `reference.json`。

只有并排视频需要 Pillow 绘制标题。使用系统中文字体，找不到时回退到 DejaVu Sans 或 Arial 英文标题。`field.mp4` 包含上述六段及第一次回望的局部半速回放。两种视频均以 60 帧每秒静音导出。原版视频采集按 RGB565 小端、256 × 224 读取，已在 macOS 上验证。

默认自动清理临时帧。视频命令可加 `--keep-frames` 保留本地原始采样，建议预留 3 GB。原版帧按模拟器帧号保存到 `sfc/`，HD 帧按事件与脚本时钟保存到 `hd/`。请将采集结果保留在忽略目录 `.work/`，仓库只保存代码、测试和数值基准。
