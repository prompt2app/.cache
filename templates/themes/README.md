# 界面主题（theme kits）

每个主题是一份写好的样式文件：颜色、字号、圆角、阴影和常用组件（按钮、输入框、卡片、表格、标签、侧边菜单、
底部导航……）都在里面。项目引入一个主题文件，页面用它的 `t-` 组件类来拼，同一个主题每次生成都长一个样子。

示例页面（照着拼）：`demo/biz.html`（业务系统，左侧菜单）、`demo/biz-dash.html`（业务系统首页仪表盘，顶部菜单，可切换主题）、`demo/biz-login.html`（业务系统登录页）、`demo/app-home.html` 和 `demo/app-stats.html`（App 首页和统计页）、`demo/app.html`（App 其他组件）。在浏览器打开时加 `?t=<主题>` 可以换主题看。

## 有哪些主题

请求里的「界面主题：XX」用的是网站上按钮的名字，中文、英文、日文都可能出现，按下表对应到文件。

### 业务系统（`biz-*`）

| 文件 | 中文 | English | 日本語 | 适合 |
|---|---|---|---|---|
| `biz-classic` | 经典后台 | Classic admin | クラシック管理画面 | 想要浅色的 ERP、进销存、财务、政企；Ant Design Pro 风，深海蓝渐变侧栏、蓝色主色 |
| `biz-modern` | 简洁现代 | Clean modern | シンプルモダン | SaaS、互联网团队、项目管理、CRM；黑白灰配靛蓝、细边框、大号数字 |
| `biz-fresh` | 清新企业 | Fresh business | さわやかビジネス | OA、人事、行政、门店、教育；白色侧栏、亮蓝、圆角卡片 |
| `biz-dark` | 暗色科技 | Dark tech | ダークテック | 监控、运维、物联网、安防、大屏；深海蓝底、青色强调、发光数字，顶部菜单 |
| `biz-glass` | 液态玻璃 | Liquid Glass | リキッドガラス | 客户、会员、服务、协同；柔和极光底、半透明白面板、悬浮圆角侧栏 |
| `biz-clay` | 柔和立体 | Soft clay | やわらか立体 | 教育、门店、餐饮、儿童、宠物；立体卡片、彩色图标块、大圆角 |
| `biz-aurora` | 极光 | Aurora | オーロラ | 数据分析、运营、AI、内容；深紫夜空底、青紫粉渐变、统计连成一条 |
| `biz-frost` | 暖夜磨砂 | Warm frost | ウォームナイト | 酒店、地产、会所、珠宝、文旅；深咖底、琥珀到珊瑚的暖色 |

没指定主题时按行业选，规则在 `agent/CLAUDE.md`「Which theme」。

### App（`app-*`）

| 文件 | 中文 | English | 日本語 | 适合 |
|---|---|---|---|---|
| `app-bright` | 明亮活泼 | Vibrant | 明るくポップ | 儿童、学习、陪伴、色彩活泼的大众 App；渐变主卡、彩色入口、悬浮胶囊底栏 |
| `app-liquid` | 液态玻璃 | Liquid Glass | リキッドガラス | iOS 26 风：很浅的冷色底、悬浮玻璃胶囊底栏、「+」是右边单独的玻璃圆钮、大圆角。工具、效率、笔记、记账、生活、健康；**拿不准时用它** |
| `app-soft` | 柔光渐变 | Soft gradient | やわらかグラデーション | 健康、冥想、睡眠、习惯打卡、母婴；鼠尾草绿到雾蓝的弧形头图、低饱和、大留白 |
| `app-paper` | 暖纸护眼 | Warm paper | あたたかい紙 | 阅读、日记、手账、诗词、票据、中老年用户；微黄纸色、墨绿强调、虚线分隔、主卡像票据，没有阴影和渐变 |
| `app-clay` | 柔和立体 | Soft clay | やわらか立体 | 宠物、美食、烘焙、亲子、打卡奖励；浅紫底、果冻般的立体卡片、糖果色图标、按下回弹 |
| `app-aurora` | 极光 | Aurora | オーロラ | AI 助手、音乐、社交、创作、夜间使用；近黑紫底、青紫粉极光、底栏中间发光圆球（只有深色） |
| `app-holo` | 全息镭射 | Holographic | ホログラム | 美妆、时尚、穿搭、会员卡、摄影；银白底，珠光只用在主卡、描边和选中态 |
| `app-neon` | 赛博霓虹 | Cyber neon | サイバーネオン | 电竞、潮玩、极客工具；黑紫底、品红加电光青、斜切角、发光描边（只有深色） |
| `app-ios` | iOS 简约 | iOS minimal | iOS シンプル | 用户在网站上选了或请求里点名时用，不自动选；工具、效率、笔记、设置类；大标题、分组列表、系统色图标、毛玻璃底栏 |
| `app-material` | Material 3 | Material 3 | Material 3 | 只在请求里点名时用（网站上已不再提供）；安卓用户为主的工具、健康、出行；色调卡片、悬浮按钮、药丸导航 |
| `app-premium` | 暗黑高级 | Dark premium | ダークプレミアム | 理财、会员、奢侈品、高端服务；近黑底、香槟金、细描边（只有深色） |

