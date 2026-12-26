#!/usr/bin/env python3
"""empr anim bind-align fixer.

背景
----
CUE4Parse 导出链路里，PSK/PSA -> GLB 的转换把 PSA 的 ANIMKEYS 直接写进了 glTF 的
node 局部 TRS 轨道，但这条动画通道的“静态基准”与 PSK 生成的骨骼绑定局部 TRS 并不
一致（平移量级与旋转基准都不同）。渲染端把动画轨道直接喂给 AnimationMixer，就等于
把整条骨链从绑定姿态强行搬到一个错误的局部坐标系，表现为角色爆炸、长条拉伸、
点云飞散。

修法
----
把动画通道看作“相对首帧的增量”，再叠加到网格自身的绑定局部 TRS：

    R(t) = Rb * (R0^-1 * Rt)      # 四元数，Rb 来自网格绑定姿态
    T(t) = Tb + (Tt - T0)         # 向量，Tb 来自网格绑定姿态

首帧因此精确等于绑定姿态（包围盒与 bind 一致），后续帧保留原始动画的相对运动。

用法
----
    python tools/animfix.py --mesh char.glb --anim anim.glb --out anim_fixed.glb
    python tools/animfix.py --mesh char.glb --anim anim.glb --report   # 只体检不写文件

输出为“仅含动画”的 GLB，节点名与输入 mesh 的关节名一一对应，可直接替换原动画文件。
"""

from __future__ import annotations

import argparse
import json
import struct
import sys

import numpy as np

CT = {5120: ("i1", 1), 5121: ("u1", 1), 5122: ("i2", 2), 5123: ("u2", 2), 5125: ("u4", 4), 5126: ("f4", 4)}
NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def load_glb(path):
    blob = open(path, "rb").read()
    magic, version, length = struct.unpack_from("<III", blob, 0)
    if magic != 0x46546C67:
        raise SystemExit(f"{path} 不是 GLB")
    off, js, bin0 = 12, None, 0
    while off < length:
        clen, ctype = struct.unpack_from("<II", blob, off)
        off += 8
        chunk = blob[off:off + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode("utf-8").rstrip("\x00 "))
        elif ctype == 0x004E4942:
            bin0 = off
        off += clen
    if js is None:
        raise SystemExit(f"{path} 缺少 JSON chunk")
    return js, blob, bin0


def accessor(js, blob, bin0, ai):
    acc = js["accessors"][ai]
    bv = js["bufferViews"][acc["bufferView"]]
    dt, size = CT[acc["componentType"]]
    nc = NC[acc["type"]]
    start = bin0 + bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    arr = np.frombuffer(blob, dtype=np.dtype("<" + dt), count=acc["count"] * nc, offset=start)
    return arr.reshape(acc["count"], nc).astype(np.float64)


def qnorm(q):
    q = np.asarray(q, dtype=np.float64)
    n = np.linalg.norm(q, axis=-1, keepdims=True)
    n[n == 0] = 1.0
    return q / n


def qunit():
    return np.array([0.0, 0.0, 0.0, 1.0])


def qconj(q):
    q = np.asarray(q, dtype=np.float64)
    return np.concatenate([-q[..., :3], q[..., 3:]], axis=-1)


def qmul(a, b):
    ax, ay, az, aw = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    bx, by, bz, bw = b[..., 0], b[..., 1], b[..., 2], b[..., 3]
    return np.stack([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ], axis=-1)


