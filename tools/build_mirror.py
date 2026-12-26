#!/usr/bin/env python3
"""把 Release 单容器 GLB 切成固定大小的分片，供 AtomGit Release 镜像 + 前端跨域桥使用。

用法:
  python3 tools/build_mirror.py --src usmap-glb.bin --out-dir mirror_out \
      --index atomgit.json --repo aztcd/motion --tag empr --chunk-mb 200

产物:
  mirror_out/<prefix>.part000 ...   分片文件（顺序拼接即为原容器）
  <index>                           前端索引（chunks: name/off/size，total，base）
"""
import argparse
import hashlib
import json
import os
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--index", required=True)
    ap.add_argument("--repo", default="aztcd/motion")
    ap.add_argument("--tag", default="empr")
    ap.add_argument("--chunk-mb", type=int, default=200)
    ap.add_argument("--prefix", default="usmap-glb")
    ap.add_argument("--sha256", action="store_true", help="顺带计算整容器与分片 sha256")
    a = ap.parse_args()

    total = os.path.getsize(a.src)
    chunk = a.chunk_mb * 1024 * 1024
    os.makedirs(a.out_dir, exist_ok=True)

    base = "https://atomgit.com/%s/releases/download/%s/" % (a.repo, a.tag)
    chunks = []
    full = hashlib.sha256() if a.sha256 else None
    with open(a.src, "rb") as fh:
        off = 0
        i = 0
        while off < total:
            n = min(chunk, total - off)
            name = "%s.part%03d" % (a.prefix, i)
            dst = os.path.join(a.out_dir, name)
            h = hashlib.sha256()
            with open(dst, "wb") as out:
                left = n
                while left:
                    b = fh.read(min(4 << 20, left))
                    if not b:
                        raise RuntimeError("源文件提前结束于 %d" % off)
                    out.write(b)
                    if a.sha256:
                        h.update(b); full.update(b)
                    left -= len(b)
            entry = {"name": name, "off": off, "size": n}
            if a.sha256:
                entry["sha256"] = h.hexdigest()
            chunks.append(entry)
            print("[chunk] %-22s off=%11d size=%10d" % (name, off, n))
            off += n
            i += 1

    idx = {
        "v": 1,
        "repo": a.repo,
        "tag": a.tag,
        "base": base,
        "total": total,
        "chunk_mb": a.chunk_mb,
        "chunks": chunks,
    }
    if a.sha256:
        idx["sha256"] = full.hexdigest()
    with open(a.index, "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, separators=(",", ":"))
    print("[ok] %d 分片, total=%d, index=%s" % (len(chunks), total, a.index))
    return 0


if __name__ == "__main__":
    sys.exit(main())
