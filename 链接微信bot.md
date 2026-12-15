# 链接微信 Bot 开发参考文档

> 基于 iLink（智联）协议实现「微信扫码连接 Bot → 长轮询收消息 → 回声回复」的完整 Demo。
> 技术栈：**HTML + JS + CSS + Python 3.12 + FastAPI（uvicorn 驱动）**。
>
> 本文记录：协议要点、联通流程、代码结构、会话保持(含重启服务仍保持)方案、踩过的坑。供下次开发/复刻时直接参考。

---

## 1. 总体架构

```
┌────────────┐  axios/fetch  ┌──────────────┐   HTTPS  ┌─────────────────┐
│  浏览器页面   │ ◄──────────► │ FastAPI API  │ ◄──────► │  iLink 微信服务器   │
│ index.html  │   /api/*     │   app.py     │  /ilink/ │  ilinkai.weixin  │
└────────────┘               └──────┬───────┘    bot/*  │  .qq.com         │
                                    │                   └─────────────────┘
                          ┌─────────▼─────────┐
                          │    BotService     │  ← 状态机 + 后台线程
                          │   bot_service.py  │     · 扫码状态轮询线程
                          │                   │     · 消息长轮询线程（echo）
                          └────────────────────────────────────────┘
                                   │  落盘凭证，进程重启免扫码
                                   ▼
                          ilink_session.json
```

核心思路：**扫码拿 `bot_token` → 长轮询收发消息**。全程出站请求，**无需公网 IP / Webhook / 内网穿透**。

---

## 2. iLink 协议要点（必读）

### 2.1 基座地址与端点

- 基座：`https://ilinkai.weixin.qq.com`（**登录后的 baseurl 以返回值 `baseurl` 为准**）
- 接口前缀：`/ilink/bot/`

| 端点 | 方法 | 用途 | 服务端挂起 |
| :--- | :--- | :--- | :--- |
| `get_bot_qrcode?bot_type=3` | GET | 获取登录二维码 | 无 |
| `get_qrcode_status?qrcode=<key>` | GET | 轮询扫码状态 | ~35s |
| `getupdates` | POST | 长轮询收消息 | ~35s |
| `sendmessage` | POST | 发送文本 | ~15s |

> ⚠️ `get_qrcode_status` 同样是长轮询接口，会挂起约 35s——不能放在 HTTP 请求里同步调用，否则占用 FastAPI 工作线程。

### 2.2 通用请求头（所有业务请求必带）

```
Content-Type: application/json
AuthorizationType: ilink_bot_token
Authorization: Bearer <bot_token>       # 未登录时可不带
X-WECHAT-UIN: base64(str(uint32))       # 每次请求重新随机生成，防重放
```

### 2.3 通用请求体

```json
{ "base_info": { "channel_version": "2.0.0" } }
```

> 版本号文档给 `2.0.0`，部分实战示例用 `1.0.2`。提取为常量 `CHANNEL_VERSION`，不兼容时一行可改。

### 2.4 扫码登录状态机

```
wait ──(用户扫码)──► scaned ──(手机确认)──► confirmed（返回 bot_token）
                                 │
                       (二维码过期) ► expired（需重新取码）
```

确认成功后响应关键字段：

```json
{
  "bot_token":  "….",        // Bearer 凭据，后续所有请求的 Authorization
  "baseurl":    "https://...", // 后续请求一律用这个 baseurl
  "ilink_bot_id":  "…",
  "ilink_user_id": "…"
}
```

### 2.5 长轮询收消息

请求体：

```json
{ "get_updates_buf": "<上次响应的游标，首次为空串>", "base_info": {"channel_version": "2.0.0"} }
```

响应：

```json
{
  "ret": 0,
  "get_updates_buf": "<新游标>",
  "msgs": [
    {
      "message_type": 1,          // 2 = Bot 自己发的消息（必须跳过）
      "from_user_id": "wx_xxx",
      "context_token": "ctx_xxx", // 回复时必须原样回传
      "client_id": "…",
      "item_list": [ { "type": 1, "text_item": { "text": "你好" } } ]
    }
  ]
}
```