def build_glb(js, binblob):
    js_bytes = json.dumps(js, separators=(",", ":")).encode("utf-8")
    js_bytes += b" " * ((4 - len(js_bytes) % 4) % 4)
    bin_bytes = binblob + b"\x00" * ((4 - len(binblob) % 4) % 4)
    total = 12 + 8 + len(js_bytes) + 8 + len(bin_bytes)
    out = bytearray()
    out += struct.pack("<III", 0x46546C67, 2, total)
    out += struct.pack("<II", len(js_bytes), 0x4E4F534A) + js_bytes
    out += struct.pack("<II", len(bin_bytes), 0x004E4942) + bin_bytes
    return bytes(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="empr: 把动画轨道重基到网格绑定姿态")
    ap.add_argument("--mesh", required=True, help="带蒙皮的网格 GLB（提供 bind 局部 TRS）")
    ap.add_argument("--anim", required=True, help="原始动画 GLB")
    ap.add_argument("--out", help="输出修正后的动画 GLB")
    ap.add_argument("--report", action="store_true", help="只打印体检报告")
    args = ap.parse_args(argv)

    mjs, _, _ = load_glb(args.mesh)
    bind = {}
    for n in mjs.get("nodes", []):
        nm = n.get("name")
        if not nm:
            continue
        bind[nm] = (
            np.array(n.get("translation", [0.0, 0.0, 0.0]), dtype=np.float64),
            qnorm(n.get("rotation", [0.0, 0.0, 0.0, 1.0])),
        )

    ajs, _, _ = load_glb(args.anim)
    if not ajs.get("animations"):
        raise SystemExit("动画 GLB 内没有 animations")
    anim = ajs["animations"][0]

    _, ablob, abin = load_glb(args.anim)
    tracks = {}
    for ch in anim["channels"]:
        node = ajs["nodes"][ch["target"]["node"]]
        path = ch["target"]["path"]
        smp = anim["samplers"][ch["sampler"]]
        times = accessor(ajs, ablob, abin, smp["input"]).ravel()
        values = accessor(ajs, ablob, abin, smp["output"])
        tracks[(node.get("name"), path)] = (times, values)

    names = [n for n, p in tracks if p == "rotation"]
    if not names:
        raise SystemExit("动画里没有 rotation 通道")

    # 体检
    worst = []
    for nm in names:
        if nm not in bind:
            continue
        q0 = tracks[(nm, "rotation")][1][0]
        qb = bind[nm][1]
        dot = float(abs(np.dot(qnorm(q0), qb)))
        ang = float(np.degrees(2 * np.arccos(np.clip(dot, -1.0, 1.0))))
        t0 = tracks.get((nm, "translation"), (None, np.zeros((1, 3))))[1][0]
        terr = float(np.linalg.norm(t0 - bind[nm][0]))
        worst.append((ang, terr, nm))
    worst.sort(reverse=True)
    print(f"[empr] 骨骼 {len(names)} 条，绑定父级节点 {len(bind)} 个")
    print(f"[empr] 首帧旋转与 bind 偏差 >30° 的骨骼：{sum(1 for w in worst if w[0] > 30)} 条")
    for ang, terr, nm in worst[:5]:
        print(f"        {nm:<26} 旋转偏差 {ang:6.1f}°  平移偏差 {terr:7.2f}")
    if args.report or not args.out:
        mis = [w for w in worst if w[0] > 30 or w[1] > 5]
        print(f"[empr] 需要重基的骨骼（旋转>30° 或 平移>5）：{len(mis)} 条")
        return 0

    # 生成修正动画：仅输出 position / rotation 通道
    buf = bytearray()
    views, accs, smps, chans = [], [], [], []

    def add_view(data, target=None):
        off = len(buf)
        buf.extend(data)
        while len(buf) % 4:
            buf.append(0)
        v = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
        if target:
            v["target"] = target
        views.append(v)
        return len(views) - 1

    def add_acc(arr, typ, ctype, target=None):
        arr = np.ascontiguousarray(arr)
        vidx = add_view(arr.tobytes(), target)
        accs.append({
            "bufferView": vidx,
            "componentType": ctype,
            "count": int(arr.shape[0]) if arr.ndim > 1 else int(arr.size),
            "type": typ,
            "min": [float(x) for x in np.min(arr, axis=0)] if typ != "SCALAR" else [float(arr.min())],
            "max": [float(x) for x in np.max(arr, axis=0)] if typ != "SCALAR" else [float(arr.max())],
        })
        return len(accs) - 1

    fixed_rot = fixed_pos = skipped = 0
    nodes_out = []
    for nm, path in list(tracks):
        times, values = tracks[(nm, path)]
        if nm not in bind:
            skipped += 1
            continue
        Tb, Rb = bind[nm]
        if path == "rotation":
            q0i = qconj(qnorm(values[0]))
            deltas = qmul(np.broadcast_to(q0i, values.shape), qnorm(values))
            outv = qnorm(qmul(np.broadcast_to(Rb, values.shape), deltas))
            ctype = 5126
            fixed_rot += 1
        elif path == "translation":
            outv = values - values[0] + Tb
            ctype = 5126
            fixed_pos += 1
        else:
            skipped += 1
            continue
        ti = add_acc(times.astype(np.float32), "SCALAR", 5126)
        vi = add_acc(outv.astype(np.float32), "VEC4" if path == "rotation" else "VEC3", ctype)
        smps.append({"input": ti, "output": vi, "interpolation": "LINEAR"})
        chans.append({"sampler": len(smps) - 1, "target": {"node": len(nodes_out), "path": path}})
        nodes_out.append(nm)

    out_js = {
        "asset": {"version": "2.0", "generator": "empr-animfix"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes_out)))}],
        "nodes": [{"name": nm} for nm in nodes_out],
        "animations": [{"name": anim.get("name", "clip") + "_empr", "channels": chans, "samplers": smps}],
        "bufferViews": views,
        "accessors": accs,
        "buffers": [{"byteLength": len(buf)}],
    }
    blob = build_glb(out_js, bytes(buf))
    with open(args.out, "wb") as fh:
        fh.write(blob)
    print(f"[empr] 重基完成：rotation {fixed_rot} 条 / translation {fixed_pos} 条 / 跳过 {skipped} 条")
    print(f"[empr] 输出 {args.out} ({len(blob)} 字节)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
