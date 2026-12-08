"""Capture the local, single-player CollectMineralShards mini-game."""

import hashlib
import os
import socket
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path


MAP_NAME = "CollectMineralShards"
MOVE = 16
STEP_LOOPS = 8


def capture_game(install, output, frames, seed):
    if sys.platform != "win32":
        raise RuntimeError("请使用 Windows Python 启动已安装的 Windows 版星际争霸 II。")
    if frames < 2 or not 0 <= seed < 2**32:
        raise ValueError("frames 至少为 2，seed 必须是无符号 32 位整数。")

    deps = Path(__file__).resolve().parent / ".deps"
    if deps.is_dir():
        sys.path.insert(0, str(deps))

    import websocket
    from s2clientprotocol import common_pb2 as common
    from s2clientprotocol import error_pb2 as action_result
    from s2clientprotocol import raw_pb2 as raw
    from s2clientprotocol import sc2api_pb2 as sc2

    program_files = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    install = install or Path(os.environ.get("SC2PATH", Path(program_files) / "StarCraft II"))
    install = install.resolve()
    binaries = sorted(
        install.glob("Versions/Base*/SC2_x64.exe"),
        key=lambda path: int(path.parent.name.removeprefix("Base"))
        if path.parent.name.removeprefix("Base").isdigit() else -1,
    )
    if not binaries:
        raise FileNotFoundError(f"未在 {install} 的 Versions 下找到 SC2_x64.exe")
    maps = list((install / "Maps").rglob(f"{MAP_NAME}.SC2Map"))
    if not maps:
        raise FileNotFoundError(f"未在 {install / 'Maps'} 下找到 {MAP_NAME}.SC2Map")
    map_path = maps[0]
    map_data = map_path.read_bytes()

    with socket.socket() as free_port:
        free_port.bind(("127.0.0.1", 0))
        port = free_port.getsockname()[1]
    workdir = install / "Support64"
    steps = []
    mineral_types = set()
    with tempfile.TemporaryDirectory(prefix="sc2-mineral-") as game_temp:
        game = subprocess.Popen(
            [
                str(binaries[-1]), "-listen", "127.0.0.1", "-port", str(port),
                "-displayMode", "0", "-dataDir", str(install) + os.sep,
                "-tempDir", game_temp + os.sep,
            ],
            cwd=workdir if workdir.is_dir() else install,
        )
        connection = None
        try:
            wait_until = time.monotonic() + 40
            while connection is None:
                if game.poll() is not None:
                    raise RuntimeError(f"SC2 启动后退出，状态码 {game.returncode}")
                try:
                    connection = websocket.create_connection(
                        f"ws://127.0.0.1:{port}/sc2api", timeout=2,
                        http_no_proxy=["127.0.0.1"], suppress_origin=True,
                    )
                except (OSError, websocket.WebSocketException) as error:
                    if time.monotonic() >= wait_until:
                        raise RuntimeError("等待 SC2 本机接口超时。") from error
                    time.sleep(0.25)
            connection.settimeout(30)

            def request(field, payload):
                connection.send_binary(sc2.Request(**{field: payload}).SerializeToString())
                reply = sc2.Response.FromString(connection.recv())
                if reply.error:
                    raise RuntimeError(f"SC2 {field}: {', '.join(reply.error)}")
                if not reply.HasField(field):
                    raise RuntimeError(f"SC2 {field}: 响应缺失")
                result = getattr(reply, field)
                if "error" in result.DESCRIPTOR.fields_by_name and result.HasField("error"):
                    raise RuntimeError(f"SC2 {field}: {result}")
                return result

            ping = request("ping", sc2.RequestPing())
            request("create_game", sc2.RequestCreateGame(
                local_map=sc2.LocalMap(
                    map_path=str(map_path.relative_to(install / "Maps")).replace("\\", "/"),
                    map_data=map_data,
                ),
                player_setup=[sc2.PlayerSetup(type=sc2.Participant)],
                disable_fog=True, realtime=False, random_seed=seed,
            ))
            request("join_game", sc2.RequestJoinGame(
                race=common.Terran, options=sc2.InterfaceOptions(raw=True, score=True),
            ))
            print(f"已进入 {MAP_NAME}，游戏版本 {ping.game_version}。", flush=True)
            for index in range(frames):
                snapshot = request("observation", sc2.RequestObservation(disable_fog=True))
                observation = snapshot.observation
                if snapshot.player_result:
                    break
                # The official scripted agent also identifies shards by neutral ownership on this map.
                minerals = [
                    unit for unit in observation.raw_data.units
                    if unit.alliance == raw.Neutral and unit.display_type == raw.Visible
                ]
                mineral_types.update(unit.unit_type for unit in minerals)
                steps.append({
                    "loop": observation.game_loop,
                    "present": [str(unit.tag) for unit in minerals],
                    "score": observation.score.score,
                })
                if index == 0 and not minerals:
                    raise RuntimeError("迷你任务的第一帧没有可见矿物。")
                if index + 1 == frames:
                    break
                actors = [unit for unit in observation.raw_data.units if unit.alliance == raw.Self]
                if actors and minerals:
                    actor = min(actors, key=lambda unit: unit.tag)
                    target = min(minerals, key=lambda unit: (
                        (unit.pos.x - actor.pos.x) ** 2 + (unit.pos.y - actor.pos.y) ** 2,
                        unit.tag,
                    ))
                    response = request("action", sc2.RequestAction(actions=[
                        sc2.Action(action_raw=raw.ActionRaw(
                            unit_command=raw.ActionRawUnitCommand(
                                ability_id=MOVE,
                                target_world_space_pos=common.Point2D(x=target.pos.x, y=target.pos.y),
                                unit_tags=[actor.tag],
                            )
                        ))
                    ]))
                    if list(response.result) != [action_result.Success]:
                        raise RuntimeError(f"SC2 采集移动请求被拒绝：{list(response.result)}")
                request("step", sc2.RequestStep(count=STEP_LOOPS))
            output.mkdir(parents=True, exist_ok=True)
            replay = request("save_replay", sc2.RequestSaveReplay())
            if replay.data:
                (output / "MineralMemory.SC2Replay").write_bytes(replay.data)
        finally:
            if connection is not None:
                connection.close(timeout=1)
            if game.poll() is None:
                game.terminate()
                game.wait(timeout=10)
    return {
        "source": "sc2",
        "map": MAP_NAME,
        "map_sha256": hashlib.sha256(map_data).hexdigest(),
        "game_version": ping.game_version,
        "base_build": ping.base_build,
        "protocol_version": version("s2clientprotocol"),
        "seed": seed,
        "step_loops": STEP_LOOPS,
        "neutral_unit_types": sorted(mineral_types),
        "steps": steps,
    }
