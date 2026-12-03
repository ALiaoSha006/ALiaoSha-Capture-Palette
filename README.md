# ALiaoSha-Capture-Palette

一款轻量的屏幕取色与截图工具。

支持单点/区域平均取色；有色卡记录功能，可做双色对比；框选截图，可标注；截图保存并复制到剪贴板。

## 功能

- **取色**：单点 / 区域平均取色，实时显示 RGB（红绿蓝）、HSL（色相、饱和度、亮度）与 HEX（十六进制色值）；可自定义取色快捷键，默认 `Alt+C`。
- **色卡**：吸取的颜色自动记录，最多 4 行（每行 6 个），关闭软件后保留；可锁定，拖到垃圾桶删除。
- **对比**：色卡拖到对比区做双色对比，显示带方向的 RGB / HSL 调整量。
 <p align="center">
  <img src=".Screenshot/001.png" width="400">
</p>


- **截图**：`Alt+Z` 框选截图，可用矩形、圆形、箭头、绘画、涂抹马赛克、文字标注，支持置顶；可选保存路径（默认 `C:\Users\用户名\Pictures\ALS_PIC`），确认后自动保存并复制到剪贴板。
<p align="center">
  <img src=".Screenshot/003.png" width="400">
</p>


- **后台热键**：取色与截图使用系统级全局快捷键，切换到其他软件也能触发。
<p align="center">
  <img src=".Screenshot/002.png" width="400">
</p>

## 运行

**方式一：直接使用 exe（无需安装 Python）**&#8203;

**Windows x64（v1.1.0）**&#8203;：[点击下载](https://github.com/ALiaoSha006/ALiaoSha-Capture-Palette/releases/download/v1.1.0/ALiaoSha-Capture-Palette.exe)

运行 `ALiaoSha-Capture-Palette.exe`。

**方式二：从源码运行（需要 Python 3.10+）**

```bash
pip install -r requirements.txt
python main.py
```

## 构建 exe

```bash
pip install -r requirements.txt
python build.py
```

生成的 exe 输出到桌面的 `ALIAOSHA` 文件夹。

## 文件说明

| 文件 | 说明 |
| --- | --- |
| `main.py` | 主程序源码 |
| `build.py` | PyInstaller 打包脚本 |
| `requirements.txt` | 依赖列表 |
| `logo.png` / `about_logo.png` / `icon.png` / `icon.ico` | 软件图标资源，请自行准备 |
| `LICENSE` | 许可证（MIT） |

## 许可证（License，开源授权协议）

本项目采用 **MIT 许可证**，你可以自由使用、复制、修改、合并、发布、分发本软件，**但必须保留版权声明和许可声明**（保留作者名字，不可删掉）。

软件按「原样」提供，不附带任何担保（warranty，质量保证）。详情见 [LICENSE](LICENSE) 文件。

## 作者

ALiaoSha

 <p align="center">
  <img src=".Screenshot/004.png" width="400">
</p>
