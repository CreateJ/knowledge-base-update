# 专区程序云服务器部署指南（调试模式）

目标：把 `zone_program/` 部署到一台**公网可访问**的 Linux 服务器，
企微后台的请求会转发到这台机器上的 `server.py`。

## 1. 服务器要求

- Linux x86_64（SDK 的 `.so` 是 ELF x86-64，ARM/ macOS 都不能直接跑）
- Python 3.12（`wwspecapisdk.py312.so` 是 cp312 编译的；若服务器是 py3.6 用 `wwspecapisdk.so`）
- 公网 IP，防火墙放行程序端口（默认 8080，可改 `SPEC_PORT`）
- 能访问外网（pip 安装依赖）

## 2. 部署步骤

```bash
# 上传 zone_program/ 目录到服务器，比如 /opt/zone_program
cd /opt/zone_program

# 安装依赖
pip3 install pycryptodome

# 确认 SDK 文件名：python3.12 环境下必须叫 wwspecapisdk.so
# （把 wwspecapisdk.py312.so 改名；删掉 py3.6 版本的 wwspecapisdk.so，避免被错误加载）
mv wwspecapisdk.py312.so wwspecapisdk.so   # 若服务器是 py3.12
# 若同目录已有 py3.6 的 wwspecapisdk.so，先备份移走

# 启动（前台测试）
SPEC_PORT=8080 python3 server.py

# 后台常驻（推荐 systemd 或 nohup）
nohup env SPEC_PORT=8080 python3 server.py > zone.log 2>&1 &
```

验证：本机 `curl http://127.0.0.1:8080/` 应返回 `{"status":"ok"}`；
外网 `curl http://<服务器公网IP>:8080/` 也要通（不通就是安全组/防火墙问题）。

## 3. 管理端配置（调试模式）

1. 「数据与智能专区 → 程序 → 调试」页面：
   - **获取调试凭证**（3 天有效，推送到企微）
   - **设置接收事件服务器** = `http://<服务器公网IP>:<端口>/`
2. 「安全与管理 → 管理工具 → 数据与智能专区 → 通过应用使用」：确认你的自建应用能用该程序
3. 开启调试模式（两步都要成功才生效）：
   - 应用侧调「开启专区调试模式」API
   - 程序侧用调试凭证调 SDK 的 `spec_open_debug_mode`
4. 之后应用调 `sync_call_program`，请求就到你这台服务器了

## 4. 应用侧（本仓库 app/）

`.env` 已配好 `KB_PROGRAM_ID` / `KB_ABILITY_ID`，前端「快速同步」直接用。

## 5. 排错

- 请求到不了：查安全组、`SPEC_PORT`、server.py 日志（stderr 有 `[zone]` 前缀）
- 验签失败：确认用的是 py312 的 `.so`、服务器时区无关、请求必须走 `sync_call_program`（不能 curl 模拟）
- SDK 方法报错：对照 `strings wwspecapisdk.so | grep knowledge_base` 核对方法名
