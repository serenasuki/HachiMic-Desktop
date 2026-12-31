<div align="center">
  <img src="HachiMic/web/art/gemini/avatar.png" width="120" height="120" alt="HachiMic 配音工作室图标" />
  <h1>HachiMic 配音工作室 · Windows 桌面版</h1>
  <p>基于开源项目 <a href="https://github.com/Hajimi0721owo/HachiMic">Hajimi0721owo/HachiMic</a> 打造的开箱即用 Windows 独立桌面客户端</p>
  <p>
    <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-6366f1?style=flat-square" alt="Windows 10/11 x64" />
    <img src="https://img.shields.io/badge/License-Apache%202.0-10b981?style=flat-square" alt="Apache-2.0" />
    <img src="https://img.shields.io/badge/Upstream-HachiMic%20v0.4.0-8b5cf6?style=flat-square" alt="Upstream HachiMic v0.4.0" />
  </p>
</div>

---

## ✨ 这是什么？

**HachiMic 配音工作室 · 桌面版** 是为普通 Windows 用户准备的本地 AI 配音桌面客户端：无需折腾命令行、不用手动装 Python 或配置显卡环境，安装后跟着引导点几下就能在本地离线合成高质量配音与克隆音色。

### 主要特点

- **一键安装，零命令行门槛**：提供标准中文 `.exe` 安装程序（约 12.7 MB），支持自定义安装路径、独立卸载程序与便携删除；打开软件后内置 **硬件体检与一键安装向导**，自动补齐运行库、Python、PyTorch、FFmpeg 与模型权重。
- **全平台显卡 & 轻薄本支持**：除 NVIDIA CUDA 1.7B / 0.6B 方案外，内置原生 **Vulkan 显卡检测与 GGML Q8 量化引擎**——**AMD 独显/核显、Intel 核显/锐炫** 可直接调用 Vulkan 显卡加速，无独显轻薄本亦可选 **GGML Q8 CPU 极速版**（免装 2.5 GB PyTorch、仅 1.3 GB、比传统 PyTorch CPU 快约 5 倍）。
- **国产高速镜像 & 断点续传**：内置 ModelScope、`hf-mirror`、南京大学/阿里云/清华源等多路回退下载通道，实时显示已下载 MB 与当前网速，中途断网可断点续传。
- **自动保存与 MP3 直出**：顶部工具栏可直接指定配音自动保存目录、一键切换 `WAV / MP3` 自动导出格式；自动清洗中文文件名并防重名覆盖，播放器内置 **「存为 MP3」** 与 **「定位文件」**（在资源管理器中高亮选中文件，方便直接拖进剪映/微信）。
- **原生桌面体验 & 后台托盘**：基于 WebView2 原生窗口（无黑框终端），点关闭 `×` 支持选择 **「最小化至托盘」** 或 **「退出应用」** 并可记住选择；最小化后后台可继续生成配音并在完成时气泡通知。
- **贴心资源管理**：设置页（右上角小齿轮）和硬件体检弹窗内均提供 **最大显存占用上限滑块**（超限时自动安全切换 CPU）、**精确硬链接识别的清理安装缓存**、**SenseVoice 听写与核对读音组件一键安装**、以及 **一键复制脱敏诊断报告**。
- **双通道自动更新 & 一键回滚**：内置更新中心，同时追踪 **本客户端本体** 与 **上游 `Hajimi0721owo/HachiMic` 核心** 的新版本；支持检测到客户端新版时自动弹窗提示及勾选自动更新，升级前自动备份旧版，完整保留主题、导出目录、音色、配音与模型缓存，支持一键回滚。
- **双主题与互动看板**：提供浅色 **「云梦浅紫」** 与暗色 **「深空星夜」** 双主题，以及右下角可随时折叠的动态小看板。

---

## 🚀 普通用户安装指南（推荐）

> **无需安装 Python / Git / CUDA 工具包**，一台刚买来的 Windows 10/11 电脑也可以直接装！