### 2.6 发送文本（回显）

```json
{
  "msg": {
    "from_user_id": "",
    "to_user_id": "<入站 from_user_id>",
    "client_id": "<唯一ID，建议带自己前缀>",
    "message_type": 2,          // Bot 发送
    "message_state": 2,         // FINISH
    "context_token": "<入站 context_token，原样回传>",
    "item_list": [ { "type": 1, "text_item": { "text": "回显内容" } } ]
  },
  "base_info": { "channel_version": "2.0.0" }
}
```

### 2.7 错误码

| 错误码 | 含义 | 处理 |
| :--- | :--- | :--- |
| `ret: 0` | 成功 | — |
| `ret/errcode: -14` | **会话过期** | 清 token → 提示重新扫码 |
| `-2` | 参数错误 | 检查请求体 |
| HTTP 4xx / 5xx | 请求/认证错误 | 检查 token / 指数退避重试 |

### 2.8 协议能力边界

- ❌ 不能主动推送——必须用户先发消息触发
- ❌ 不能发引用消息（`ref_msg` 只读）
- ⏳ 媒体需 AES-128-ECB 加解密（本 demo 未实现）
- ⏱ 会话有有效期，过期后必须重新扫码（本地无法绕过）

---

## 3. 联通 Bot 完整流程（时序）

```
【 登录 】
前端 POST /api/qrcode
   → ilink_client.get_qrcode()           取二维码（key + 内容）
   → BotService 置 waiting，启动「扫码状态轮询」后台线程
前端把 qr_content 渲染成二维码 → 用户微信扫码 → 手机确认
后台线程 get_qrcode_status：wait → scaned → confirmed(token)
轮询线程拿到 bot_token → 置 connected → 写盘 ilink_session.json → 启动消息循环线程

【 消息 】
微信用户发消息 → 消息循环线程 getupdates() 长轮询拉回
  → 跳过 message_type==2 / 自己 client_id 前缀的消息（防自我循环）
  → 提取文本 → send_text 原样回传（echo）
  → 写入日志队列，前端轮询 /api/messages 展示
```

---

## 4. 代码结构

```
│
├── app.py              FastAPI 入口：静态页面 + HTTP API
├── ilink_client.py     协议封装（无状态、不碰业务）
├── bot_service.py      状态机 + 线程 + 回声逻辑 + 会话持久化
├── static/
│   ├── index.html      单页：状态徽章 / 二维码 / 消息日志
│   ├── style.css
│   └── app.js          轮询状态与日志，textContent 渲染防 XSS
└── requirements.txt    fastapi / uvicorn / requests / qrcode[pil] / pillow
```

### 4.1 `ilink_client.py`（协议层）

- `ILinkClient(base_url, bot_token)`
- `get_qrcode()` → `(qrcode_key, qr_content)`
- `get_qrcode_status(qrcode_key)` → 原样返回 JSON
- `get_updates(cursor)` → 长轮询返回 dict（超时 `LONG_POLL_TIMEOUT=40`，略大于服务端 35s）
- `send_text(to_user_id, context_token, text)`
- `is_session_expired()`：统一识别 `-14`
- 消息字段提取（多路径兜底）：`extract_text / extract_sender / extract_context_token`
- 防自我循环：`is_from_bot`（`message_type==2`）+ `is_own_echo`（`client_id.startswith("echo-")`）

### 4.2 `bot_service.py`（业务层）

**状态机**

```
IDLE → WAITING → SCANED → CONNECTED
  └── EXPIRED / ERROR（需重新扫码）
```

**线程模型（关键）**

