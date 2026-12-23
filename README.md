<p align="center">
  <img src="assets/taomu_256.png" width="92" height="92" alt="桃牧投稿追踪图标">
</p>

<h1 align="center">桃牧投稿追踪 / Taomu Manuscript Tracker</h1>

<p align="center">
  面向科研工作者的跨平台桌面投稿状态追踪软件，原生支持 Windows 与 macOS，提供多平台自动轮询、本机加密存储、后台常驻与桌面/邮件状态变更提醒。
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-245C4F.svg" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS-C85A3A.svg" alt="Windows and macOS">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3B6EA5.svg" alt="Python 3.11+">
</p>

## 赞助推荐

- **Taomu 海外API中转站**：[taomu.xyz](https://taomu.xyz)
- **Taomu 视频生成网站**：[aivideo.taomu.xyz](https://aivideo.taomu.xyz)

---

## 简介

桃牧投稿追踪是桃牧科研生态下的开源桌面应用，支持 Windows 10/11 与 macOS 12 及以上系统。它将分散在不同出版社与会议系统中的论文投稿状态汇总到统一的本地桌面看板中。软件在后台按设定频率检查状态变化，第一时间发送系统桌面通知和邮件提醒，并完整记录每篇稿件的状态时间线。

全部会话与投稿记录仅保存在本机。软件采用零密码网页登录设计，不在界面内收集、存储或自动填写任何期刊邮箱与密码。所有登录均在弹出的真实官方网页中完成，不依赖云端中转服务器。

## 核心特性

- 跨平台原生桌面体验：基于 PyQt6 构建，原生支持 Windows 与 macOS Apple Silicon / Intel 架构，提供浅色暖纸与深炭护眼双主题、单实例窗口唤醒，以及系统托盘或顶部菜单栏常驻。
- 多平台适配器架构：内置 11 个学术投稿平台适配器与专属出版社图标，涵盖主流期刊、顶会、预印本与通用投稿网页。
- 免额外浏览器内核体积：自动复用本机已安装的 Google Chrome 或 Microsoft Edge 持久会话，也可按需切换至 Playwright Chromium。
- 零密码纯网页登录：点击出版社卡片直接弹出真实官方网页登录，兼容邮箱、ORCID、高校 SSO 与双因素认证，登录进入稿件页后实时导入同步。
- 状态变更桌面与邮件双提醒：检测到稿件进入 `With Editor`、`Under Review`、`Decision`、`Revision` 或 `Accepted` 等状态时，立即推送桌面通知与邮件提醒。邮件通道内置 Resend 免费 HTTPS API 与 QQ、163、Gmail、Outlook SMTP 预设。
- 清晰邮件卡片、返修截稿 7 天预警与状态时间线：邮件标题直接展示期刊缩写、状态跃迁与论文题名前缀，正文包含期刊全称、稿件号、初次投稿时间、已投稿天数、状态更新时间、回复截稿时间与审稿进度；返修稿件进入截稿前 7 天（可自定义 1 至 30 天）自动触发看板预警条、桌面通知与阶梯防刷屏邮件预警；支持一键导出 Markdown 汇报文档及 AES-256-GCM 加密备份迁移。
- 严格只读访问：软件只读取作者稿件列表页与公开状态接口，不执行任何投稿、修改或撤稿操作。

## 支持平台

| 平台类别 | 适配器名称 | 覆盖范围与接入方式 |
| --- | --- | --- |
| 主流期刊系统 | IEEE Author Portal | 新版 IEEE Author Portal 统一投稿看板，网页登录一次后自动后台同步 |
| 主流期刊系统 | ScholarOne | IEEE TPAMI、TNNLS、TII、TMI 及 Wiley、Taylor & Francis 等 ScholarOne 站点 |
| 免登录直查 | Elsevier 追踪链接 | 粘贴投稿确认邮件中的 Track your submission 链接或 UUID，自动解析审稿邀请、接受与完成数量 |
| 主流期刊系统 | Editorial Manager | Springer、Elsevier、PLOS、Cell Press 等 Editorial Manager 期刊站点 |
| 主流期刊系统 | Springer Nature SNAPP | Nature 系列、Scientific Reports 与 BMC 全系新投稿门户 |
| 主流期刊系统 | MDPI SuSy | Sensors、Applied Sciences、Remote Sensing 等 MDPI 全系期刊 |
| 主流期刊系统 | Wiley Research Exchange | Advanced Science、Advanced Functional Materials 等 Wiley 新门户 |
| 控制与机器人 | PaperCept 与 IFAC PaperPlaza | IEEE TAC、TCST、L-CSS、CDC、ACC、ICRA、IROS 及 Automatica |
| 顶会与预印本 | OpenReview | 输入 Author Profile ID 或 Forum ID 追踪 ICLR、NeurIPS、ICML 等会议稿件 |
| 顶会与预印本 | arXiv | 输入 arXiv 编号列表，自动监测版本更新与录用备注变化 |
| 通用扩展 | 通用投稿网站 | 自动启发式提取任意 OJS、eJournalPress、中文采编系统及高校期刊网页的稿件表格 |
| 离线管理 | 手动添加稿件 | 适合无在线追踪页的会议或特刊，支持手动维护状态并生成完整时间线 |

## 快速开始

### Windows 安装

1. 前往本仓库的 Releases 页面下载 `TaomuManuscriptTracker-vX.Y.Z-win64.zip`。
2. 解压至本地任意目录，双击 `TaomuManuscriptTracker.exe` 启动。
3. 进入左侧「平台与账号」，点击需要追踪的出版社卡片并在弹出的网页中完成登录。

Windows 版会在可执行文件同级目录自动创建 `data` 文件夹，用于保存本地加密数据库与独立浏览器会话。关闭窗口默认最小化到右下角系统托盘，右键托盘图标可彻底退出。

### macOS 安装

1. 前往 Releases 页面按芯片架构下载对应安装包：
   - Apple Silicon（M1 / M2 / M3 / M4）：`TaomuManuscriptTracker-vX.Y.Z-macos-arm64.dmg`
   - Intel Mac：`TaomuManuscriptTracker-vX.Y.Z-macos-x64.dmg`
2. 双击打开 `.dmg` 镜像，将 `TaomuManuscriptTracker.app` 拖入右侧 `Applications` 文件夹。
3. 建议本机安装 Google Chrome 或 Microsoft Edge，用于真实网页登录与会话保持。

> 首次打开提示说明：本项目为开源自签构建，未购买 Apple 商业开发者签名。若 macOS 提示“无法验证开发者”或“应用已损坏”，请打开终端执行以下命令解除下载隔离属性后再双击启动：
>
> ```bash
> xattr -cr /Applications/TaomuManuscriptTracker.app
> ```
>
> 或前往「系统设置 -> 隐私与安全性」底部点击「仍要打开」。

macOS 版的数据与加密密钥默认保存在 `~/Library/Application Support/TaomuManuscriptTracker`，关闭窗口后隐藏至顶部菜单栏，点击 Dock 或菜单栏图标可随时恢复窗口。

### 从源码运行与打包

环境要求为 Windows 10/11 或 macOS 12+，以及 Python 3.11 及以上版本。

Windows 运行与打包：

```powershell
git clone https://github.com/Justfunterlaa/taomu-manuscript-tracker.git
cd taomu-manuscript-tracker
pip install -r requirements-dev.txt
$env:PYTHONPATH = "$PWD\src"
python -m taomu_tracker

# 运行全套测试
python -m unittest discover -s tests -v

# 打包 Windows 独立便携版
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1 -Version 1.4.0
```

macOS 运行与打包：

```bash
git clone https://github.com/Justfunterlaa/taomu-manuscript-tracker.git
cd taomu-manuscript-tracker
pip3 install -r requirements-dev.txt
PYTHONPATH="$PWD/src" python3 -m taomu_tracker

# 运行全套测试
PYTHONPATH="$PWD/src" QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v

# 打包 macOS .app 与 .dmg 安装包
bash scripts/build_macos.sh 1.4.0
```

## 架构概览

```text
TaomuManuscriptTracker/
├── assets/                       # 原创桃牧图标（PNG / ICO / ICNS）与 11 个出版社图标
├── scripts/
│   ├── generate_brand_assets.py   # Windows 品牌图标生成脚本
│   ├── generate_macos_icns.py     # macOS 多分辨率 .icns 图标生成脚本
│   ├── generate_publisher_logos.py # 出版社品牌图标生成脚本
│   ├── run_app.py                 # PyInstaller 跨平台打包入口
│   ├── build_windows.ps1          # Windows 一键测试与便携包构建脚本
│   └── build_macos.sh             # macOS 一键测试、签名与 DMG 构建脚本
├── src/taomu_tracker/
│   ├── core/
│   │   ├── paths.py               # Windows / macOS 跨平台资源与数据目录解析
│   │   ├── models.py              # 稿件阶段、平台账号与时间线领域模型
│   │   ├── normalize.py           # 中英文状态归一化、日期解析与稳定 ID 生成
│   │   ├── crypto.py              # 本机 AES-256-GCM 密钥库与加密备份
│   │   ├── storage.py             # 线程安全 SQLite 持久化、差异比对与 Markdown 导出
│   │   ├── browser.py             # 持久浏览器会话管理与实时网页抓取
│   │   ├── notifier.py            # Resend HTTPS API 与 SMTP 邮件状态变更提醒
│   │   └── scheduler.py           # Qt 后台轮询线程与定时调度器
│   ├── adapters/
│   │   ├── base.py                # 插件化适配器接口与声明式表单定义
│   │   ├── table_extractor.py     # 通用 HTML 表格与登录页启发式解析器
│   │   ├── public_apis.py         # Elsevier、OpenReview 与 arXiv 免登录适配器
│   │   └── browser_portals.py     # IEEE、ScholarOne、EM、SNAPP、MDPI、Wiley、PaperPlaza 与通用适配器
│   └── ui/
│       ├── theme.py               # 暖纸浅色与深炭暗色双主题样式表
│       ├── dialogs.py             # 平台配置、手动添加与时间线详情对话框
│       └── main_window.py         # 主界面看板、统计卡片、日志面板与常驻托盘
├── tests/                         # 单元测试与无头 GUI 冒烟测试
└── .github/workflows/             # GitHub Actions 双平台 CI 与 Windows/macOS 自动发布流水线
```

## 开源协议

本项目基于 [MIT License](LICENSE) 开源，完全原创实现，欢迎科研社区自由使用、扩展新的期刊适配器并提交 Pull Request。