1. 点击本页面右侧的 **[Releases（发行版）](https://github.com/serenasuki/HachiMic-Desktop/releases/latest)**，下载最新版的 **`HachiMic-Desktop-Setup.exe`**（或页面顶部最新版 `.exe` 安装程序）。
2. 双击运行安装程序，按中文向导完成安装（建议安装在空间充足的磁盘，如 D 盘；Vulkan / GGML 轻薄本方案仅需约 3 GB，CUDA 方案建议预留 10～13 GB）。
3. 双击桌面的 **「打开 HachiMic 配音工作室」** 启动客户端。
4. 首次使用点击顶部 **「✦ 硬件体检」**：
   - 软件会自动检测你的 NVIDIA / AMD / Intel 显卡、Vulkan 驱动、显存与内存，并自动勾选最合适的模型方案；
   - 下载通道保持默认的 **「国内高速通道（ModelScope / hf-mirror）」**，点击 **「✦ 按所选方案一键配置」** 等待完成即可开始配音！

---

## 💻 硬件配置参考

| 推荐方案 | 对应底层模型 | 硬件要求 | 特点说明 |
| :--- | :--- | :--- | :--- |
| **旗舰高音质版（CUDA 1.7B）** | `Qwen3-TTS-12Hz-1.7B-Base` | NVIDIA 独显 ≥ 8 GB 显存 | 音色还原度与情感表现最好，推荐 8G+ N 卡选择 |
| **均衡推荐版（CUDA 0.6B）** | `Qwen3-TTS-12Hz-0.6B-Base` | NVIDIA 独显 ≥ 6 GB 显存 | N 卡通用稳健方案，支持 CUDA Graph 与流式预览 |
| **A卡 / 核显加速版（Vulkan 0.6B Q8）** | `Qwen3-TTS-12Hz-0.6B-Base (GGUF Q8_0)` | AMD 独显/核显、Intel 核显/锐炫或任意 Vulkan 显卡 | 免装 PyTorch、仅 1.3 GB，内置新版常驻热加载引擎（空闲 5 分钟自动释放显存），短句约 1～2 秒出声，A 卡、核显与老 N 卡强烈推荐 |
| **轻薄本极速版（GGML CPU 0.6B Q8）** | `Qwen3-TTS-12Hz-0.6B-Base (GGUF Q8_0)` | 任意 x64 CPU + ≥ 6 GB 内存 | 免装 PyTorch、仅 1.3 GB，比传统 PyTorch CPU 快约 5 倍，无独显轻薄本首选 |

> 💡 **小提示**：首次点击「生成配音」时需要先把模型加载到显存/内存（显卡约 10～20 秒，纯 CPU 约 30～50 秒），加载完成后后续生成会快很多。

---

## ❓ 常见问题

- **Windows Defender / 杀毒软件提示“未知发布者”怎么办？**
  开源个人打包的程序没有购买商业代码签名证书，首次运行可能弹出 Windows SmartScreen 提示，点击 **「更多信息」 → 「仍要运行」** 即可。本项目全部源码公开可查。
- **声音组件里的 SenseVoice 显示未安装怎么装？**
  点右上角 **小齿轮（设置）**，找到 SenseVoice 一行直接点击 **「✦ 一键安装」**（约 228 MB，支持断点续传），装完后自动启用。
- **配音时想顺便玩游戏或跑其他显卡软件，显存不够怎么办？**
  在 **右上角小齿轮** 或 **「✦ 硬件体检」** 里拖动 **「最大显存占用上限」** 滑块即可限制本软件的最大显存使用量。
- **如何彻底卸载？**
  两种方式均可：在 Windows「设置 → 应用」里正常卸载，或直接删除安装文件夹；卸载时会自动询问是否保留你生成的配音成品与模型文件。

---

## 🎙️ 进阶：配合 Codex 使用原项目自动朗读

本桌面版完整保留了上游 `HachiMic` 的全部本地接口（`/api/reading`、`/api/instance`）与 [HachiMic/examples/codex_voice.py](HachiMic/examples/codex_voice.py) 脚本。如果你正在使用 Codex，可以直接按原项目文档 [HachiMic/docs/codex-voice.md](HachiMic/docs/codex-voice.md) 启用自动朗读，只需注意将以下两处路径对齐到桌面版的便携目录（假设安装目录为 `D:\HachiMic`）：

1. **保持本桌面客户端在运行状态**（最小化到右下角托盘即可，默认监听 `127.0.0.1:8794`）。
2. **对齐 `VOICE_HOME` 与 Python 路径**：
   - Python 路径：`D:\HachiMic\venv-qwen\Scripts\python.exe`
   - 数据目录环境变量：`VOICE_HOME=D:\HachiMic\hachimic-home`（默认端口 `VOICE_PORT=8794`）

**前台监听示例（PowerShell，在 Codex 项目根目录执行）：**

```powershell
$env:VOICE_HOME = "D:\HachiMic\hachimic-home"
$env:VOICE_PORT = "8794"
& "D:\HachiMic\venv-qwen\Scripts\python.exe" -I -B "D:\HachiMic\HachiMic\examples\codex_voice.py" listen --resident --stream
```

**项目 `.codex/hooks.json` 中 `Stop` 命令示例：**

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "cmd /c \"set VOICE_HOME=D:\\HachiMic\\hachimic-home&& set VOICE_PORT=8794&& \"D:\\HachiMic\\venv-qwen\\Scripts\\python.exe\" -I -B \"D:\\HachiMic\\HachiMic\\examples\\codex_voice.py\" event\"",
            "timeout": 10
          }
        ]
      }
    ]
  }
}
```

> 详细安全规则（`朗读：` 前缀、单行 240 字限制与 15 分钟授权机制）请直接查阅 [HachiMic/docs/codex-voice.md](HachiMic/docs/codex-voice.md)。

---

## 🛠 开发者：从源码运行与打包

如果你想自己修改代码或自行打包 `.exe` 安装程序：

```powershell
# 1. 克隆本仓库
git clone https://github.com/serenasuki/HachiMic-Desktop.git
cd HachiMic-Desktop

