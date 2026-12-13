# 协议笔记

逆向自设备自带网页（`/javascript/*.js`、`/router/*.cgi`），在 **磊科 MG1200AC**
（固件 `Server: Boa/0.94`，页脚"售后电话 400-810-1616"）上验证。

## 1. 指纹

```console
$ curl -sI http://192.168.0.1/ | head -3
HTTP/1.1 200 OK
Date: ...
Server: Boa/0.94.14rc21
$ curl -s http://192.168.0.1/ | grep -o '<title>.*</title>'
<title>磊科智能路由</title>
```

首页会 302/JS 跳到 `/login_pc.htm`，页面里加载 `javascript/aes.js` 等。
同一套前端的设备（360 安全路由的 OEM 版）接口基本一致。

## 2. 登录握手

```text
GET  /router/get_rand_key.cgi?noneed=noneed&key_index=
→ {"rand_key":"<64 hex>"}

    前 32 位 = key_index
    后 32 位 = AES key（16 字节，hex）

pass = key_index + hex( AES-128-CBC(明文密码, key=后32位, iv="360luyou@install", PKCS7) )

POST /router/web_login.cgi      user=...&pass=...&from=1
→ {"success":"1","token_id":"<32 hex>"}
```

IV 是硬编码字符串 `360luyou@install`（16 字节），不是随机数。

`openssl` 等价实现：

```bash
RK=$(curl -s 'http://192.168.0.1/router/get_rand_key.cgi?noneed=noneed&key_index=' \
     | sed -E 's/.*"rand_key":"([0-9a-f]+)".*/\1/')
KEY=${RK:32:32}
PASS=$(printf '%s' '你的密码' \
     | openssl enc -aes-128-cbc -K "$KEY" -iv "$(printf '360luyou@install' | od -An -tx1 | tr -d ' \n')" \
     | od -An -tx1 | tr -d ' \n')
curl -s -d "user=guest&pass=${RK:0:32}$PASS&from=1" http://192.168.0.1/router/web_login.cgi
```

登录成功后设备种 cookie `Qihoo_360_login=<32 hex>`，这个就是会话凭据。

## 3. 调用 CGI 的三条规则

1. **参数只能放 query string。** 放 POST body 会返回登录页（相当于未通过校验）：

   ```console
   POST /router/lan_show.cgi?token_id=...   body: 空          → JSON    ✅
   POST /router/lan_show.cgi               body: token_id=... → 登录页   ❌
   ```

2. **`token_id` 必须是最后一个参数**，否则返回登录页：

   ```console
   GET /router/wireless_base_show.cgi?network_mode=999&port_id=WIFI2&ap_id=0&token_id=XXX  → JSON  ✅
   GET /router/wireless_base_show.cgi?token_id=XXX&network_mode=999&...                    → 登录页 ❌
   ```

   看起来是解析 query 时按 `&token_id=` 做尾部匹配，很脆。

3. **网页端种的 `us` / `ukey` cookie 不需要。** 只带 `Qihoo_360_login` 就能调：

   ```console
   GET /router/lan_show.cgi?token_id=...
   {"lan_ip":"192.168.0.1","lan_mask":"255.255.255.0",...}
   ```

会话失败时的表现是返回一段 HTML（含 `360LoginFlag`），不是 401。

## 4. WiFi 相关接口

| 接口 | 作用 | 关键参数 |
| --- | --- | --- |
| `/router/wireless_base_show.cgi` | 读基础配置 | `network_mode=999`、`port_id=WIFI1/WIFI2`、`ap_id=0` |
| `/router/wire_bas_ap_set.cgi` | 写基础配置 | 见下文字段表，返回 `["SUCCESS"]` |
| `/router/wireless_sec_show.cgi` | 读加密配置 | `port_id`、`ap_id` |
| `/router/wireless_sec_set.cgi` | 写加密配置 | `wpa_key` 也要 AES 加密 |
| `/router/wireless_broadcast_set.cgi` | 单独开关 SSID 广播 | `SSID_broadcast` |
| `/router/wireless_get_best_channel.cgi` | 扫描并给建议信道 | `port_id`、`channel_width` |
| `/router/wireless_online_list.cgi` | 在线终端 | — |
| `/router/lan_show.cgi` / `lan_set.cgi` | LAN / DHCP | — |
| `/router/wan_config_show.cgi` / `wan_config_set.cgi` | WAN | — |
| `/router/reboot.cgi` | 重启 | — |

`port_id`：`WIFI1` = 2.4G，`WIFI2` = 5G。

### `wire_bas_ap_set.cgi` 字段

写回时把 `wireless_base_show.cgi` 的返回值原样带上，只改要改的字段最安全：

```text
wire_enable        1/0
wps_enable         1/0
AP_SSID            字符串
channel_band       0
channel_width      见下表
channel_num        0=自动，其余为信道号
wire_mac           AA-BB-CC-DD-EE-FF
network_mode       0
radio_criterion    802.11 模式，见下表
SSID_broadcast     1=广播 0=隐藏
waln_partition     0
region             1
5g_prior           1（仅 5G）
auto_turn_channel  0
ap_id              0
port_id            WIFI1/WIFI2
need_reboot        0
```

响应：`["SUCCESS"]`。

## 5. 枚举值

`channel_width`（来自 `language_CN.js`）：

| 值 | 2.4G | 5G |
| --- | --- | --- |
| 2 | 20M | 20M |
| 3 | 40M | 40M |
| 4 | 自动 | — |
| 5 | — | 80M |
| 6 | — | 自动 |

`radio_criterion`：

| 值 | 2.4G | 5G |
| --- | --- | --- |
| 0 | 802.11b | — |
| 1 | 802.11g | — |
| 5 | — | 802.11a |
| 7 | 802.11n | 802.11n |
| 2 | 802.11b+g | — |
| 4 | — | 802.11a+n |
| 9 | 802.11g+n | — |
| 10 | 802.11b+g+n | — |
| 25 | — | 802.11a+n+ac |

2.4G 信道 1–13，5G 可选 36/40/44/48/52/56/60/64/149/153/157/161/165。
选了 165 时前端会把带宽下拉收窄到只剩自动/20M（80M 放不下）。

## 6. 其它零碎

- 登录态超时是**前端**实现的：`new_index.js` 里 15 分钟无点击就调 `loginOut()`；
  设备侧似乎不主动踢，但重新登录会顶掉旧会话。
- 网页保存时会先调 `wire_bas_ap_set.cgi` 再调 `wireless_sec_set.cgi`
  （后者带 `wpa_key = AES(密码)`）。本工具只调前者，所以不会动密码。
- 「智能优化无线」= 调 `wireless_get_best_channel.cgi`，**这个接口不是只读的**：
  它会扫描并把结果**直接写进 `channel_num`**（必要时还有 `channel_width`），
  只是射频晚一点才生效。实测设置 ch11 后调用一次，`channel_num` 立刻变成扫描给出的 1，
  而 `status_channel_num` 仍是 11，过一阵射频才真的跳过去。
  本工具默认调用后立刻把原值写回（`best_channel(..., restore=True)`）。
- 设备时间默认停在 `2013-12-21 12:00:00`（没对时），不影响接口。
