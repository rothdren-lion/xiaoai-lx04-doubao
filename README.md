# 小爱 LX04 → 豆包语音终端

把小米小爱触屏音箱 LX04 改成豆包实时语音助手：喊「豆包豆包」说话，屏幕上出双方字幕，待机时当光伏看板，还能开关家电、放 NAS 里的无损音乐、定时提醒。

本项目是 [if-lensman/xiaoai-voice-bridge](https://github.com/if-lensman/xiaoai-voice-bridge) v0.1.0（MIT）的二次改造，作者归属与逐文件差异见 [PROVENANCE.md](PROVENANCE.md)。上游给的是「能对话」；这里补的是「能干活」。

![架构](docs/architecture.jpg)

## 实测环境

| 位置 | 配置 |
|---|---|
| 音箱 | 小米小爱触屏音箱 LX04，MT8167S / Android 8.1 / 4×Cortex-A7，已 root 并有 ADB |
| 中转 | Debian 13 ARM64 小主机（树莓派一类皆可），Python 3.12，可选 Docker |
| 云端 | 豆包语音控制台「端到端实时语音」API Key（方舟推理 Key 不适用） |
| 家居 | Home Assistant 长期令牌（可选，用于开关与读数） |

## 和上游比，多了什么

| 能力 | 说明 |
|---|---|
| 语音控制家电 | 说「打开阳台灯」「关灭蚊机」，走 HA REST，支持灯/开关/风扇/空调/电视 |
| 语音查读数 | 说「现在光伏发多少电」，回答功率、发电量、电池电量、负载 |
| NAS 音乐库 | 说「放一首刀郎」「下一首」「停下来」；flac/wav/mp3 直传，ape/dff/dsf/wma/tta 用 ffmpeg 转 FLAC 24bit/48k 缓存后播 |
| 定时提醒 | 说「三十分钟后提醒我关火」，到点屏幕黄条 + 提示音 |
| 待机看板 | 待机屏显示大时钟、日期、光伏/电池/负载六项读数，每 30 秒刷新 |
| 场景 | 在 HA 里建 `script.*`／`scene.*`，说名字即触发（当前实例还没建场景） |
| 控制口 | 音箱 `:18879` 提供状态、音量、播放、通知、硬件信息、音乐控制；中转 `:18880` 提供曲库、看板、动作调试 |
| 保活 | systemd 托管中转、宿主 cron 每两分钟检查音箱前台服务、设备内守护脚本兜底 |

## 它是怎么工作的

```
音箱 LX04                     中转机（局域网）                云端 / 家里
麦克风 → 本地唤醒「豆包豆包」    relay :18878  ← 设备令牌        豆包 duplex 实时语音
   ↓ 唤醒后 AudioRecord         ├ cloud.py   建会话/送音频        上行 16k / 下行 24k
   ↓ 上行 PCM 16k 立体声   →    ├ actions.py 定时/场景/家电/音乐
喇叭 ← AudioTrack 24k     ←    ├ ha.py      HA REST
屏幕字幕 / 待机看板             ├ music.py   ffmpeg 转码 + 索引
控制口 :18879（本机 HTTP）      └ music_http:18880 曲库/看板/调试
```

设备只保存中转地址和一枚设备令牌；豆包 Key 只在中转机上。

## 部署

### 1. 开通云端

豆包语音控制台 → 开通「端到端实时语音」→ 创建 API Key。没开通时接口返回 `403 / not granted`（`resource_id=volc.speech.dialog`）。

### 2. 准备中转机

```bash
git clone https://github.com/<you>/xiaoai-lx04-doubao.git
cd xiaoai-lx04-doubao
python3 -m pip install --user websockets==15.0.1     # 只有一个依赖
mkdir -p .secrets
cp secrets/*.example .secrets/                        # 按注释改成自己的
chmod 600 .secrets/*
```

`.secrets/` 里三份配置：

- `volc-api-key`：一行 API Key。
- `service-config.json`：`host` 填中转机 IP、`port` 18878、`token` 自己生成一串、`music_port` 18880。
- `ha.json`：`{"base": "http://<HA>:8123", "token": "<长期令牌>"}`（不用 HA 可删）。

```bash
LISTEN_HOST=0.0.0.0 DEVICE_IP=<音箱IP> python3 host_service.py
```

### 3. 装到音箱

```bash
python3 build_screen.py                     # 需要 Android SDK 34 与 JDK
adb connect <音箱IP>:5555
bash scripts/deploy_speaker.sh <音箱IP> android/build/screen/doubao-screen.apk .secrets/service-config.json
```

脚本会装包、点掉首次的权限评审弹窗、推送配置、加省电白名单，并用 `--user 0` 起前台服务。手动排错时注意两点：新装的包处于 stopped 状态，必须先 `am start -n` 一次才能起服务；服务启动命令必须带 `--user 0`。

### 4. 常驻

```bash
sudo cp systemd/xiaoai-relay.service /etc/systemd/system/   # 先改里面的路径与环境变量
sudo systemctl enable --now xiaoai-relay
crontab -e                                                  # 加一行 */2 * * * * 守护脚本
```

### 5. 验证

```bash
curl "http://<音箱>:18879/status?token=<token>"                       # isForeground
curl "http://<中转>:18880/dash?token=<token>"                         # 读数看板
curl "http://<中转>:18880/act?token=<token>" --get --data-urlencode "text=打开阳台灯"
```

## 语音能做什么

| 说法 | 结果 |
|---|---|
| 豆包豆包 / 点「开始对话」 | 进入对话，屏幕出现双方字幕 |
| 打开阳台灯 / 关掉灭蚊机 | 调 HA 服务，豆包只回一句「好的」 |
| 现在光伏发多少电 / 电池还有多少 | 读 HA 传感器，数字带单位 |
| 放一首刀郎 / 下一首 / 停下来 | 中转曲库出队，音箱播放 |
| 三十分钟后提醒我关火 | 到点黄条提醒 + 提示音 |
| 我出门了 | 触发 HA 里同名的 `script.*`／`scene.*` |
| 再见 / 不聊了 / 安静约 45 秒 | 结束会话，回待机看板 |

## 控制接口速查

| 接口 | 用途 |
|---|---|
| `:18879/status`、`/info` | 服务状态、硬件信息（型号、CPU、内存、存储、温度、IP） |
| `:18879/volume/up|down|set?level=`、`/mute` | 音量 |
| `:18879/notify?text=` | 屏幕黄条 + 提示音 |
| `:18879/music/play?q=`、`next`、`prev`、`pause`、`resume`、`stop` | 播放控制 |
| `:18879/play?url=`、`/stop` | 播放任意音频 URL |
| `:18880/dash?token=` | 待机看板数据 |
| `:18880/act?text=` | 与语音同一条动作路径，便于测试与 HA 调用 |
| `:18880/music/search?q=`、`/music/health` | 曲库查询与索引状态 |

## 已知问题

- **唤醒慢**：唤醒模型在 4 核 A7 上纯 CPU 跑，关键词念完才触发；已做中文唤醒词、静音门控与提前 ready，剩余延迟主要来自关键词本身长度。
- **半双工**：豆包说话时麦克风仍在收音，会被自己的播报干扰；完整回声消除没做。
- **Wi-Fi 掉线**：实测设备偶发脱离局域网（几十秒到几十分钟），服务本身没崩；cron 与设备内守护会在恢复后把服务拉回前台。
- **场景要看 HA 有没有**：`script`／`scene` 为空时这句话会落到「没听懂」。建好场景不用改代码。
- **曲库索引**：首次扫描一万多首要十几分钟（CIFS 上每个文件一次 ffprobe），之后按 mtime 增量。

## 目录结构

```text
android/            唤醒、录音、播放、会话控制（Java/C++ 混合）
screen/             APP 界面、前台服务、控制口
relay.py            实时语音协议与打断流程
actions.py          一条转写文本 → 定时器 / 场景 / 家电 / 音乐
assist.py           中文意图解析（家电、音乐、定时、场景）
ha.py               HA REST：索引、状态、服务调用、读数
music.py            曲库索引与 ffmpeg 转码缓存
music_http.py       18880：曲库、看板、动作调试
cloud.py            豆包会话与提示词
host_service.py     常驻中转
scripts/            部署与保活脚本
secrets/            配置样例（真配置放 .secrets/，已被 git 忽略）
docs/               架构图与实机截图
```

## 来源与许可

上游 [if-lensman/xiaoai-voice-bridge](https://github.com/if-lensman/xiaoai-voice-bridge)（MIT），思路参考 [rolazd/xiaoai-doubao](https://github.com/rolazd/xiaoai-doubao)。唤醒模型与推理库来自 sherpa-onnx / onnxruntime，各自许可见 `licenses/`。本项目同样以 MIT 发布，逐文件来源见 [PROVENANCE.md](PROVENANCE.md)。

非官方项目，按现状提供。刷机与提权风险自负；豆包语音服务的开通与费用由使用者自行承担。