# 2. 双击运行「一键安装与体检.bat」自动初始化便携环境
.\一键安装与体检.bat

# 3. （可选）重新编译无黑框启动器与 Inno Setup 6 安装包
#    需提前安装 Inno Setup 6，产物将输出至 dist\HachiMic配音工作室_安装程序.exe
powershell -ExecutionPolicy Bypass -File .\installer\build_installer.ps1
```

---

## 📜 开源协议与致谢

- 本项目遵循 **[Apache License 2.0](LICENSE)** 开源协议，详细修改与第三方声明见 **[NOTICE](NOTICE)**。
- 核心语音引擎、预设参考音色及基础 Web 界面来自上游开源项目 **[Hajimi0721owo/HachiMic](https://github.com/Hajimi0721owo/HachiMic)**（Apache-2.0），向原作者致谢！原项目预设音频使用条款保留在 [HachiMic/presets/LICENSE.md](HachiMic/presets/LICENSE.md)。
- 底层语音模型与听写组件分别使用开源的 **Qwen3-TTS**、**[Serveurperso/Qwen3-TTS-GGUF](https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF)**（Apache-2.0）、**[ServeurpersoCom/qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp)**（MIT / 社区 Windows Vulkan 预编译包来自 [fr4j4/qwen-tts-cpp-server](https://github.com/fr4j4/qwen-tts-cpp-server)，Apache-2.0）与 **SenseVoice (sherpa-onnx)**。
- 桌面小看板与头像的发型、配色视觉灵感致谢博主 **@ZipZipPipe**（本项目完全开源免费、非商业用途；如涉及权益问题请联系我们第一时间替换）。
