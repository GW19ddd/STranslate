# STranslate Linux

![STranslate Linux 界面](images/stranslate-linux.png)

Ubuntu 20.04 可用的原生翻译与 OCR 客户端，基于 GTK3 构建，独立于 Windows 版工程。

## 功能

- 接近 Windows 版的界面：顶部图标栏、上下卡片布局、语言切换行、结果卡片显示后端与耗时。
- 文本翻译：Google 备用接口、MyMemory、Microsoft Edge、Google 自动回退。
- 剪贴板翻译、区域截图 OCR、朗读、复制和历史记录。
- 系统托盘与全局热键；热键可以在设置中按键录制，也可以清空禁用。
- 配置保存在 `~/.config/stranslate-linux/`，历史记录保存在 `~/.local/share/stranslate-linux/history.db`。

## 安装

下载最新 Release 中的 `.deb` 包后安装：

```bash
sudo apt install ./stranslate-linux_0.3.9_all.deb
```

也可以从源码目录执行：

```bash
cd src/STranslate.Linux
chmod +x install.sh
./install.sh
```

安装后从应用菜单启动 `STranslate Linux`，或运行：

```bash
stranslate-linux
```

## 使用

- 输入文本后按 `Enter` 翻译，`Shift+Enter` 换行。
- 按 `Alt+D` 自动翻译剪贴板中的文字并弹出窗口。
- 点击顶部相机图标或按 `Ctrl+O` 选择屏幕区域进行 OCR。
- 结果卡片底部可朗读、复制或清空译文。
- 托盘菜单支持显示/隐藏窗口、翻译剪贴板、截图 OCR、历史、设置和退出。
- 顶部栏空白处可按住拖动窗口；顶部栏提供最小化按钮。
- 截图 OCR 会自动检查中文语言包，并尝试多种识别模式以减少乱码。
- 最近一次截图保存在 `~/.local/share/stranslate-linux/last_capture.png`，可用于核对框选区域。
- 右上角 `X` 会隐藏到托盘并保持后台运行；真正退出请使用托盘菜单的“退出”或 `Ctrl+Q`。

## 热键设置

打开“设置”，点击对应热键按钮后直接按下想要的组合键即可录热键：

- `Esc`：取消本次录制。
- `Backspace` 或“清除”按钮：禁用该热键。
- 保存后热键立即生效；空值表示不绑定全局热键。

默认热键：

| 热键 | 功能 |
| --- | --- |
| `Alt+D` | 翻译剪贴板 |
| `Ctrl+Alt+O` | 截图 OCR |
| `Ctrl+Alt+S` | 显示窗口 |

## 打包

```bash
cd src/STranslate.Linux
./build_deb.sh 0.3.9
```

生成的 `.deb` 文件位于当前目录。

## 已知限制

- 全局热键和截图 OCR 需要 X11 会话；Wayland 下请在登录界面选择“Ubuntu on Xorg”。
- 不包含插件市场、划词翻译、图片覆盖翻译、自动更新和 Windows 提权逻辑。
- 在线翻译需要联网；网络不可用时会显示最后一个后端的错误信息。

## 许可证

MIT
