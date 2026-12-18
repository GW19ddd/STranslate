# STranslate Linux

Ubuntu 20.04 可用的原生翻译与 OCR 客户端。该版本独立于原有 WPF 工程，不修改 Windows 版代码。

## 功能

- 接近 Windows 版的界面：顶部图标栏、上下卡片布局、语言切换行、结果卡片显示后端与耗时。
- 文本翻译：Google 备用接口、MyMemory、Microsoft Edge、Google 自动回退。
- 划词翻译：鼠标选中文本后按全局热键（默认 `Alt+D`），读取 X11 PRIMARY 选区并弹窗翻译。
- 剪贴板翻译：托盘菜单或全局热键触发。
- 截图 OCR：X11 区域截图 + 本地 Tesseract 识别。
- 系统托盘：显示/隐藏窗口、翻译选中文本、翻译剪贴板、截图 OCR、历史、设置、退出。
- 顶部栏空白处可按住拖动窗口；顶部栏提供最小化按钮。
- 截图 OCR 会检查中文语言包并尝试多种识别模式，减少乱码或识别失败。
- 最近一次截图保存在 `~/.local/share/stranslate-linux/last_capture.png`，可用于核对框选区域。
- 右上角 `X` 隐藏到托盘并保持后台运行；真正退出请使用托盘“退出”或 `Ctrl+Q`。
- 全局热键：默认 `Alt+D` 划词翻译（鼠标选中的文本）、`Alt+Shift+D` 翻译剪贴板、`Ctrl+Alt+O` 截图 OCR、`Ctrl+Alt+S` 显示窗口；可在设置中按键录制或清空禁用。
- 配置与历史：JSON 配置保存在 `~/.config/stranslate-linux/`，历史记录保存在 `~/.local/share/stranslate-linux/history.db`。

## 安装

在 Ubuntu 20.04 上执行：

```bash
cd src/STranslate.Linux
chmod +x install.sh
./install.sh
```

安装后可从应用菜单启动 `STranslate Linux`，或直接运行：

```bash
stranslate-linux
```

也可以生成并安装 `.deb` 包：

```bash
./build_deb.sh 0.3.9
sudo apt install ./stranslate-linux_0.3.9_all.deb
```

卸载：

```bash
sudo apt remove stranslate-linux
```

## 系统依赖

安装脚本会自动安装：

- `python3-gi`、`gir1.2-gtk-3.0`、`gir1.2-appindicator3-0.1`、`gir1.2-keybinder-3.0`
- `python3-requests`、`python3-xlib`
- `tesseract-ocr`、`tesseract-ocr-chi-sim`

## 快捷键

| 快捷键 | 功能 |
| --- | --- |
| `Enter` | 翻译当前输入（`Shift+Enter` 换行） |
| `Ctrl+O` | 截图 OCR |
| `Ctrl+Shift+C` | 复制译文 |
| `Ctrl+Q` | 退出 |
| `Alt+D` | 划词翻译（全局，X11）：读取鼠标选中的文本 |
| `Alt+Shift+D` | 翻译剪贴板（全局，X11） |
| `Ctrl+Alt+O` | 截图 OCR（全局，X11） |
| `Ctrl+Alt+S` | 显示窗口（全局，X11） |

## 设置热键

在“设置”中点击对应热键按钮，然后直接按下想要的组合键：

- `Esc` 取消本次录制。
- `Backspace` 或“清除”按钮禁用该热键。
- 保存后空值表示不绑定全局热键。

## 已知限制

- 全局热键和截图 OCR 需要 X11 会话；如果使用 Wayland，请在登录界面选择“Ubuntu on Xorg”。
- 不包含 Windows 版插件市场、图片覆盖翻译、划词翻译、自动更新和 Windows 提权逻辑。
- 在线翻译需要联网；网络不可用时会显示最后一个后端的错误信息。
