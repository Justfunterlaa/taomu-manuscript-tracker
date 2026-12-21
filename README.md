<p align="center">
  <img src="assets/taomu_256.png" width="92" height="92" alt="桃牧投稿追踪图标">
</p>

<h1 align="center">桃牧投稿追踪 / Taomu Manuscript Tracker</h1>

<p align="center">
  面向科研工作者的原生 Windows 桌面投稿状态追踪软件，支持多平台自动轮询、本地加密存储、系统托盘常驻与状态变更桌面通知。
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-245C4F.svg" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-C85A3A.svg" alt="Windows 10 and 11">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3B6EA5.svg" alt="Python 3.11+">
</p>

## 简介

桃牧投稿追踪是桃牧科研生态下的开源 Windows 桌面应用。它将分散在不同出版社与会议系统中的论文投稿状态汇总到统一的本地桌面看板中。软件在系统托盘内按设定频率定时检查状态变化，第一时间发送 Windows 桌面通知，并完整记录每篇稿件的状态时间线。

全部会话与投稿记录仅保存在本机。软件采用零密码网页登录设计，不在界面内收集、存储或自动填写任何邮箱与密码；所有登录均在弹出的真实官方网页中完成，不依赖任何云端中转服务器。

## 核心特性

- 原生 Windows 桌面体验：基于 PyQt6 构建，支持浅色暖纸与深炭护眼双主题、单实例窗口唤醒、关闭最小化到系统托盘与原生桌面提醒。
- 多平台适配器架构：内置 11 个学术投稿平台适配器，涵盖主流期刊、顶会、预印本与自定义网页。
- 免额外浏览器内核体积：自动复用本机预装的 Microsoft Edge 或 Google Chrome 持久会话，也可无缝切换至 Playwright Chromium。
- 零密码纯网页登录：无需在软件内填写任何邮箱与密码，点击出版社卡片直接弹出真实官方网页登录，原生兼容邮箱、ORCID、高校 SSO 与双因素认证，登录进入稿件页后实时同步。
- 状态变更桌面与邮箱双提醒：检测到稿件进入 `With Editor`、`Under Review`、`Decision`、`Revision` 或 `Accepted` 等状态时，支持 Windows 原生桌面通知与邮件提醒；邮件提醒原生内置 **Resend 免费 API**（免域名、每月免费 3000 封、走 HTTPS 不挑校园网）及 QQ / 163 / Gmail / Outlook SMTP 预设。
- 状态时间线与导出：自动识别状态跃迁并生成时间线，支持一键导出 Markdown 汇报文档，以及基于 PBKDF2 与 AES-256-GCM 的加密备份迁移。
- 严格只读访问：软件只读取作者稿件列表页与公开状态接口，不执行任何投稿、修改或撤稿操作。

## 支持平台

| 平台类别 | 适配器名称 | 覆盖范围与接入方式 |
| --- | --- | --- |
| 主流期刊系统 | ScholarOne | IEEE TPAMI、TNNLS、TII、TMI 及 Wiley、Taylor & Francis 等 ScholarOne 站点，支持账号或浏览器登录 |
| 主流期刊系统 | IEEE Author Portal | 新版 IEEE Author Portal 统一投稿看板，浏览器登录一次后自动后台同步 |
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

### 方式一：直接下载 Windows 便携版

1. 前往本仓库的 Releases 页面下载 `TaomuManuscriptTracker-vX.Y.Z-win64.zip`。
2. 解压至本地任意目录，双击 `TaomuManuscriptTracker.exe` 即可启动。
3. 在左侧进入「平台与账号」，添加你的投稿系统或点击「打开浏览器登录」，完成后自动开始追踪。

软件会在可执行文件同级目录自动创建 `data` 文件夹，用于保存加密数据库、主密钥与独立浏览器会话。关闭窗口默认最小化到右下角托盘继续后台查询，右键托盘图标可彻底退出。

### 方式二：从源码运行与打包

环境要求为 Windows 10 或 Windows 11，以及 Python 3.11 及以上版本。

```powershell
git clone https://github.com/Justfunterlaa/taomu-manuscript-tracker.git
cd taomu-manuscript-tracker
pip install -r requirements-dev.txt
$env:PYTHONPATH = "$PWD\src"
python -m taomu_tracker
```

运行全套单元测试：

```powershell
$env:PYTHONPATH = "$PWD\src"
python -m unittest discover -s tests -v
```

打包 Windows 独立便携版与压缩包：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1 -Version 1.0.0
```

构建产物将输出至 `dist\TaomuManuscriptTracker\TaomuManuscriptTracker.exe` 与 `dist\TaomuManuscriptTracker-v1.0.0-win64.zip`。

## 架构概览

```text
TaomuManuscriptTracker/
├── assets/                     # 原创桃牧品牌 SVG、PNG 与多分辨率 ICO 图标
├── scripts/
│   ├── generate_brand_assets.py # 品牌图标生成脚本
│   ├── run_app.py               # PyInstaller 打包入口
│   └── build_windows.ps1        # Windows 一键测试与打包脚本
├── src/taomu_tracker/
│   ├── core/
│   │   ├── models.py            # 稿件阶段、平台账号与时间线领域模型
│   │   ├── normalize.py         # 中英文状态归一化、日期解析与稳定 ID 生成
│   │   ├── crypto.py            # Windows DPAPI + AES-256-GCM 密钥库与加密备份
│   │   ├── storage.py           # 线程安全 SQLite 持久化、差异比对与 Markdown 导出
│   │   ├── browser.py           # 持久浏览器上下文管理，优先复用系统 Edge/Chrome
│   │   └── scheduler.py         # Qt 后台轮询线程与定时调度器
│   ├── adapters/
│   │   ├── base.py              # 插件化适配器接口与声明式表单字段定义
│   │   ├── table_extractor.py   # 通用 HTML 表格与登录页启发式解析器
│   │   ├── public_apis.py       # Elsevier、OpenReview 与 arXiv 免登录适配器
│   │   └── browser_portals.py   # ScholarOne、IEEE、EM、SNAPP、MDPI、Wiley、PaperPlaza 与通用网页适配器
│   └── ui/
│       ├── theme.py             # 暖纸浅色与深炭暗色双主题样式表
│       ├── dialogs.py           # 平台配置、手动添加与时间线详情对话框
│       └── main_window.py       # 主界面看板、统计卡片、日志面板与系统托盘
├── tests/                       # 单元测试与无头 GUI 冒烟测试
└── .github/workflows/           # GitHub Actions 持续集成与 Windows 自动发布流水线
```

## 开源协议

本项目基于 [MIT License](LICENSE) 开源，完全原创实现，欢迎科研社区自由使用、扩展新的期刊适配器并提交 Pull Request。
