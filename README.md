# ALiaoSha-Capture-Palette

一款轻量的屏幕取色与截图工具（screen color picker & screenshot tool）。

支持单点 / 区域平均取色；有色卡记录功能，可做双色对比；框选截图，可标注；截图保存并复制到剪贴板（clipboard）。

本项目为作者独立设计、独立编写的实现（independent implementation），源码开放，仅供学习与交流。

## 功能（Features）

- **取色（color picking）**：单点 / 区域平均取色，实时显示 RGB（红绿蓝）、HSL（色相、饱和度、亮度）与 HEX（十六进制色值）；可自定义取色快捷键，默认 `Alt+C`。
- **色卡（color swatches）**：吸取的颜色自动记录，最多 4 行（每行 6 个），关闭软件后保留；可锁定，拖到垃圾桶删除。
- **对比（comparison）**：色卡拖到对比区做双色对比，显示带方向的 RGB / HSL 调整量。
  <p align="center">
    <img src=".Screenshot/001.png" width="400">
  </p>
- **截图（screenshot）**：`Alt+Z` 框选截图，可用矩形、圆形、箭头、绘画、涂抹马赛克（mosaic）、文字标注，支持置顶（always on top）；可选保存路径（默认 `C:\Users\用户名\Pictures\ALS_PIC`），确认后自动保存并复制到剪贴板。
  <p align="center">
    <img src=".Screenshot/003.png" width="400">
  </p>
- **后台热键（global hotkey）**：取色与截图使用系统级全局快捷键（system-wide hotkey），切换到其他软件也能触发。
  <p align="center">
    <img src=".Screenshot/002.png" width="400">
  </p>

*以上截图来自本软件的实际构建与运行效果（build & running result），仅用于说明界面布局与功能。*

## 运行（Run）

**方式一：直接使用 exe（无需安装 Python）**

运行已发布的可执行文件（executable file）。

**方式二：从源码运行（需要 Python 3.10+）**

```bash
pip install -r requirements.txt
python main.py
```

## 构建 exe（Build executable）

```bash
pip install -r requirements.txt
python build.py
```

生成的 exe 输出到桌面的 `ALIAOSHA` 文件夹。构建脚本为 PyInstaller 配置，仅用于把本项目源码打包成可执行文件。

## 文件说明（Files）

| 文件 | 说明 |
| --- | --- |
| `main.py` | 主程序源码 |
| `build.py` | PyInstaller 打包脚本 |
| `requirements.txt` | 依赖列表 |
| `logo.png` / `about_logo.png` / `icon.png` / `icon.ico` | 软件图标资源 |
| `ding.wav` | 截图提示音，由代码合成的原创音效（original synthesized sound） |
| `.Screenshot/` | 软件界面与运行效果截图 |
| `LICENSE` | 本项目许可证（MIT） |

## 许可证（License）

本项目源码采用 **MIT License**（宽松开源许可证），详见 [LICENSE](LICENSE)。你可以自由使用、复制、修改、合并、发布、分发本软件，但必须保留版权声明和许可声明（copyright notice and permission notice）。

本项目为作者独立编写的实现，未使用第三方应用的源码或素材（no third-party application source code or assets are used）。界面截图与音效均为本软件自身生成。

软件按「原样」提供，不附带任何担保（warranty，质量保证）。

### 第三方依赖（Third-party dependencies）

本项目依赖以下第三方库，它们各自遵循自己的许可证，本项目仅作调用，未修改其源码。分发或商用时请遵守对应许可证：

| 组件 | 许可证 | 说明 |
| --- | --- | --- |
| PyQt5 | GPL v3 / 商业许可证（commercial license） | GUI 库，通过 pip 安装，不随本项目分发其源码 |
| Pillow | HPND 许可证 | 图像处理库 |
| PyInstaller | GPL v2+ 加例外条款（with exception） | 打包工具，仅在开发时使用 |

> 说明：PyQt5 采用 GPL v3 或商业许可证。本项目以源码形式发布，用户信息见其官方文档；如需闭源商业分发，请自行评估是否改用 LGPL 授权的 PySide，或购买 PyQt 商业授权。

## 作者（Author）

ALiaoSha

<p align="center">
  <img src=".Screenshot/004.png" width="400">
</p>