- `_login_thread`：扫码状态轮询线程，`stop` 事件传入 `_login_loop(stop)`
- `_msg_thread`：消息长轮询线程，`_message_loop(stop)`；`ReadTimeout` / 收到消息后都检查 `stop.is_set()` 立即退出
- ⚠️ **每个循环持有 自己独立的 `threading.Event`**：禁止 全局共享一个 Event（会 clear 掉旧循环的停止标志）
- `_start_message_loop()` 有活跃守卫 `_msg_loop_active()`：已有健康循环则**不重复启动**

**回声逻辑**

```python
for msg in msgs:
    if ic.is_from_bot(msg) or ic.is_own_echo(msg): continue   # 双重防自激
    text = ic.extract_text(msg)
    send_text(msg['from_user_id'], msg['context_token'], text)
```

**会话持久化**

- 落盘：扫码确认成功后 `_save_state()` 写 `ilink_session.json`（含 `bot_token / base_url / bot_id / user_id / saved_at`）
- 清除：主动断开 `stop()`、会话过期 `-14`、重新扫码 `start_login()` 开头
- 恢复：`restore()` 读取凭证 → 置 `connected` → 启动消息循环（**不主动验活**，避免启动时发请求骚扰；失效等长轮询报 `-14` 自动转 `expired`）

### 4.3 `app.py`（HTTP API）

| 路由 | 方法 | 说明 |
| :--- | :--- | :--- |
| `/` | GET | 返回静态页 |
| `/api/qrcode` | POST | 重新取码 + 启动扫码轮询（会清掉旧凭证） |
| `/api/qr.png?content=` | GET | `qrcode` 库本地渲染二维码 PNG（避免跨域/防盗链） |
| `/api/status` | GET | 状态快照（phase/connected/loop_alive/restored/bot 信息） |
| `/api/messages` | GET | 最近消息日志 |
| `/api/disconnect` | POST | 停线程 + 清凭证 |

FastAPI 自带交互文档：本地调试可直接访问 `http://127.0.0.1:5000/docs`（原 Flask 版无此页）。

点：**`app.py` 模块加载时调用 `bot_service.restore()`** ——这就是「重启服务免扫码恢复」的入口。

### 4.4 前端三件套

- 页面加载**不主动请求新二维码**（否则刷新会踢掉连接），只轮询 `/api/status`
- 二维码 / 已连接状态切换由 `phase` 驱动；`[hidden]{ display:none !important }` 兜底（因为作者样式 `display:flex` 会压制 UA 的 `hidden` 规则）
- 消息渲染强制 `textContent` / `createElement`，**禁止 innerHTML**（防 XSS）
- 轮询间隔：状态 1.5s，消息 2s；消息区仅在贴近底部时自动滚动

---

## 5. 保持连接状态（重点：重启服务 / 刷新页面都不掉线）

### 5.1 双层持久化

```
第一层：进程内存（BotService 单例）
第二层：ilink_session.json（磁盘，进程存活期外）
```

- **扫码成功后保存** token → 进程挂了也不丢
- **服务重启**：`app.py` 启动即 `restore()` → 读磁盘 → `connected` → 消息循环直接开始跑，**无需重新扫码**
- **页面刷新**：页面只读状态不销毁服务，`/api/status` 拿到的还是 `connected` → 直接展示「已连接」

### 5.2 凭证文件

```
ilink_session.json:
{ "bot_token": "…", "base_url": "…", "bot_id": "…", "user_id": "…", "saved_at": …}
```

**什么 样情况会删除该文件**（即「下次必须重新扫码」）：

| 触发 | 位置 |
| :--- | :--- |
| 用户点「断开连接」 | `stop()` → `_clear_saved_state()` |
| 会话过期（`-14`） | 消息循环两处 Catch 已清 |
| 用户点「重新获取二维码」 | `start_login()` 开头即清 |
| 手动删除文件 | 强制重新扫码 |

### 5.3 有效期问题（协议限制，无法绕过）

