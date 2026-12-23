# 在飞牛 fnOS 上部署 Marco 蜘蛛网关

适用镜像：`dist/marco-spider-gateway-amd64.tar`（飞牛主流 x86_64 设备）；ARM 版飞牛用 `dist/marco-spider-gateway-arm64.tar`。
下面假设存储空间 1 的第一个用户目录为 `/vol1/1000`，部署目录为 `/vol1/1000/docker/marco-spider-gateway`（按你的实际路径替换）。

## 0. 确认设备架构

SSH 登录后执行 `uname -m`：`x86_64` → 用 amd64 包；`aarch64` → 用 arm64 包。

## 1. 准备目录并上传镜像包

在飞牛网页端「文件管理」进入 `存储空间1/docker`，新建文件夹 `marco-spider-gateway`；
把 `marco-spider-gateway-amd64.tar`、`routes.json`（由 `routes.example.json` 改名并修改）上传进去。
也可以用 SMB 共享从电脑拷入，效果相同。

## 2. 开启 SSH 并登录

飞牛网页端：设置 → 系统设置（或「终端与 SSH」）→ 打开 SSH 开关，端口默认 22。
电脑上用终端登录：`ssh 你的飞牛用户名@飞牛IP`，登录后 `sudo -i` 切到 root。

## 3. 导入镜像

```bash
cd /vol1/1000/docker/marco-spider-gateway
docker load -i marco-spider-gateway-amd64.tar
# 输出 Loaded image: marco-spider-gateway:latest
docker images | grep marco-spider-gateway
```

## 4. 生成 token 并写好路由文件

```bash
TOKEN=$(openssl rand -hex 24); echo "你的 token: $TOKEN"
```

编辑 `routes.json`（可用 `nano routes.json` 或网页端文本编辑器）：

```json
{
  "routes": {
    "csp_demoso": { "t4Url": "http://192.168.1.10:8080/t4" }
  }
}
```

键是站点 `api`（不区分大小写），值是 T4 兼容上游地址；`"*"` 可做兜底路由。**该文件必须先存在**，否则 Docker 会把挂载点建成目录。

## 5. 启动（二选一）

### 方式 A：飞牛 Docker 界面（推荐）

1. 网页端打开「Docker」→「Compose」→ 右上角「新增项目」。
2. 项目名称填 `marco-spider-gateway`，路径选择 `/vol1/1000/docker/marco-spider-gateway`。
3. 把 `docker-compose.fnos.yml` 的内容粘贴进去，把 `MARCO_GATEWAY_TOKEN` 换成第 4 步生成的 token。
4. 勾选「创建后立即启动」→ 确定。

### 方式 B：SSH 命令行

```bash
cd /vol1/1000/docker/marco-spider-gateway
cp /你的路径/docker-compose.fnos.yml docker-compose.yml   # 已改好 token 的版本
docker compose up -d
docker logs marco-spider-gateway     # 应看到 Listening on 0.0.0.0:9981 与 token
```

> 飞牛 Docker 界面和命令行用的是同一个 Docker 引擎，两种方式建的容器是同一个，不要同时用两种方式重复创建。

## 6. 验证

```bash
curl -H "Authorization: Bearer 你的token" http://127.0.0.1:9981/marco-gateway/v1/health
# {"ok": true, "protocol": "marco-spider-gateway-v1", "deviceName": "飞牛蜘蛛网关", "engine": "self-hosted-python", "supportsNativeSo": false, "routeCount": 1}
```

再在局域网电脑/手机上访问 `http://飞牛IP:9981/marco-gateway/v1/health`（带同一 header），能通即外部可达。
Marco Movie 客户端里添加蜘蛛网关：地址 `http://飞牛IP:9981` + token；同一局域网内客户端应能自动发现（`marco-spider-gateway-v1`）。

## 7. 为什么用 host 网络

`41978/udp` 是局域网发现：客户端广播探测包，Docker 的 `-p` 端口映射只转发单播，广播进不了容器。`network_mode: host` 让容器直接占用飞牛主机端口，发现功能才正常。
若你想用端口映射（`ports: ["9981:9981/tcp","41978:41978/udp"]`，需删掉 `network_mode`），网关仍可正常工作，只是客户端要手动填写地址和 token。

## 8. 常用维护

| 操作 | 命令 / 位置 |
| --- | --- |
| 看日志 | `docker logs -f marco-spider-gateway` |
| 改路由 | 改 `routes.json` 后 `docker restart marco-spider-gateway`（文件只读挂载，改宿主机文件即可） |
| 改 token / 端口 | 改 compose 里的环境变量后 `docker compose up -d`；改端口后客户端地址端口同步改 |
| 更新镜像 | 重新上传新 tar → `docker load -i 新包` → `docker compose up -d --force-recreate` |
| 停止 / 删除 | `docker compose down`（在项目目录执行），或在飞牛 Docker 界面操作 |
| 备份 | 只需备份 `routes.json` 与 token |

## 9. 常见问题

- **`exec format error`**：镜像架构与飞牛设备不符，换另一个架构的 tar。
- **启动即退出 / 挂载报错**：`routes.json` 不存在被 Docker 创建成目录了，删掉该目录、新建同名文件后重启。
- **外部访问不了**：飞牛若开了防火墙，放行 `9981/tcp` 和 `41978/udp`；确认 compose 用的是 host 网络或已映射端口。
- **安全**：`9981` 只应在局域网使用，不要直接端口转发到公网；确需外网访问请套 HTTPS 反向代理并保留强 token。日志里会打印 token，截图/求助时注意打码。