`app-bright`、`app-liquid`、`app-soft`、`app-paper`、`app-clay`、`app-holo`、`app-ios`、`app-material` 自带深色版本，跟随系统深浅色（`prefers-color-scheme`）。

### 电脑软件（`desktop.css`）

只出 Windows / Mac 的软件，没指定主题时用它：像系统自带的软件，左侧导航、紧凑控件、分组设置，深浅色跟随系统。示例
`demo/desktop.html`（`?os=mac` / `?os=win` 看两个系统，`?p=list` 看列表页）。把文件复制成 `src/theme.css`，
`<body class="d-root">`，`main.ts` 最前面写 `document.documentElement.dataset.os = navigator.userAgent.includes("Mac") ? "mac" : "win"`。

- 布局：`d-win`（一屏的小工具加 `no-side`）> `d-side`（`d-app`、`d-nav.on` > `d-ic.c1..c6` + 文字 + `em` 数量、`d-side-h`、`d-side-foot`）+
  `d-main` > `d-bar`（`h1`、`.sub`、`d-sp` 撑开、按钮）+ `d-body` / `d-split`（左列表右详情）+ `d-status`
- 设置：`d-group` > `h2`（可放 `d-ic`）+ `d-card` > `d-row` > `label` 或 `.lb` + `.ct`（控件、`.hint` 说明）；`d-card lines` 行间有分隔线
- 控件：`d-btn` `.primary` `.danger` `.icon`，`d-input` `d-search` `d-select`，`d-seg` > `button.on`，`d-switch` / `d-check`（真 `checkbox`），
  `d-key`（快捷键，没设加 `.none`），`d-kbd`，`d-prog` > `i`
- 列表：`d-table`（`.num` 右对齐，选中行 `tr.on`）、`d-item`（两行的列表项）、`d-tag.ok/.warn/.err`、`d-empty`
- 浮层：`d-menu`（右键菜单）、`<dialog class="d-dialog">` > `h3` `p` `.act`、`d-toast`；要让用户能选中的正文加 `d-text`
- 换主色只改 `--accent` 和 `--accent-text`（深色、Windows 各有一份）；图标用 `icons.js`

## 怎么引入

- **Tauri 项目（桌面、安卓）**：把 `<主题>.css` 复制成 `src/theme.css`，在 `main.ts` 里最先 `import "./theme.css"`，
  再引入自己的样式；`<body class="t-root">`。
- **uni-app 项目（H5、小程序）**：把 `<主题>.uni.css` 复制成 `uniapp/src/styles/theme.css`，在 `App.vue` 的
  `<style>` 里 `@import "./styles/theme.css";`。页面根节点加 `t-root`（App 用 `t-app`）。小程序里底部导航用
  自定义 tabBar 组件（`pages.json` 里 `"custom": true`）套 `.t-tabbar`。
- 复制过去后不要改主题文件本身。换主色只改变量：`app-bright` 改 `--brand-1/--brand-2/--brand-shadow`，
  `app-material` 改 `--m-*`，其他主题改 `--primary/--primary-fill/--link`；在自己的样式文件里覆盖。
- 自己写的样式（页面布局、特殊组件）里的颜色、圆角、阴影一律用主题变量（`var(--card)`、`var(--r-card)`……），
  不要写死颜色，这样换主题时整体一起换。
