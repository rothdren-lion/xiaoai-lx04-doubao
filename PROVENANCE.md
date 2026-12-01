# 来源说明

本仓库是 [if-lensman/xiaoai-voice-bridge](https://github.com/if-lensman/xiaoai-voice-bridge) v0.1.0（MIT）的二次改造。上游代码保留原版权与许可（`LICENSE`、`THIRD_PARTY_NOTICES.md`、`licenses/`），本文只区分"上游原样"与"本项目改动/新增"，避免混淆作者归属。

## 上游原样（未改动）

设备端：`screen/VoiceService.java` 的骨架、`screen/ConversationActivity.java`、`screen/BootReceiver.java`、`screen/StateReceiver.java`、`android/KwsEngine.java`、`android/PcmPlayer.java`、`android/UiBridge.java`、`android/SpeechSession.java`、`kws_bridge.cpp`、原生库与唤醒模型。

中转端：`transport.py`（帧协议）、`pcm.py`（采样转换）、`screen_text.py`（字幕）、`session_policy.py`、`healthcheck.py`、`setup_relay.py`、`install_terminal.py`、`build_config.py`、`build_kws.py`、`build_runtime.py`、`build_screen.py`、`fetch_kws.py`、`compose.yaml`、`Dockerfile`，以及 `test_pcm.py`、`test_screen_text.py`、`test_session_policy.py`、`test_setup_relay.py`、`test_transport.py`。

## 本项目改动（保留上游文件，改了内容）

| 文件 | 改动摘要 |
|---|---|
| `screen/ControlServer.java` | 新增（上游无此文件），324 行：令牌鉴权、`/status`、`/volume/*`、`/play`、`/stop`、`/home`、`/launch`、`/info`、`/sh`、`/music/*` |
| `screen/VoiceService.java` | 3 处：`ControlServer.start(this)`、异常打印 cause、`exported="true"` 配套 |
| `screen/AndroidManifest.xml` | 2 处：`HOME` 意图过滤器、`MODIFY_AUDIO_SETTINGS` |
| `android/WakeEndpoint.java` | 32 行：静音门控（能量阈值跳过推理）、唤醒提示音、`DoubaoTiming` 计时打点 |
| `android/AudioEndpoint.java` | 3 行：`relay_ready` / `first_pcm` 计时打点 |
| `cloud.py` | 60 行：HA 状态缓存、`readings()` 读数段、提示词拼装 |
| `relay.py` | 49 行：握手后提前发 `ready`、转写文本触发 HA/音乐动作、耗时上报 |
| `host_service.py` | 21 行：拉起音乐库服务（18880） |

## 本项目新增

`screen/MusicPlayer.java`（198 行，MediaPlayer 播放 + 队列）、`ha.py`（136 行，HA REST 与实体索引）、`assist.py`（145 行，中文意图解析）、`music.py`（216 行，曲库索引与 ffmpeg 转码）、`music_http.py`（140 行，18880 HTTP 流）、`device.py`（50 行，反向调音箱 `:18879`）、`test_music.py`、`test_assist.py`。

仓库外的运维件同样是本项目写的：`deploy_speaker.sh`、`watch_speaker.sh`、`.107` 上的 `xiaoai-relay.service`、`AGENTS.md`、`docs/`、架构图、博客正文。

## 架构思路的来源

- 半双工、本地唤醒词、云端 O2/duplex 会话布局：来自上游 README 与 [rolazd/xiaoai-doubao](https://github.com/rolazd/xiaoai-doubao)
- "LX04 裸 ALSA 拿不到麦克风数据、只能走 Android 音频框架"：本项目在实机（LX04）上实测得出，上游未覆盖 LX04
- HA 接管、音乐库、保活三重兜底、系统组件停用：本项目实测与实现
