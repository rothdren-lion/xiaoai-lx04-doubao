# 小爱音箱 LX04 → 豆包实时语音终端

把小爱触屏音箱 LX04 改造成"豆包豆包"唤醒的实时语音终端：能聊天、能控制 Home Assistant、能播 NAS 音乐库、能在屏幕上显示两轮字幕，同时保留原厂麦克风与喇叭。

适用于愿意动手、设备已 root 的玩家。本项目只在一台 LX04（小米小爱触屏音箱，Android 8.1，MT8167）上验证过，其他型号请先看[其他音箱能刷吗](#其他音箱能刷吗)。

```
「豆包豆包」→ 音箱录音 → 内网中转 → 火山引擎实时语音 → 豆包开口 → 音箱放音
                              ├→ Home Assistant：开关灯、读光伏发电量
                              └→ NAS 曲库：点歌、切歌、暂停
```

![架构图](docs/architecture.jpg)

## 能做什么

| 能力 | 说明 |
|---|---|
| 唤醒对话 | 本地离线唤醒词「豆包豆包」，不联网也响应，1 秒内出提示音 |
| 实时语音 | 火山引擎 O2/duplex 端到端语音，可打断 |
| 家居控制 | 通过 Home Assistant 控制灯、开关、风扇、电视；"打开阳台灯""关灭蚊机" |
| 数据播报 | 读 Home Assistant 传感器，"现在光伏发多少电""电池还剩多少" |
| 音乐库 | 语音点歌，FLAC/WAV/MP3 直放，APE/DFF/DSF 由中转机转码后播 |
| 字幕 | 音箱屏幕显示上一轮与当前轮对话 |
| 语音指令 | 开/关/查询状态、下一首/上一首/暂停/继续/停止、音量加减 |

原来的小爱语音助手和小米账号相关组件会被停用，原生麦克风服务（`MiVpmService`）保留。

## 你需要准备什么

### 硬件

| 项 | 要求 |
|---|---|
| 音箱 | 小米小爱触屏音箱 LX04（4 核，1GB 内存，Android 8.1）。已 root，`adb root` 或 `adb shell` 直接是 `uid=0` |
| 中转机 | 任意常开 Linux 设备（树莓派、NAS、软路由、小主机），Python 3.10+，能装 ffmpeg。跑语音中转与音乐转码 |
| 网络 | 音箱与中转机在同一局域网；中转机需能访问公网（火山引擎） |

### 账号与密钥

| 项 | 用途 | 获取方式 |
|---|---|---|
| 火山引擎 API Key | 云端语音 | [豆包语音控制台](https://console.volcengine.com/speech/new/setting/apikeys) → 开通「端到端实时语音大模型」→ 创建 API Key。需实名认证 |
| Home Assistant 长期令牌 | 家居控制与读数（可选） | HA 网页 → 个人资料 → 长期访问令牌 |
| NAS 共享（可选） | 音乐库 | 支持 SMB/CIFS 或本地目录 |

### 你自己的电脑

`adb`、`git`、能装 `ffmpeg` 的环境；Windows、macOS、Linux 均可。

## 部署

### 第 0 步：确认你的音箱符合条件

```bash
adb connect <音箱IP>:5555
adb shell getprop ro.product.model      # 应为 LX04
adb shell getprop ro.build.version.release   # 8.x
adb shell id                            # 应为 uid=0(root)；不是就先 root
```

五个判断：能拿到最高权限、CPU/Android 版本、麦克风能否同时被新程序读、喇叭能否共用、剩余内存够不够。任意一条不满足，请先解决再继续。

### 第 1 步：准备中转机

```bash
sudo apt install -y python3 ffmpeg
git clone <本仓库> /opt/xiaoai-relay && cd /opt/xiaoai-relay

# 只依赖一个包；没有 pip 时可以直接解包 wheel
python3 -m pip install --target vendor websockets==15.0.1
# 或：curl -LO https://pypi.org/simple/websockets/...whl && unzip -o websockets-*.whl -d vendor
```

### 第 2 步：写配置

```bash
mkdir -p secrets && chmod 700 secrets
cp secrets/service-config.json.example secrets/service-config.json
cp secrets/ha.json.example          secrets/ha.json          # 不用 HA 可跳过
cp secrets/music.json.example       secrets/music.json       # 不用音乐可跳过
cp secrets/ha-aliases.json.example  secrets/ha-aliases.json   # 中文别名，可选
printf '你的火山Key\n' > secrets/volc-api-key && chmod 600 secrets/volc-api-key
```

生成设备令牌（音箱与中转共用，32 字节十六进制）：

```bash
python3 -c "import secrets;print(secrets.token_hex(32))"
```

把令牌填进 `secrets/service-config.json` 的 `token` 和 `.env`（见 `.env.example`）。

| 配置 | 位置 | 说明 |
|---|---|---|
| `host` | `service-config.json` | 中转机局域网 IP，音箱照这个地址连 |
| `token` | `service-config.json` | 设备令牌，两端必须一致 |
| `port` | `service-config.json` | 中转端口，默认 18878 |
| `music_port` | `service-config.json` | 音乐流端口，默认 18880 |
| `base` / `token` | `ha.json` | Home Assistant 地址与长期令牌 |
| `root` / `cache` | `music.json` | 曲库根目录、转码缓存目录 |

### 第 3 步：装音箱端

```bash
# 构建（需要 Android SDK build-tools 34 + JDK 21，原生库与唤醒模型见下）
ANDROID_HOME=/path/to/android-sdk JAVA_HOME=/path/to/jdk-21 python3 build_screen.py
# 产物：android/build/screen/doubao-screen.apk

# 安装并配置
./scripts/deploy_speaker.sh <音箱IP>:5555
```

`android/build/kws/` 需要放置唤醒模型与原生库（`libsherpa-onnx-c-api.so`、`libonnxruntime.so`、`liblx04-kws.so`、`libc++_shared.so`，以及 `model/` 下的 onnx 与 `tokens.txt`、`wake.txt`）。这些二进制不在本仓库，可从上游 release 包中提取，或用 `fetch_kws.py` 自行下载构建。

也可以用上游自带的交互式安装器：`python3 install_terminal.py --serial <IP>:5555 --apk <APK> --config secrets/service-config.json`。

### 第 4 步：先验证云端通不通

```bash
cd /opt/xiaoai-relay
LISTEN_HOST=0.0.0.0 DEVICE_IP=<音箱IP> PYTHONPATH=vendor python3 host_service.py
# 另开一个窗口
PYTHONPATH=vendor python3 cloud.py    # 打印 session.created 即 Key 有效
```

对着音箱说「豆包豆包」。没反应先看 `outputs/service-status.json` 里的 `last_error_type`：

| 报错 | 原因 |
|---|---|
| `InvalidStatus` / 403 `requested resource not granted` | 火山账号没开通「端到端实时语音大模型」，或用了方舟 Key |
| `resource ... quota exceeded` | 额度用尽 |
| 超时 | 中转机不能出网，或端口被拦 |

### 第 5 步：设成常驻

中转机用 systemd：

```bash
sudo cp systemd/xiaoai-relay.service /etc/systemd/system/
sudo sed -i "s/CHANGE_ME/$USER/; s#/opt/xiaoai-relay#$(pwd)#g" /etc/systemd/system/xiaoai-relay.service
sudo systemctl daemon-reload && sudo systemctl enable --now xiaoai-relay
systemctl status xiaoai-relay
```

音箱端本来就有 `BootReceiver`；再补一层 cron 兜底，掉线、重启、被系统清后台都能拉回来：

```bash
crontab -e
# */2 * * * * /opt/xiaoai-doubao/scripts/watch_speaker.sh <音箱IP>:5555
```

## 可选：接入 Home Assistant

`ha.json` 填好后，中转每次开对话都会把两类内容写进提示词：

- 可控设备清单（`light`/`switch`/`fan`/`climate`/`media_player`/`remote` 域，自动扫描 + `ha-aliases.json` 别名）
- 实时读数（默认 20 条：发电量、电池电量、负载、温度湿度等）

新加进 HA 的设备无需改代码，只要设备在线、名字里不含"指示灯/移动侦测/WiFi管理"这类噪声词，就会自动出现在语音能力里。名字不好读的设备建议写进 `ha-aliases.json`。

读数排序与数量在 `ha.py` 的 `READ_PRIORITY` 与 `cloud._sensor_rows` 调整。

## 可选：音乐库

`music.json` 指向曲库目录后，中转会建索引（首次 1 万首约 15 分钟，之后增量）。

- 原生格式（flac/wav/mp3/m4a/aac/ogg/opus）直接流式播放
- APE/DFF/DSF/WMA/TTA/AIFF/WV 由 ffmpeg 转成 FLAC 24bit/48kHz 缓存后播放，换歌不再爆音
- NAS 建议用只读 CIFS 挂载，并让 systemd 自动挂载

## 其他音箱能刷吗

看五条：

1. 能否拿到 root 并让程序开机自启
2. CPU 架构与 Android 版本（本项目二进制是 armv7 + Android 8）
3. 麦克风能否与原助手同时被读取
4. 喇叭能否共用（本项目走 Android 音频框架，不占独占 ALSA 设备）
5. 内存是否够跑唤醒模型（约需 100MB 余量）

小爱音箱 Pro（OH2P）等设备可参考上游 [rolazd/xiaoai-doubao](https://github.com/rolazd/xiaoai-doubao) 的刷机思路（USB 刷机、改 system 分区、`/data` 放程序），但本项目未验证。

## 排错

| 现象 | 原因 | 处理 |
|---|---|---|
| 装完不出声、服务不启动 | 新装包处于 stopped 状态，服务启动被拒 | 先 `am start -n <pkg>/.ConversationActivity` 过一次权限弹窗，再启动服务 |
| `Error: Not found; no service started.` | 多用户设备少了 user 参数 | `am start-foreground-service --user 0 -n ...` |
| 唤醒后立刻崩溃重试 | 唤醒词文件被写成旧路径 | 删除 `/data/data/<pkg>/files/model/wake.txt` 让资产重新解包 |
| 服务几小时后消失 | 系统清理后台 | `dumpsys deviceidle whitelist +<pkg>`，并启用 cron 兜底 |
| 直接读 ALSA 全是 0 | LX04 麦克风只在 Android 音频框架内可用 | 用 AudioRecord，本项目已如此实现 |
| 重启后配置被重置 | 配置在 `/data/data/<pkg>/files/`，重装会清 | 重装前备份，或用 `deploy_speaker.sh` 重推 |

## 目录结构

```
├── screen/          音箱端 Java（Activity、前台服务、控制口、播放器）
├── android/         唤醒与音频桥接、构建脚本、原生库占位
├── *.py             中转端（会话、意图、HA、音乐）
├── secrets/         配置样例（真实配置被 .gitignore 忽略）
├── scripts/         装机与保活脚本
├── systemd/         中转机服务模板
└── docs/            架构图与补充文档
```

## 安全与脱密

- 仓库内不含任何真实令牌、密钥、内网地址与设备 ID，`secrets/` 只有 `.example`
- 设备令牌只用于音箱↔中转，火山 Key 与 HA 令牌只在服务端，不下发到音箱
- 中转端口建议只在内网开放；暴露到公网时请自行加 TLS 与访问控制

## 许可与致谢

本仓库基于 [if-lensman/xiaoai-voice-bridge](https://github.com/if-lensman/xiaoai-voice-bridge)（MIT）改造，上游许可与第三方声明见 `LICENSE`、`THIRD_PARTY_NOTICES.md`。哪些文件是上游原样、哪些为本项目改动，见 `PROVENANCE.md`。

架构思路参考 [rolazd/xiaoai-doubao](https://github.com/rolazd/xiaoai-doubao)（小爱音箱 Pro 的豆包化方案）。本项目与其无隶属关系，也未获官方支持；刷机有变砖风险，请自行评估。
