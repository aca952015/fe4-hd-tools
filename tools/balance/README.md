# 序章与第一章难度模拟

需要 Python 3.9 以上和 Godot 4.8。使用同级目录下的 `fe4-hd`，游戏版本须包含 `validation/extended/rev3`。也可在子命令前指定 `--game` 和 `--godot`。从工具仓库根目录运行，无需 ROM 或额外 Python 包。

## 复核全员通关

```sh
python3 balance.py check
```

按扩展规则第 3 版重放游戏仓库的两份指令，检查序章 18 回合、10 人、5 座村庄，第一章 32 回合、15 人、3 座村庄。两章合计 660 条指令，无人阵亡或撤退，艾拉和扎姆卡均在队。这条路线针对招募和访问单独规划，常规模拟不会强制达成这些目标。

## 比较敌军强化前后

```sh
python3 balance.py run --mode prior --count 60 --jobs 4 --out output/prior.json
python3 balance.py run --mode extended --count 60 --jobs 4 --out output/extended.json
python3 balance.py replay output/extended.json --id 2
```

- `prior` 使用强化前的扩展战役规则，`rev3` 使用两章参考路线录制时的规则，`extended` 使用游戏当前的扩展规则。`standard` 可作为标准模式参照。
- 默认从策略编号 1 开始，跑 1 局，每回合比较至多 4 套行动。可调整 `--start`、`--count` 和 `--candidates`。`--jobs` 指定同时运行的独立 Godot 进程数，默认 1。
- 输出路径可省略。指定 `--out` 会保存每局逐章结果和指令，需使用游戏目录之外的新文件。`replay` 读取编号对应的行动，逐章核对每项结果。
- 序章通关后才进入第一章。等级、队伍、损失、武器、资金与随机状态按正常流程继承。不会把固定队伍的单章试验混入连续战役统计。

## 改变我方打法

```sh
python3 balance.py run --prologue-only --count 60 --jobs 4 --protect lord
python3 balance.py run --prologue-only --count 60 --jobs 4 --weapon steel
python3 balance.py run --prologue-only --count 24 --candidates 1
```

`--protect lord` 让辛格尔德在前 8 回合尽量避免接敌过多。`mage` 让阿塞尔少进敌军威胁格，前 8 回合尽量靠近雷克斯。`both` 兼顾两人，默认 `none`。`--weapon steel` 或 `lance` 只限制第一回合辛格尔德攻击开局野盗时的武器，默认 `auto`。两种选项都只影响序章的我方决策。

## 统计口径

每个编号对应一套我方行动优先级和取舍，初始游戏随机种子保持不变。模拟会从同一回合起点试走多套行动，连敌方回合一起比较，再保留得分最高的分支。`--candidates 1` 只执行一套。结果用于比较这些策略在相同条件下的表现，不能推算真人通关概率。

序章观察至第 35 回合，第一章至第 52 回合。到达上限仍在进行的场次计入 `limit`，与战败 `lost` 分列。`no_losses` 指胜局中我方无人阵亡或撤退，漏招不计阵亡。`median_turns` 只统计通关局。`both` 以全部出发局数为分母。

每局使用单独的临时用户目录。策略只提交游戏允许的指令，结束后再由游戏存档读取逻辑从头重放，核对整份序列化状态。工具自身的测试可运行 `python3 -m unittest -v test_balance`。
