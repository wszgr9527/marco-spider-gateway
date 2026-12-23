# Marco Spider Gateway 镜像（自托管蜘蛛网关）

来源：<https://github.com/Pilipala9919/MarcoMovie> 的 `gateway/` 目录，协议 `marco-spider-gateway-v1`。
纯 Python 标准库实现，无第三方依赖；把未适配的 TVBox `csp_*` 蜘蛛（T4 后端）桥接给 Marco Movie 客户端。

## 目录内容

| 文件 | 说明 |
| --- | --- |
| `dist/marco-spider-gateway-amd64.tar` | x86_64 镜像包（`marco-spider-gateway:latest`，49 MB） |
| `dist/marco-spider-gateway-arm64.tar` | ARM64 镜像包（`marco-spider-gateway:latest-arm64`，53 MB） |
| `Dockerfile` / `docker-compose.yml` | 仓库原始构建文件（compose 仅补了 `image:` 一行） |
| `spider_gateway_server.py` | 网关服务源码（与仓库一致） |
| `test_spider_gateway_server.py` | 单元测试（本地运行 2 项全部通过） |
| `routes.example.json` | 路由配置样例，复制为 `routes.json` 后修改 |
| `build.sh` | 有 Docker 守护进程时的一键重建脚本 |
| `DEPLOY_FNOS.md` / `docker-compose.fnos.yml` | 飞牛 fnOS 部署教程与飞牛版 compose（host 网络，支持局域网自动发现） |

## 一、导入镜像

```bash
# x86_64 / 常见 NAS、软路由、PC
docker load -i dist/marco-spider-gateway-amd64.tar

# ARM64 / 树莓派、ARM 服务器等
docker load -i dist/marco-spider-gateway-arm64.tar
docker tag marco-spider-gateway:latest-arm64 marco-spider-gateway:latest
```

> 若导入时报 `archive/tar: invalid tar header`，说明文件在传输中损坏，请核对 `dist/build-info.json` 里的镜像 ID 后重新拷贝。

## 二、配置路由

```bash
cp routes.example.json routes.json
```

`routes.json` 结构：键为站点 `api`（如 `csp_DemoSo`，匹配时不区分大小写），值为 T4 兼容上游地址；键 `"*"` 可作为兜底路由。

```json
{
  "routes": {
    "csp_demoso": { "t4Url": "http://192.168.1.10:8080/t4" }
  }
}
```

## 三、启动

```bash
# 先生成一个强随机 token
TOKEN=$(python3 -c "import secrets;print(secrets.token_hex(24))")

docker run -d --name marco-spider-gateway --restart unless-stopped \
  -p 9981:9981/tcp -p 41978:41978/udp \
  -e MARCO_GATEWAY_TOKEN="$TOKEN" \
  -e MARCO_GATEWAY_NAME="家庭 NAS 蜘蛛网关" \
  -e MARCO_GATEWAY_ROUTES=/config/routes.json \
  -v "$PWD/routes.json:/config/routes.json:ro" \
  marco-spider-gateway:latest
```

或使用 compose（先把 `docker-compose.yml` 里的 `MARCO_GATEWAY_TOKEN` 改成自己的随机串）：

```bash
docker compose up -d
```

## 四、验证

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:9981/marco-gateway/v1/health
# => {"ok": true, "protocol": "marco-spider-gateway-v1", "deviceName": "...", "engine": "self-hosted-python", "supportsNativeSo": false, "routeCount": 1}

docker logs marco-spider-gateway   # 启动时会打印监听地址与 Bearer Token
```

## 五、说明

- 端口：`9981/tcp` HTTP（健康检查 + `/marco-gateway/v1/invoke`），`41978/udp` 局域网发现（只应答 `MARCO_SPIDER_GATEWAY_PROBE_V1` 探测，不泄露 token）。
- 环境变量：`MARCO_GATEWAY_HOST`(默认 `0.0.0.0`)、`MARCO_GATEWAY_PORT`(默认 `9981`)、`MARCO_GATEWAY_NAME`(默认 `Marco Docker Gateway`)、`MARCO_GATEWAY_TOKEN`(不设则每次启动随机生成并打印到日志)、`MARCO_GATEWAY_ROUTES`(路由文件路径)、`MARCO_GATEWAY_SUPPORTS_SO`(默认 `false`)。
- 安全：所有 HTTP 接口都要求 `Authorization: Bearer <token>`；只代理 CMS JSON 元数据，视频流由客户端直连播放。
- 镜像内容：基于官方 `python:3.12-alpine`（`linux/amd64`、`linux/arm64`），仅追加 `/app/spider_gateway_server.py`（0755）与空 `/config` 目录，`WORKDIR /app`，`CMD ["python3","/app/spider_gateway_server.py"]`，暴露 `9981/tcp`、`41978/udp`，与 `Dockerfile` 等价。

### 构建方式备注

本机 Docker Desktop 的 WSL2 引擎被安全策略拦截（`wsl.exe` 被禁止执行，后端报 `exit status 5`），无法调用 `docker build`。因此镜像由 `build_image.py` 通过 Registry API 从镜像源拉取官方 `python:3.12-alpine` 各层，按 `Dockerfile` 同样的 COPY/ENV/EXPOSE/CMD 语义追加应用层后打包成标准 docker-archive（`docker load` 可直接导入）；`verify_image.py` 已逐层校验 diff_id、配置与文件内容。在有可用 Docker 守护进程的机器上，直接 `./build.sh` 或 `docker compose up -d --build` 即可原样重建。

## 许可证与署名

- `spider_gateway_server.py`、`Dockerfile`、`docker-compose.yml`、`test_spider_gateway_server.py` 来自 [Pilipala9919/MarcoMovie](https://github.com/Pilipala9919/MarcoMovie) 的 `gateway/` 目录，原创代码、文档和品牌素材按 **GNU GPL v3（GPL-3.0-only）** 发布，全文见 `LICENSE`。本仓库仅为构建与部署封装，未修改网关源码。
- 镜像基础系统为官方 `python:3.12-alpine`，遵循 Python PSF License 与 Alpine 各组件的各自许可。
- 本仓库为第三方构建产物，与 Marco Movie 作者无隶属关系；如原作者有异议可随时下架。
