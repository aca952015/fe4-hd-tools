# 配音验收

使用 Python 3.9 以上版本和 Godot 4.8。在工具仓库根目录运行。默认游戏工程位于同级 `fe4-hd`，也可在子命令前加 `--game 路径`。输出文件使用新路径。工具仅读取游戏录音，临时采样在本次运行结束时清除。

## 核对资源和打包结果

```sh
python3 voice.py check --out .work/before.json
python3 voice.py check --baseline .work/before.json --out .work/after.json
python3 voice.py check --pack /path/to/game.pck --pack /path/to/game.zip
```

第一次运行保存 SHA-256 清单。获得新版配音后，第二条命令统计增加、变更和移除的录音及索引，最多列出前 20 个变化。单用 `--baseline` 时，正常变化只做记录。

- 核对剧情、子代替代人选、单位选择、主城出击和战斗特写。检查路径、文件大小、重复项、遗漏、额外文件、分目录计数和汇总值。
- 通过游戏的音频库逐条加载，核对 `voice_mapping.json` 和 `fe4.voices.json`。每个 `--pack` 都通过独立的 Godot 进程启动，逐条比对字节摘要。
- 在源码工程中切换两种语言，逐一检查涉及替代角色的家庭组合、无关角色变化、字幕中的人名和实际选中的录音。同一录音可被不同章节引用。

## 复核增量

```sh
python3 voice.py check --baseline .work/before.json --jobs .work/jobs.json
python3 voice.py live --jobs .work/jobs.json
python3 voice.py live --file voice/unit_select/unit_select_cv_001_01.ogg
```

验收清单为 JSON，包含 `jobs.fix` 和 `jobs.review` 两个数组。每行的 `file` 填相对工程的 `hd_data/audio/voice/…ogg` 路径，`sha256` 填修复前的摘要。待修复项应发生变化，复听项应保持原样。与 `--baseline` 同用时，另核对原始摘要，拒绝范围外的录音或演员表变更。允许配音索引随录音更新。

`live` 将所选录音送入游戏的 Voice 和 Master 总线，在无窗口模式采集两路输出，检查起停、播放进度、可听采样、丢帧和超过满量程的峰值。默认音量为 9，可用 `--level 1` 到 `--level 10` 调整。按实际播放时长执行。可重复指定 `--file`，也可用 `--baseline` 选择新增与修改的录音。

## 峰值与响度

```sh
python3 -m pip install -r tools/voice/requirements.txt
python3 voice.py measure --jobs .work/jobs.json --out .work/levels.json
python3 voice.py measure --all --max-dbtp -1.05 --out .work/full.json
```

只有 `measure` 需要额外的 Python 包。输入应为 22,050 Hz 单声道 Ogg Vorbis。每批最多 96 条，分别检查原始解码和 Godot 实际混音采样率下的结果。每条记录时长、原始综合响度 LUFS、混音采样率及两路的 EBU R128 和四倍过采样峰值。极短片段的综合响度可能为空。取四项峰值的最大值与阈值比较，默认阈值为 −1.05 dBTP。超限时保留测量报告并以非零状态退出。

摘要变化、峰值和路由检查均无法判断发音、台词内容或表演质量，这部分仍需复听。
