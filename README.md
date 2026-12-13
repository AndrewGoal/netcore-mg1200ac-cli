# netcore-mg1200ac-cli

一个用 Python 控制**磊科 MG1200AC**（360/奇虎固件，Boa web 服务）WiFi 配置的小工具。
不用点网页，命令行直接读/写 2.4G 和 5G 的 SSID、信道、带宽、802.11 模式。

```console
$ ./apctl.py show
2.4   SSID='home-2.4G'   ch=1    (设置=1)   带宽=20   模式=802.11b+g+n  开启=1 WPS=1
5G    SSID='home-5G'     ch=36   (设置=36)  带宽=80   模式=802.11a+n+ac 开启=1 WPS=1
```

## 适用于

- 磊科（netcore）**MG1200AC**，以及同一套 360 智能路由固件的兄弟型号
- 判断方法：

  ```console
  $ curl -sI http://192.168.0.1/ | grep Server
  Server: Boa/0.94
  $ curl -s http://192.168.0.1/ | grep title
  <title>磊科智能路由</title>
  ```

- 这种固件的登录是 `AES-128-CBC` 握手 + `token_id` 会话，见 [docs/protocol.md](docs/protocol.md)

## 安装

只需要 Python 3.9+ 和 `openssl` 命令（标准库之外无依赖）：

```bash
git clone https://github.com/AndrewGoal/netcore-mg1200ac-cli.git
cd netcore-mg1200ac-cli
chmod +x apctl.py
```

## 用法

凭证优先用环境变量，避免密码进 shell 历史：

```bash
export NC_HOST=192.168.0.1
export NC_USER=guest
export NC_PASS='你的密码'
```

### 多设备别名（推荐）

家里不止一台时，把设备写进 `hosts.local.json`（已被 `.gitignore` 排除，不会进版本库）：

```json
{
  "keting-leike": {
    "host": "192.168.0.1",
    "user": "guest",
    "password": "密码",
    "note": "主 AP"
  },
  "woshi-leike": {
    "host": "192.168.0.2",
    "user": "useradmin",
    "password": "密码",
    "note": "桥接 AP"
  }
}
```

然后：

```bash
./apctl.py hosts                        # 列别名（不显示密码）
./apctl.py --ap keting-leike show       # 一键查看
./apctl.py --ap woshi-leike set --port 5G --channel 149
NC_AP=keting-leike ./apctl.py show      # 也可以用环境变量指定默认设备
```

`hosts.local.json` 默认与脚本同目录，可用 `NC_HOSTS=/path/to/file` 覆盖；
格式参考 [hosts.example.json](hosts.example.json)。建议 `chmod 600`。

### 查看配置

```bash
./apctl.py show            # 两个频段各一行
./apctl.py show --json     # 原始字段，方便脚本处理
```

### 改信道 / 带宽

```bash
./apctl.py set --port 2.4 --channel 1          # 2.4G 固定信道 1
./apctl.py set --port 5G  --channel 36 --width 80
./apctl.py set --port 5G  --channel auto       # 交还给自动
```

只会写你指定的字段，其余字段按设备当前值原样回写，**不会碰密码、SSID、WPS**。
改完默认等 8 秒再回读校验（`--settle` 可调）。

### 让设备自己扫一遍给建议

```bash
./apctl.py best --port 5G
{
  "best_channel": "149",
  "best_sideband": "0",
  "best_bandwidth": "5",
  "_restored": {"channel_num": "36", "channel_width": "5"}
}
```

这就是网页上的「智能优化无线」。两个坑：

- **它会把建议直接写进配置**（`channel_num`），不是只给个建议。所以本工具默认在
  调用后自动把原值写回，输出里的 `_restored` 就是这次还原的内容；
  真想采纳建议就加 `--apply`。
- 扫描期间该频段业务会短暂中断（实测 30 秒左右）。同名 SSID 下，客户端可能趁机
  漫游到另一个频段，且不会自动回切。
- 自动带宽/信道会让设备自己跳来跳去，家里邻居稳定的话建议固定，理由见
  [docs/wifi-tuning.md](docs/wifi-tuning.md)

### 调任意 CGI

```bash
./apctl.py raw /router/lan_show.cgi
./apctl.py raw /router/wireless_base_show.cgi \
    --param network_mode=999 --param port_id=WIFI2 --param ap_id=0
```

常见只读接口：`/router/lan_show.cgi`、`/router/wan_config_show.cgi`、
`/router/interface_status_show.cgi`、`/router/arp_check.cgi`、`/router/wireless_online_list.cgi`。

## 协议要点（踩过的坑）

| 坑 | 说明 |
| --- | --- |
| 登录必须 AES | 从 `get_rand_key.cgi` 取 64 位 hex：前 32 位是 key_index，后 32 位才是密钥；AES-128-CBC，IV 硬编码 `360luyou@install`；提交时 `pass = key_index + hex(cipher)` |
| CGI 只读 query | 参数放 POST body 一律 401；必须放 URL query |
| `token_id` 必须最后 | 放最前面或中间都会被当成未登录，返回登录页；放最后才正常 |
| `us` / `ukey` 可省 | 网页登录后会种这两个 cookie，但实测 CGI 只校验 `Qihoo_360_login` + `token_id` |
| 只能有一个会话 | 用脚本登录会把网页端顶掉，反之亦然（15 分钟无操作会被前端登出） |

## 已知限制

- 只覆盖 WiFi 基础配置（SSID / 信道 / 带宽 / 模式 / 开关 / SSID 广播）
- 加密方式和密码走另一个 CGI（`wireless_sec_set.cgi`），本工具不碰，避免误伤
- 写操作没有回滚，第一次用建议先 `show --json` 备份一份

## 免责声明

逆向自设备自身的网页前端，仅供管理**自己拥有**的设备。改配置有断网风险，
请确保你能物理接触到设备再动手。

## License

MIT
