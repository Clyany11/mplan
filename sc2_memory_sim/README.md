# 星际争霸 II 矿物采集记忆仿真

单人矿物采集迷你任务产生连续观测。采集脚本只在本机启动 `CollectMineralShards`，在地图内移动到矿物并保存游戏录像。离线评测让三种记忆策略读取同一条轨迹。

## 查看报告

用浏览器打开 `results/game/report.html`，拖动时间轴定位游戏帧。报告显示本时点收到的观测、各策略引用的帧和每个矿物的预测状态。表格以全部判断为分母，单列未知、错误和误报仍存在。

同一目录保存 `MineralMemory.SC2Replay`、完整采集轨迹 `trace.json` 和结果 `metrics.json`。录像可以用已安装的星际争霸 II 打开。另有无需游戏依赖的教学报告 `results/demo/report.html`。

## 在 Windows 重新采集

游戏安装在默认位置且项目依赖已准备时，可在 Windows 文件资源管理器中双击 `run_windows.cmd`，采集完成后会打开报告。也可以在 Windows PowerShell 中运行下面的命令。

```powershell
Set-Location -LiteralPath '\\wsl.localhost\Ubuntu\home\chen\code\DOMINO_1\sc2_memory_sim'
py -3 -B -X utf8 audit.py game --frames 100 --seed 42
```

换到没有本地依赖的机器时，可以先执行 `py -3 -m pip install --target .deps -r requirements.txt`。地图需要位于游戏安装目录的 `Maps` 下。其他安装位置可通过 `--install` 指定。默认输出按模式写入 `results`，用 `--out` 指定独立目录可以保留不同轮次。

## 对同一条轨迹复算

在 WSL 的项目根目录运行：

```bash
python3 sc2_memory_sim/audit.py replay --trace sc2_memory_sim/results/game/trace.json --out sc2_memory_sim/results/game_complete --complete
python3 sc2_memory_sim/audit.py demo
```

`replay` 和 `demo` 只依赖 Python 标准库。`--complete` 交付每一帧，默认模式按固定规则延迟或丢弃部分观测。完整采集数据给评测器提供参考状态，记忆策略只能读取已经交付的观测。初始帧上的矿物是固定评测对象，游戏后续刷新的矿物属于另外的记录。

当前帧法只使用本时点收到的最新帧。首帧保留法持续沿用首帧。按版本更新法保留已收到的最新游戏帧，可以在短暂无观测时复用，默认超过两个采样间隔后输出未知。这三个规则验证证据版本与可见性的影响，适用于一条轨迹内的机制对照。

[PySC2 官方迷你任务说明](https://github.com/google-deepmind/pysc2/blob/master/docs/mini_games.md) · [暴雪本地接口](https://github.com/Blizzard/s2client-proto/blob/master/docs/protocol.md)
