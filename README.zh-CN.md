# SayItForMe

[English](README.md)

SayItForMe 是一款常驻 Windows 托盘的游戏语音工具。两种模式都用 `Alt` 录音。复读模式会识别并合成原话；指令模式会把「帮我鼓励一下队友」之类的指令交给 DeepSeek，生成适合在队伍语音里说的短句。听到合成就绪音后，按住 `V` 开麦，听到播放结束音再松手。

## 获取 API Key

- **MiniMax** 用于语音识别和合成。登录后创建密钥，并在软件设置里选择与密钥对应的站点。[MiniMax 国内站密钥页](https://platform.minimax.cn/console/keys) · [MiniMax 国际站密钥页](https://platform.minimax.io/console/keys)
- **DeepSeek** 用于指令模式。登录开放平台，在 API Keys 页面创建密钥。[DeepSeek 密钥页](https://platform.deepseek.com/api_keys)

## 使用

1. 解压 Windows 发布 ZIP，双击 `SayItForMe.exe`。从源码运行时，双击 `run.bat`。首次启动会打开设置。再次启动会打开已运行实例的设置。
2. 在设置里填写 MiniMax API Key，也可以通过环境变量 `MINIMAX_API_KEY` 提供。选好麦克风、输出设备、模型和音色，点击「保存并应用」。
3. 在托盘菜单或设置的「录音模式」里选「复读」或「指令」。按住 `Alt` 录音，松开后按所选模式处理。按下 `V` 开始播放，再按一次可停止。在游戏里请一直按住 `V` 开麦，听到播放结束音再松手。按 `Esc` 可以取消录音或处理，也可丢弃已合成的语音。

关闭设置窗口后，程序继续在托盘运行。托盘菜单提供打开设置、测试提示音和退出。

要用粤语，在「声音」里选「粤语 · 温柔女声」或「粤语 · 俏皮男声」并保存。选中后会启用粤语识别和合成，指令模式也会请 DeepSeek 生成粤语口语。

取消后，已发出的请求仍需等它返回，结果会丢弃。等待期间可以继续录音，程序只保留最新一段待处理录音。

输出可以选「自动选择」「系统默认」或指定设备。自动选择优先使用 VB-CABLE，其次使用系统默认。指定设备断开时，托盘会提示重新连接或重选设备。

## 指令模式

填写 DeepSeek API Key（也可设 `DEEPSEEK_API_KEY`），再点击「保存并应用」。切到「指令」后，按住 `Alt` 说指令，例如「帮我鼓励一下队友」。松开后，程序把识别文字交给 DeepSeek 生成短句，再用 MiniMax 合成。生成失败会在托盘提示，可按 `Esc` 取消。录音期间切换模式会从下一段录音生效。

## 通过 VB-CABLE 发送到游戏语音

1. 在设置里点「一键安装 VB-CABLE 虚拟声卡」，也可以从官网下载 Windows 安装包，再点「从本地安装包」选择 ZIP 或解压后的安装程序。按安装向导操作后重启 Windows。[VB-CABLE 官方下载页](https://vb-audio.com/Cable/) · [下载 VBCABLE_Driver_Pack46.zip](https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip)
2. 工具的输入选真实麦克风，输出选 `CABLE Input`。如需自己听到合成结果，勾选本地监听。
3. 游戏的麦克风选 `CABLE Output`，游戏内的按住说话键与本工具的播放键设成同一个键。将 Windows 的默认播放设备设为自己的耳机或扬声器，播放结束提示音走这个设备。

## 源码和排查

配置位于 `%APPDATA%\SayItForMe\config.json`。如果新版还没有配置文件，程序会读取旧版设置，保存时写到新目录。日志也在新目录，记录处理阶段、耗时和错误，省略识别原文。`log.txt` 和轮换备份 `log.1.txt` 各最多保留 512 KiB。

```powershell
python -m pip install numpy sounddevice pystray pillow
python bg_app.py
python bg_app.py --selftest
python bg_app.py --mock --fake-mic --sim-flow
```

重新打包并运行发版检查：

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm SayItForMe.spec
powershell -NoProfile -File .\check-release.ps1
```

## 开源许可

SayItForMe 的源码采用 [MIT 许可证](LICENSE)。第三方组件适用各自的许可证。
