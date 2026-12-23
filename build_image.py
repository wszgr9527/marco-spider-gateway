#!/usr/bin/env python3
"""Build a `docker load`-compatible image archive for the Marco Spider Gateway
without a local Docker daemon.

It pulls the official `python:3.12-alpine` base image layers straight from a
registry mirror, appends one layer with `spider_gateway_server.py` (exactly what
gateway/Dockerfile does), and writes a docker-archive tar.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import ssl
import sys
import tarfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
REGISTRY = os.environ.get("REGISTRY_MIRROR", "https://dockerproxy.net").rstrip("/")
REPO = "library/python"
TAG = "3.12-alpine"
CACHE = os.path.join(ROOT, "build_cache")
DIST = os.path.join(ROOT, "marco-spider-gateway", "dist")
SRC_DIR = ROOT
SERVER_SRC = os.path.join(SRC_DIR, "spider_gateway_server.py")

CTX = ssl.create_default_context()
UA = "marco-image-builder/1.0"

ACCEPT_INDEX = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
])
ACCEPT_MANIFEST = ", ".join([
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


def http_get(url: str, headers: dict | None = None, retries: int = 5, timeout: int = 60) -> bytes:
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            print(f"  retry {attempt + 1}/{retries}: {url[:90]} -> {exc}", flush=True)
            time.sleep(2 + attempt * 2)
    raise RuntimeError(f"GET failed: {url}: {last}")


def download_blob(digest: str, size: int) -> bytes:
    os.makedirs(os.path.join(CACHE, "blobs"), exist_ok=True)
    path = os.path.join(CACHE, "blobs", digest.replace(":", "_"))
    if os.path.isfile(path) and os.path.getsize(path) == size:
        with open(path, "rb") as fh:
            return fh.read()
    url = f"{REGISTRY}/v2/{REPO}/blobs/{digest}"
    last = None
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=180, context=CTX) as resp, open(path + ".part", "wb") as out:
                done = 0
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
            got = os.path.getsize(path + ".part")
            if got != size:
                raise IOError(f"size mismatch {got} != {size}")
            os.replace(path + ".part", path)
            return open(path, "rb").read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            print(f"  blob retry {attempt + 1}/5: {digest[:20]} -> {exc}", flush=True)
            time.sleep(2 + attempt * 2)
    raise RuntimeError(f"blob failed: {digest}: {last}")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_arch(arch: str) -> dict:
    """Return manifest + config + uncompressed layers for one architecture."""
    index = json.loads(http_get(f"{REGISTRY}/v2/{REPO}/manifests/{TAG}", {"Accept": ACCEPT_INDEX}))
    target = None
    for m in index.get("manifests", []):
        plat = m.get("platform", {})
        if plat.get("os") == "linux" and plat.get("architecture") == arch:
            target = m
            break
    if target is None:
        raise RuntimeError(f"architecture {arch} not found in index")
    manifest = json.loads(http_get(
        f"{REGISTRY}/v2/{REPO}/manifests/{target['digest']}", {"Accept": ACCEPT_MANIFEST}))
    cfg = json.loads(download_blob(manifest["config"]["digest"], manifest["config"]["size"]))
    layers = []
    for i, layer in enumerate(manifest["layers"]):
        print(f"  [{arch}] downloading layer {i + 1}/{len(manifest['layers'])} "
              f"{layer['digest'][:19]} ({layer['size'] / 1048576:.1f} MB)", flush=True)
        blob = download_blob(layer["digest"], layer["size"])
        raw = blob
        if layer["mediaType"].endswith("gzip") or blob[:2] == b"\x1f\x8b":
            raw = gzip.decompress(blob)
        diff_id = "sha256:" + sha256(raw)
        layers.append({"diff_id": diff_id, "tar": raw, "mediaType": layer["mediaType"]})
    return {"manifest": manifest, "config": cfg, "layers": layers}


def build_app_layer() -> tuple[bytes, str]:
    """Create the single COPY layer matching gateway/Dockerfile."""
    with open(SERVER_SRC, "rb") as fh:
        code = fh.read()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tf:
        def add_dir(name: str) -> None:
            ti = tarfile.TarInfo(name)
            ti.type = tarfile.DIRTYPE
            ti.mode = 0o755
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = 0
            tf.addfile(ti)

        def add_file(name: str, data: bytes, mode: int) -> None:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            ti.mode = mode
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = 0
            tf.addfile(ti, io.BytesIO(data))

        add_dir("app")
        add_file("app/spider_gateway_server.py", code, 0o755)
        add_dir("config")
    raw = buf.getvalue()
    return raw, "sha256:" + sha256(raw)


def make_archive(arch: str, out_path: str, tag: str) -> dict:
    print(f"[build] fetching base python:{TAG} ({arch}) from {REGISTRY}", flush=True)
    base = fetch_arch(arch)
    base_cfg = base["config"]
    app_layer, app_diff_id = build_app_layer()

    created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    cfg = json.loads(json.dumps(base_cfg))
    c = cfg["config"]
    env = list(c.get("Env") or [])
    for item in [
        "MARCO_GATEWAY_HOST=0.0.0.0",
        "MARCO_GATEWAY_PORT=9981",
        "MARCO_GATEWAY_NAME=Marco Docker Gateway",
    ]:
        key = item.split("=", 1)[0] + "="
        env = [e for e in env if not e.startswith(key)]
        env.append(item)
    c["Env"] = env
    c["WorkingDir"] = "/app"
    c["ExposedPorts"] = {"9981/tcp": {}, "41978/udp": {}}
    c["Cmd"] = ["python3", "/app/spider_gateway_server.py"]
    c["Labels"] = {
        **(c.get("Labels") or {}),
        "org.opencontainers.image.title": "marco-spider-gateway",
        "org.opencontainers.image.description": "Marco Movie self-hosted BYO Spider Gateway (marco-spider-gateway-v1)",
        "org.opencontainers.image.source": "https://github.com/Pilipala9919/MarcoMovie",
        "org.opencontainers.image.version": "1.0",
    }
    cfg["created"] = created
    cfg["rootfs"] = {
        "type": "os",
        "diff_ids": [l["diff_id"] for l in base["layers"]] + [app_diff_id],
    }
    history = list(cfg.get("history") or [])
    history.extend([
        {"created": created, "created_by": "WORKDIR /app", "empty_layer": True},
        {"created": created, "created_by": "COPY spider_gateway_server.py /app/spider_gateway_server.py", "comment": "gateway/Dockerfile"},
        {"created": created, "created_by": "ENV MARCO_GATEWAY_HOST=0.0.0.0 MARCO_GATEWAY_PORT=9981 MARCO_GATEWAY_NAME=\"Marco Docker Gateway\"", "empty_layer": True},
        {"created": created, "created_by": "EXPOSE 9981/tcp 41978/udp", "empty_layer": True},
        {"created": created, "created_by": "CMD [\"python3\" \"/app/spider_gateway_server.py\"]", "empty_layer": True},
    ])
    cfg["history"] = history

    cfg_bytes = json.dumps(cfg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cfg_sha = sha256(cfg_bytes)
    image_id = "sha256:" + cfg_sha

    layers = base["layers"] + [{"diff_id": app_diff_id, "tar": app_layer}]
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".part"
    with tarfile.open(tmp, "w") as tf:
        def add_bytes(name: str, data: bytes) -> None:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            ti.mode = 0o644
            ti.uid = ti.gid = 0
            ti.mtime = int(time.time())
            tf.addfile(ti, io.BytesIO(data))

        add_bytes(f"{cfg_sha}.json", cfg_bytes)
        layer_paths = []
        for i, layer in enumerate(layers):
            lid = layer["diff_id"].split(":", 1)[1]
            lpath = f"{lid}/layer.tar"
            ti = tarfile.TarInfo(lpath)
            ti.size = len(layer["tar"])
            ti.mode = 0o644
            ti.uid = ti.gid = 0
            ti.mtime = int(time.time())
            tf.addfile(ti, io.BytesIO(layer["tar"]))
            add_bytes(f"{lid}/VERSION", b"1.0")
            add_bytes(f"{lid}/json", json.dumps({
                "id": lid,
                "created": created,
                "architecture": cfg.get("architecture", arch),
                "os": cfg.get("os", "linux"),
            }).encode("utf-8"))
            layer_paths.append(lpath)

        manifest = [{
            "Config": f"{cfg_sha}.json",
            "RepoTags": [tag],
            "Layers": layer_paths,
        }]
        add_bytes("manifest.json", json.dumps(manifest, separators=(",", ":")).encode("utf-8"))
        add_bytes("repositories", json.dumps({tag.rsplit(":", 1)[0]: {tag.rsplit(":", 1)[1]: layers[-1]["diff_id"].split(":", 1)[1]}}).encode("utf-8"))
    os.replace(tmp, out_path)
    return {
        "arch": arch,
        "tag": tag,
        "path": out_path,
        "size": os.path.getsize(out_path),
        "image_id": image_id,
        "layers": [l["diff_id"] for l in layers],
    }


def main() -> None:
    archs = sys.argv[1:] or ["amd64", "arm64"]
    results = []
    for arch in archs:
        tag = "marco-spider-gateway:latest" if arch == "amd64" else f"marco-spider-gateway:latest-{arch}"
        out = os.path.join(DIST, f"marco-spider-gateway-{arch}.tar")
        info = make_archive(arch, out, tag)
        results.append(info)
        print(f"[ok] {arch}: {out} ({info['size'] / 1048576:.1f} MB) image={info['image_id']}", flush=True)
    with open(os.path.join(DIST, "build-info.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