- iLink 服务端会对会话超时，恢复后 `getupdates` 若返回 `-14` → 服务自动转 `expired` 并清就磁盘文件
- 前端提示「已过期，请重新获取二维码」，扫码后重新建立
- **进程重启 + 时间窗内 = 免扫码**；会话本身过期 = 只能重扫

---

## 6. 踩过的坑（务必保留）

1. **重复回复（回声两次）**：旧版所有消息循环**共用一个 `threading.Event`**。
   `stop()` 后事件已 set，但线程还阻塞在长轮询里（join(2) 等不到）；新循环 `clear()` 了同一个事件 → 旧线程永远存活 → 两个循环同时收到消息 → 两条回复。
   ✅ 解法：**每个循环独立 Event + 超时/收到消息后主动查停止位 + 启动前检测健康循环即不重复拉起**。
   ⚠️ FastAPI 版同样会犯：**必须单进程运行**（`python app.py`；勿加 `--reload`、勿配多 worker）——每个进程都会 import 一次 `app.py` 并各自执行 `restore()` → 两套消息循环 → 又回到两条回复。

2. **占位文案不消失**：CSS 里 `.qr-placeholder` 用 `display:flex`，优先级高于 UA 的 `[hidden]`，导致 `hidden` 属性无效。✅ 加全局兜底 `[hidden]{ display:none !important }`。

3. **刷新页面掉线**：老版本前端加载时无条件 `newQrcode()`，等于每次加载都触发重新扫码并登上一次。✅ 改为只轮询状态 + 服务端 `restore()`。

4. **`get_qrcode_status` / `getupdates` 同步调用会卡死 FastAPI 工作线程**：两者都会挂起 35s，必须丢进后台线程。✅ 全部线程化，API 只读快照、点返回。
   ⚠️ FastAPI 下 handler 全部保持**同步 `def`**（Starlette 自动丢线程池执行，等价旧 Flask 的 `threaded=True`）；勿改成 `async def` 后在其中同步调用网络/`join()`——那会卡死整个事件循环、所有请求一起冻住。若确有 async 诉求，用 `asyncio.to_thread` 包裹阻塞调用。

5. **字段名不确定**（协议不同实现字段不同）：二维码字段、`context_token`/`context_id` 等一律**多路径兜底**（`a or b`），实在拿不到就落 log，方便排错。

---


## 7. 扩展方向（后续项目可直接抄）

| 需求 | 改动点 |
| :--- | :--- |
| 接 AI 回复 | `_message_loop` 里把 `extract_text` 结果交给 AI，再回传结果 |
| 命令开关 | 对 `/状态` `/模型` 等前缀分支处理，需要匹配 `context_token` |
| typing 输入中状态 | 先 `getconfig` 取 `typing_ticket`，再 `sendtyping(status=1/2)`；**需按用户缓存 ticket（约 24h 有效）** |
| 图片/媒体 | CDN `getuploadurl` → AES-128-ECB 加密上传 → 入站解密（item_list 各类 media） |
| 消息缓存 | `message_log`（deque maxlen=200）落盘即可 |

---

## 附录 A：常用命令/Git 状态提示

| 事项 | 说明 |
| :--- | :--- |
| 会话过期排查 | 微信收不到回 → 看日志/页面是否 `-14`；不再收到时 `ilink_session.json` 会被自动删除 |
| 强制重扫 | 删除 `ilink_session.json` 或点页面「断开连接」后重新取码 |
| 端口占用 | `5000` 被占：改 `app.py` 里的 `uvicorn.run(..., port=任何可用端口)`；也可 `netstat -nao | grep 5000` 查 PID |
| 本项目临时测试 | `_test_*.py` 已删除；列表新增可通过 `pytest`(未装) 自行扩展 |

---

**参考协议**：微信 iLink Bot API — https://www.wechatbot.dev/zh/protocol
**实战拆解**：微信 ClawBot 官方个人号 Bot API iLink 协议 — https://www.bytenote.net/article/wechat-ilink-bot-api