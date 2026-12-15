# SayItForMe

[简体中文](README.zh-CN.md)

**An AI voice proxy for game chat.** Tell it what you want to say, then hold a key to say it to your team.

For example, switch to **Instruction** mode, then hold **Alt** and say “Encourage my teammates.” DeepSeek turns that instruction into a short line such as “We’ve got this. Stick together and let’s win the next round.” MiniMax synthesizes the line, and you choose when to play it. In **Repeat** mode, the same key records what you want repeated.

## Get your API keys

- **MiniMax** is required for speech recognition and synthesis. Sign in and create a key on the platform that matches the region selected in the app. [MiniMax China](https://platform.minimax.cn/console/keys) · [MiniMax International](https://platform.minimax.io/console/keys)
- **DeepSeek** is required in Instruction mode. Sign in and create a key in the API console. [DeepSeek API Keys](https://platform.deepseek.com/api_keys)

## Quick start

1. On Windows, extract the release ZIP and run `SayItForMe.exe`. From the source checkout, run `run.bat` or follow the source instructions below. In the app settings, enter a MiniMax API key or set `MINIMAX_API_KEY`. Select your real microphone and your preferred voice.
2. For team chat, install VB-CABLE and restart Windows. Select `CABLE Input` as this app’s output, and select `CABLE Output` as the microphone in your game. Keep your headphones or speakers as the Windows default output so you can hear the app’s cues. [VB-CABLE official download page](https://vb-audio.com/Cable/) · [Download VBCABLE_Driver_Pack46.zip](https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip)
3. Choose **Repeat** (`复读`) or **Instruction** (`指令`) under **Recording mode** (`录音模式`) in the tray menu or settings. In either mode, hold **Alt** to record and release it to process what you said. In Instruction mode, add a DeepSeek API key or set `DEEPSEEK_API_KEY`. DeepSeek receives the transcribed instruction. A mode change applies from the next recording.
4. When the ready cue sounds, hold **V** to play the line into team chat. Set the game’s push-to-talk key to match and release it when you hear the end cue. Press **Esc** to discard the current recording, pending request, or synthesized line.

Close the settings window to keep the app running in the Windows system tray. Right-click the tray icon to reopen settings or exit.

To speak Cantonese, choose one of the two `粤语` voices under Sound (`声音`) and save. The app uses Cantonese recognition and synthesis, and requests spoken Cantonese from DeepSeek in Instruction mode.

## Run from source

Use Python 3.10 or later on Windows.

```powershell
python -m pip install numpy sounddevice pystray pillow
python bg_app.py
python bg_app.py --selftest
```

To build `dist\SayItForMe.exe`, install PyInstaller and run:

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm SayItForMe.spec
powershell -NoProfile -File .\check-release.ps1
```

Settings are stored in `%APPDATA%\SayItForMe\config.json`. If no new settings file exists, SayItForMe reads the previous version's settings and writes them to the new location when you save. Logs are in the new folder and omit recognized speech and generated lines.

## License

SayItForMe source code is licensed under the [MIT License](LICENSE). Third-party components are licensed under their own terms.