- `.t-app::before` / `.t-app::after` 是主题的页面底和状态栏渐隐，两层必须一样，不要改它们的 `opacity`、背景或位置，否则顶部会出现一条颜色分界。背景要淡一点或换一张，只改 `--page-bg`（两层一起变）。
- 底部菜单栏的位置、高度、内边距和中间「+」的大小用主题自带的，不要放大「+」或改 `.t-tabbar` 的 `padding-bottom`，否则会压到手机底部的系统横条。
- 示例数据提示 `t-demo-note` 里图标在前、文字 `<span>` 在后、按钮最后。
- `app-neon` 的卡片用 `clip-path` 切角，超出卡片的内容（下拉、角标、气泡）会被裁掉，要放到卡片外面；`app-holo` 的主按钮是浅色，按钮文字用 `var(--on-primary)`。

## 组件类一览

### 业务系统

- 布局：`t-layout` > `t-side`（`t-brand` `t-logo`，`t-menu` > `t-menu-group` / `t-menu-item.on` `t-badge`）+
  `t-main` > `t-topbar`（`t-crumb` `t-crumb-cur`，`t-top-right` `t-search` `t-avatar`）+ `t-content`
- 页头：`t-page-head` > `t-title` `t-desc` + `t-actions`
- 统计：`t-stats` > `t-stat.c1..c4`（第一张可加 `.hero` 做主色卡）> `t-stat-icon` `t-stat-label` `t-stat-value`
  `t-stat-unit` `t-stat-delta.up/.down/.warn`
- 卡片：`t-card`（`t-card-head` `t-card-body`）
- 筛选和表单：`t-filters`，`t-field` > `t-label`（`t-req`）+ `t-input`（输入框、下拉、`textarea`），`t-form-grid`（两列，
  `.full` 占整行），`t-error`
- 按钮：`t-btn` `.primary` `.ghost` `.danger` `.sm`
- 页签：`t-tabs` > `t-tab.on` `t-count`
- 表格：`t-table-wrap` > `t-table` > `t-thead` / `t-tbody` > `t-tr` > `t-th` / `t-td`（真 `<table>` 或 `view` 都行）；
  `t-cell-main` `t-cell-sub` `t-code` `t-num` `t-ops` `t-link`
- 状态：`t-tag.ok/.warn/.err/.info/.off`，`t-text-ok/-warn/-err`
- 分页：`t-pager` > `t-pages` > `t-page.on`
- 其他：`t-empty`（`t-empty-title`）、`t-mask` > `t-modal`（`t-modal-head/-body/-foot`）、`t-toast`、`t-progress` > `t-progress-bar`、`t-muted`
- 顶部菜单布局（模块 7 个以内）：`t-layout.top` > `t-topnav`（`t-brand`，`t-topnav-menu` > `t-topnav-item.on`，`t-top-right`）+ `t-content`
- 仪表盘：统计卡里加 `t-stat-spark`（小趋势线）；`t-dash`（三列网格，`.span-2` `.span-3`）> `t-card` > `t-card-body` > `t-chart`；
  `t-segs` > `t-seg.on`（今日 / 近 7 天）；`t-mini-stats`（图表下面一行小数字）；`t-rank` > `t-rank-item` > `t-rank-no` `t-rank-name`
  `t-rank-val` `t-rank-bar > i`（排行条，纯样式，小程序也能用）
- 登录页：`t-login` > `t-login-brand`（`t-login-logo`，`t-login-hero` 里 `h2` + `p`，`t-login-points` > `t-login-point`）+
  `t-login-panel` > `t-login-card`（`t-login-title` `t-login-sub`，表单，`t-login-foot`）
- 窄屏（≤900px）侧栏自动收起（`.t-side.open` 弹出），统计卡两列，表单一列。

### App

- 页面：`t-app`（有底部导航时；没有加 `.no-tabbar`）
- 页头：`t-header` > `t-header-sub` `t-header-title` + `t-avatar`；子页面 `t-nav` > `t-back` `t-nav-title`
- 主卡：`t-hero` > `t-hero-body`（`t-hero-label` `t-hero-value` 或 `t-hero-title`，`t-chips` > `t-chip`）+
  `t-ring`（`style="--p:66"`）> `t-ring-inner` > `t-ring-value` `t-ring-label`
- 入口：`t-grid`（默认 4 列，`.cols-2` `.cols-3`）> `t-entry.c1..c5` > `t-entry-icon` `t-entry-title` `t-entry-sub`
- 分区：`t-section` > `t-section-title` `t-section-more`
- 列表：`t-list` > `t-item` > `t-item-icon.c1..c5` + `t-item-body`（`t-item-title` `t-item-sub`）+
  `t-item-value`（`.in` 绿 `.out` 红）或 `t-arrow`
