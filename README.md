# luci-app-zju-connect

在 OpenWrt / ImmortalWrt 中管理 [zju-connect](https://github.com/Mythologyli/zju-connect)，支持 **aTrust** 和 **EasyConnect**，可按指定 IPv4 网段自动分流。

[下载最新版本](https://github.com/kenvix/luci-app-zju-connect/releases/latest) · [报告问题](https://github.com/kenvix/luci-app-zju-connect/issues)

![桌面端路由设置](docs/screenshots/desktop.png)

## 功能

- **连接管理**：服务器、账号、物理出口接口、启动与停止、开机启动和运行状态。
- **认证管理**：密码、证书、TOTP、短信、CAS、OAuth2、持久会话；查询 aTrust 认证方式，设置或撤销设备信任。
- **交互认证**：提交验证码或外部登录回调地址；显示验证码图片并按顺序收集点击位置。
- **自定义路由**：目标 IPv4 CIDR、直连例外、局域网转发、出口地址转换，以及 VPN 中断后的访问阻断。
- **代理服务**：SOCKS5、HTTP、Shadowsocks，以及 TCP/UDP 端口转发。
- **DNS 与隧道**：静态 DNS、上游 DNS 设置、TCP 隧道、TUN 和 Fake IP。
- **高级管理**：自动选线、会话刷新、保活、资源文件、日志、PCAP 和 TLS 密钥导出设置。
- **中文界面**：按功能分页，适配桌面和手机；非中文环境使用英文界面。

覆盖 zju-connect v1.3.1 示例中的全部配置项。较新 main 分支的会话刷新间隔和 MAC 地址选项也提供了入口，在 v1.3.1 中应保持空白。应用根据已安装程序的帮助信息检查兼容性。

## 适用环境

| 项目 | 要求 |
| --- | --- |
| 路由器系统 | 使用现代 LuCI、procd 和 firewall4/nftables 的 OpenWrt 或 ImmortalWrt |
| 已测试系统 | ImmortalWrt 25.12.2，x86_64，Linux 6.12.103 |
| VPN 程序 | 官方 zju-connect v1.3.1，安装到 `/usr/bin/zju-connect` |
| 运行依赖 | LuCI、rpcd、Python 3、ip-full、nftables、firewall4、kmod-tun、conntrack |
| 自定义 TUN 路由 | IPv4；当前上游 TUN 尚不支持 IPv6 |

Release 提供正式 APK 和 IPK 软件包，包管理器会记录文件、依赖及升级信息。软件包仅包含本应用；zju-connect 程序独立安装。安装软件包后无需使用 `tools/` 中的开发脚本。

## 安装

### 方法一：安装 APK / IPK

从 [Release](https://github.com/kenvix/luci-app-zju-connect/releases/latest) 下载与系统包管理器匹配的文件，上传至路由器，以 root 身份安装。

**APK 系统（例如 ImmortalWrt 25.12）：**

```sh
apk add --allow-untrusted ./luci-app-zju-connect-0.1.2-r2.apk
```

**opkg 系统：**

```sh
opkg install ./luci-app-zju-connect_0.1.2-r2_all.ipk
```

APK 为本项目自行构建的未签名软件包，安装时使用上述单次 `--allow-untrusted` 参数。依赖由固件的软件源提供；请先确保软件源可用。APK 使用 `noarch`，IPK 使用 `all`，上游程序仍需选择与路由器 CPU 匹配的版本。

随后将对应架构的[官方 zju-connect Linux 程序](https://github.com/Mythologyli/zju-connect/releases)安装到 `/usr/bin/zju-connect` 并赋予执行权限。首次安装后客户端保持停用；升级保留现有 UCI 配置及持久会话。

### 方法二：从电脑通过 SSH 部署源码

电脑需要 Python 3、Git 和 OpenSSH，路由器需要 Python 3 及上述依赖。以下命令适用于 Windows PowerShell：

```powershell
git clone https://github.com/kenvix/luci-app-zju-connect.git
Set-Location luci-app-zju-connect
python tools/deploy.py --host root@192.168.1.1 --port 22 --binary-version v1.3.1
```

将地址和端口替换为实际 SSH 设置。部署使用现有 SSH 密钥，采用批处理认证。

`--binary-version v1.3.1` 会下载官方 **linux-amd64** 程序，适用于 x86_64。其他架构请先安装对应的官方程序，再省略此参数。

源码部署不会登记为包管理器软件包。`tools/deploy.py`、`tools/package.py`、`tools/build_packages.py` 和 `tools/install.py` 仅用于开发、打包或安装。运行时的 Python 依赖来自 `/usr/libexec/zju-connect-manager`。

### 方法三：使用 OpenWrt 构建系统打包

将本仓库放入 SDK 或构建树中的 `package/luci-app-zju-connect`，更新并安装 LuCI feed，在配置中选中本应用，然后执行：

```sh
make package/luci-app-zju-connect/compile V=s
```

应使用与目标固件一致的 SDK、软件源及包格式。应用不内嵌上游程序，需独立安装 zju-connect。

## 首次配置

1. 打开 **VPN → ZJU Connect**。安装后若菜单未出现，刷新页面或重新登录 LuCI。
2. 在“连接”中选择协议并填写服务器和账号。
3. aTrust 的登录域和认证方式可在“诊断”中查询，再填写到“认证”页。
4. 在“路由”中选择所需模式，填写目标网段及直连例外。
5. 勾选“启用客户端”，保存并应用，再点击“连接”。
6. 需要额外认证时，根据“客户端日志”的提示，在“认证”页提交验证码或完整回调地址。

外部登录应在实际登录页面完成，再将取得的 CAS/OAuth2 回调地址提交给客户端。点击验证码请按要求依次点击图片，再提交点击位置。

页面中的“开机启动”状态同时考虑客户端启用状态及 init 脚本设置。安装时注册 init 脚本，客户端仍需手动启用。

## 路由模式

### 仅自定义 IPv4 网段

适用于希望自行决定访问网段、保留原有系统 DNS 和默认出口的情况。

此模式强制启用 TUN，并关闭：

- 根据服务器资源自动添加系统路由。
- EasyConnect 内置的浙大路由设置。
- 远端 DNS、DNS 劫持和 Fake IP。

在“通过 VPN 访问的网段”中填写 CIDR，例如 `10.20.0.0/16`。这些地址使用独立路由表；“保持直连的网段”始终优先。VPN 服务器的 IPv4 地址会自动排除。若其他隧道通信节点与目标网段重叠，应手动加入直连列表。

“VPN 不可用时阻止目标网段访问”同时作用于路由器自身和转发流量，手动断开后仍保留保护。取消“启用客户端”并保存应用后，应用会撤销保护规则。直连例外不受此保护限制。

“允许转发的局域网接口”填写 Linux 接口名称，例如 `br-lan`。留空时不放行通过本应用 TUN 的局域网转发；路由器自身流量不受此项限制。

本模式使用以下独立资源，发现冲突时会报错：

| 资源 | 值 |
| --- | --- |
| IPv4 路由表 | `20220` |
| 策略规则优先级 | `100` |
| nftables 表 | `inet zju_connect` |
| 上游 TUN 接口 | 自动识别实际名称，例如 `ZJU-Connect0` |

系统本地地址路由仍保持优先。其他 VPN、透明代理或策略路由程序若使用更高优先级的规则，也会影响最终出口。

### 仅代理服务

关闭 TUN 和自动路由，提供本地 SOCKS5、HTTP 等代理，便于接入已有的代理插件。按需设置代理监听地址、认证和分流规则。

### 上游高级设置

逐项使用 zju-connect 自身设置。自动路由、DNS 劫持和 Fake IP 可能修改系统路由。此模式不使用本应用的自定义路由和断线阻断。

aTrust 的资源授权及隧道节点仍由服务器决定；部分域名资源需配合上游 DNS 劫持和 Fake IP 才能访问。添加本地路由不会扩大账号的资源权限。上游在 TUN 虚拟 IPv4 地址上启动的 DNS 监听，不会自行替换现有系统 DNS 配置。

## 配置与日志

| 路径 | 用途 |
| --- | --- |
| `/etc/config/zju-connect` | UCI 配置，权限 `0600` |
| `/etc/zju-connect/client-data.json` | 默认持久会话文件；目录权限 `0700` |
| `/var/run/zju-connect/` | 临时运行配置、日志、验证码和控制 socket；目录权限 `0700` |
| `/usr/bin/zju-connect` | 独立安装的上游程序 |
| `/etc/init.d/zju-connect` | procd 服务 |
| `/etc/init.d/zju-connect-policy` | 启动早期安装断线保护规则 |

密码及认证密钥以明文保存在受限配置文件中。交互认证响应通过 root 私有 Unix socket 提交，不写入 UCI。详细调试输出、PCAP、TLS 密钥和持久会话文件可能含敏感信息，应限制访问。

在 LuCI 的“高级”页可以设置自动恢复参数：

| 参数 | 默认值 | 范围 |
| --- | --- | --- |
| 重试间隔 | 30 秒 | 1–3600 秒 |
| 最大失败次数 | 3 次 | 0–1000；0 表示持续重试 |
| 稳定运行后清零时间 | 300 秒 | 0–86400 秒；0 表示不自动清零 |

客户端异常退出后，管理程序按设定间隔重新启动它。达到失败次数上限后停止重试，重新点击“连接”可再次尝试。TUN 连续就绪达到设定时间后，失败次数清零。管理程序自身尚未设置 procd 自动重启。

软件包升级会保留 UCI 配置，并重启已启用的客户端以加载更新。持久会话仍有效时会复用 Cookie。

## 开发与测试

运行本地检查：

```powershell
python -m unittest discover -s tests -v
node --check htdocs/luci-static/resources/view/zju-connect/settings.js
node --check htdocs/luci-static/resources/zju-connect/i18n.js
```

生成安装归档：

```powershell
python tools/package.py --output dist/luci-app-zju-connect-0.1.2-openwrt.tar.gz
```

直接生成正式软件包：

```sh
# 生成 IPK
python3 tools/build_packages.py --ipk-only --output dist
# 生成 IPK 和 APK；工具需包含官方 apk-tools 的 mkpkg 命令
python3 tools/build_packages.py --apk-tool /path/to/host/apk --output dist
```

APK 构建需在能够执行相应 host apk 工具的 Linux 环境中运行。生成的软件包包含配置保留声明、安装和卸载脚本；不额外生成校验文件。

`tests/integration_openwrt.py` 只允许在名称为 `zju-luci-test-20261210` 的专用网络命名空间中运行。它使用真实 ip/nft 命令检查自定义路由、直连例外、断线阻断、防火墙恢复，以及模拟客户端的认证提交和进程停止。

已在上述 ImmortalWrt 环境完成页面保存、应用设置、端口转发配置，以及桌面和手机显示检查。实际 VPN 登录及业务访问还需使用有效服务器、账号和获授权的目标地址验证。

<details>
<summary>手机界面</summary>

![手机端路由设置](docs/screenshots/mobile.png)

</details>

## 许可与致谢

本应用采用 [MIT 许可证](LICENSE)。

感谢 [Mythologyli/zju-connect](https://github.com/Mythologyli/zju-connect) 提供 VPN 客户端实现。本应用独立开发，不内嵌上游二进制；使用和分发上游程序时应遵循其自身许可证。
