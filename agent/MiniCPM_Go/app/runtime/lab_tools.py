"""Local model catalogue and bounded frame transport, no UI or network."""

import os
import socket
import sys
import time
from pathlib import Path


def choices():
    import pet_vision, pet_world, pet_peek

    games = dict(
        hand=("手势玩伴", "挥手、握拳、比耶或点赞"),
        face=("表情互动", "微笑、眨眼或歪头"),
        pose=("姿势挑战", "站远一点，跟着提示摆姿势"),
        smile=("笑脸挑战", "面向镜头笑一笑"),
        peek=("躲猫猫", "躲起来再回来"),
        **pet_world.MODES,
    )
    models = {**pet_vision.MODELS, **pet_world.MODELS, **pet_peek.MODELS}
    return games, models


def catalog(op, arg):
    games, models = choices()
    if op == "pet.lab":
        return dict(
            title="探索乐园",
            rows=[
                dict(label=name, hint=hint, op="pet.model", arg=key)
                for key, (name, hint) in games.items()
            ],
        )
    name, hint = games[arg]
    return dict(
        title=name,
        body=hint + "\n点选模型后开启本地镜头，最多 90 秒。不会上传或保存画面。",
        rows=[
            dict(
                label=model or "板载图像算法",
                hint="开始挑战",
                op="lab.start",
                arg=arg + ":" + str(i),
            )
            for i, model in enumerate(models[arg] or (None,))
        ],
    )


def stream(channel, selection):
    import pet_local

    key, idx = selection.split(":")
    games, models = choices()
    name, _ = games[key]
    frame = pet_local.Feed(key, (models[key] or (None,))[int(idx)])
    try:
        channel.settimeout(3)
        start = time.monotonic()
        while time.monotonic() - start < 101 and channel.recv(1) == b"N":
            while not (packet := frame.poll(time.monotonic())):
                time.sleep(0.009)
            result, rgb = packet
            status = "\n".join(
                (name, str(result["title"]), str(result["detail"]), str(result["ms"]))
            )
            channel.sendall(
                bytes([int(bool(result["score"]))]) + status.encode()[:510].ljust(511, b"\0") + rgb
            )
    finally:
        frame.close()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    with socket.socket(fileno=0) as channel:
        stream(channel, sys.argv[1])