- 卡片：`t-card`；按钮：`t-btn` `.primary` `.block` `.sm`；表单：`t-field` > `t-label` + `t-input`
- 分段选择：`t-segment` > `t-seg.on`；标签：`t-tag.ok/.warn/.err`；进度：`t-progress` > `t-progress-bar`
- 空状态：`t-empty` > `t-empty-icon` `t-empty-title`
- 底部导航：`t-tabbar` > `t-tab.on`（`t-tab-icon` + 文字），中间大按钮用 `t-tab.add`；Material 3 用 `t-fab` 代替；所有 App 主题都自带状态栏后面的滚动渐隐，自己不用再做；`app-liquid` 会把 `t-tab.add` 自动挪到底栏右边成单独圆钮（写法不变，除它以外最多 4 项）
- 电脑窗口（≥900px）里底部导航自动变成左侧导航栏，内容加宽，不用另写。

- 自己写的底部弹层：背景用 `var(--sheet-bg, var(--bg))`，上边圆角用 `var(--r-sheet, 20px)`，加 `backdrop-filter:blur(30px)`；`app-liquid` 下就是玻璃弹层。
  `app-liquid` 的玻璃只用在导航、按钮、分段选择和弹层上，列表、卡片、表单直接用组件类，不要再给它们加毛玻璃
- 小统计卡：`t-kpis`（3 列，`.cols-2`）> `t-kpi.c1..c5` > `t-kpi-icon` `t-kpi-label` `t-kpi-value`（`t-kpi-unit`）
- 卡片标题：`t-card-head` > `t-card-title` `t-card-meta`；主卡底部小趋势线 `t-hero-spark`（`tCharts.spark(el, 数据, {color:"#fff"})`）
- 示例数据提示：`t-demo-note` > 图标 + `<span>` 文字 + `<button>清空</button>`
- 打卡热力格：`t-heat`（7 列）> `i.l0..l4`
- 图表：`<div class="t-chart">` + `theme-charts.js`（和业务系统同一套），颜色用 `color:"c1"` 对应分类颜色

图标：一律用 `icons.js` 的线条图标（`tIcon("名字")`，名字列在文件开头），放进 `t-entry-icon` / `t-item-icon` / `t-kpi-icon` /
`t-tab-icon` 会自动定好大小和颜色；小程序用 `icons/<名字>.svg`。不要用 emoji 当图标。

## 业务系统可切换主题 biz-all.css

`biz-all.css` 把 8 套 `biz-*` 主题合在一个文件里，用 `<html data-theme="biz-dark">` 这样的属性切换。业务系统引入它（代替单个主题文件），
配合 `theme-charts.js` 里的 `tTheme`：启动时 `tTheme.init("默认主题")`，顶栏右边放一个空 `<span>` 调 `tTheme.picker(el)`，
就有「主题」按钮和带缩略图的菜单；用户的选择记在本机，图表会自动按新颜色重画。宽屏下每个主题自带布局（`t-layout.top` 同一份结构）：暗色科技是顶部菜单，经典后台、简洁现代、极光是侧栏，液态玻璃、柔和立体、暖夜磨砂是悬浮侧栏，清新企业是图标窄栏；自己的样式不要改 `t-topnav` / `t-topnav-item` / `t-top-right` 的尺寸、方向和颜色。见 `demo/biz-dash.html`。

## 图表 theme-charts.js

业务系统的仪表盘图表用 `theme-charts.js` 画（不依赖任何图表库，颜色自动取当前主题变量）：复制到项目里主题文件旁边，
Tauri 里 `import "./theme-charts.js"`，uni-app 在页面里 `import "@/styles/theme-charts.js"`（只在 H5 用，`// #ifdef H5`）。
然后 `tCharts.line / bar / donut / gauge / spark(容器, 数据)`，用法写在文件开头。容器是一个定了高度的 `<div class="t-chart">`，
数据变了再调用一次。

## 修改主题

改 `src/base-*.css`（组件）或 `src/tokens/*.css`（各主题变量和细节），然后 `python3 templates/themes/build.py`
重新生成 `<主题>.css` 和 `<主题>.uni.css`。脚本会拒绝小程序不支持的写法（`*`、`html`、`body` 选择器）。
