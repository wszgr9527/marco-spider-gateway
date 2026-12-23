#!/usr/bin/env python3
"""Structural verification of the produced docker-archive tarballs."""
import hashlib
import io
import json
import os
import sys
import tarfile

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def verify(path: str) -> None:
    with tarfile.open(path, "r") as tf:
        names = tf.getnames()
        manifest = json.loads(tf.extractfile("manifest.json").read())
        entry = manifest[0]
        cfg = json.loads(tf.extractfile(entry["Config"]).read())
        diff_ids = cfg["rootfs"]["diff_ids"]
        layers = entry["Layers"]
        assert len(diff_ids) == len(layers), (len(diff_ids), len(layers))
        for lid, d in zip(layers, diff_ids):
            data = tf.extractfile(lid).read()
            assert "sha256:" + sha(data) == d, f"diff_id mismatch {lid}"
        # app layer content
        app_tar = tf.extractfile(layers[-1]).read()
        with tarfile.open(fileobj=io.BytesIO(app_tar)) as atf:
            members = {m.name: m for m in atf.getmembers()}
            assert "app/spider_gateway_server.py" in members, members
            content = atf.extractfile("app/spider_gateway_server.py").read()
        src = open(os.path.join(ROOT, "spider_gateway_server.py"), "rb").read()
        assert content == src, "server script differs from source"
        non_empty = [h for h in cfg["history"] if not h.get("empty_layer")]
        assert len(non_empty) == len(diff_ids), "history/diff_ids mismatch"
        c = cfg["config"]
        print(f"OK {os.path.basename(path)}")
        print(f"   size        : {os.path.getsize(path) / 1048576:.1f} MB")
        print(f"   tag         : {entry['RepoTags']}")
        print(f"   arch/os     : {cfg.get('architecture')}/{cfg.get('os')}")
        print(f"   image id    : sha256:{sha(json.dumps(cfg, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))}")
        print(f"   layers      : {len(layers)} (diff_ids verified)")
        print(f"   workdir     : {c.get('WorkingDir')}")
        print(f"   cmd         : {c.get('Cmd')}")
        print(f"   exposed     : {list(c.get('ExposedPorts', {}))}")
        print(f"   gateway env : {[e for e in c.get('Env', []) if e.startswith('MARCO_')]}")
        print(f"   app file    : {len(content)} bytes, mode={oct(members['app/spider_gateway_server.py'].mode)}")


if __name__ == "__main__":
    targets = sys.argv[1:] or [os.path.join(DIST, f) for f in sorted(os.listdir(DIST)) if f.endswith(".tar")]
    for t in targets:
        verify(t)
