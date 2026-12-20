# Project Memory OS · 白昼瓷釉星仪工坊

**新一代前端详细设计规范**　／　Daylight Porcelain Astrolabe　／　设计稿 1.0<br>
基线为 v2.0.0 · Git `27b6dc2`。面向一位使用者与接手实现的 GPT 工程师。本文定义目标，不代表功能、性能或安全验收已完成。

> **先看一个动作。** 你在做一本图册，想找上次用过的那张蓝色剖面图。轻拨外圈，一叠小样滑到三点钟的刻线。按住空格，最上面一张刚好抬到视线前。拇指向左拨一格，纸边露出「第 1 版 · 看过渲染图」。松手时，小样回到原来的槽位，桌沿留下你刚钉住的那一版。明天图改了，今晚这一版的依据还在。

**阅读入口**　想象成品请看 [第 2 章](#space)、[第 4 章](#motion)、[第 5 章](#surfaces)。排期和接口评审直接打开 [第 7 章](#handoff)。上线前逐项签收 [第 10 章](#acceptance)。以下名称、内容和时间均为合成样例。未取用个人档案、生产库、日志或凭据作样例。

## 1. 设计宣言与主题世界观

### 1.1 一张桌子，一根对准线

日光从左上角照进来。面前一只薄瓷盘，右侧一张窄纸签。瓷是已经安定下来的东西，纸可以反复核对，透明片会把两份证据叠在一起。**三点钟方向只有一根固定的短刻线**。不管转的是项目、版本、日期还是人物，物件来到刻线旁边，右侧纸签就接住它，第一行永远回答「这是什么」，第二行回答「我凭什么相信它」，底边只有一个最常用的动作。

转动只改变视线。写入需要具名动作。远端镜像的回执、个人亲述的印记、一个文件的验证证据都各占自己的位置。使用者可以在断网的火车上找到资料，在接上网络以后看清哪些东西会离开电脑。

|我们做什么|我们坚决不做什么|
|---|---|
|把项目进展、最近用到的标本和待核对的句子放进一个可拨的对象|固定 240px 导航、面包屑、四个彩色大数字抢占开场|
|让桌面有一处重心，右侧读签与真实选项一一对应|每块内容都包卡片、加阴影、贴技术徽标|
|用明度、压痕、缺口、文字共同编码状态|深色宇宙、紫青泛光、常驻粒子、整屏背景模糊|
|动作落在对象上，返回恢复到原槽、原角度、原焦点|点一下就换整页、预览改掉选择、返回丢失检索|
|手指落下立即有行程，保存回执到达才落印|用动画时间、置信分或 HTTP 202 代替完成条件|
|原文、推断、人工修订可以同时摊开。没有依据就留白|给每个孤点自动连线，拿模型摘要冒充引文|
|空桌只留「记下一件事」「选一个已有项目」|虚构示例人脉、恭喜弹窗、连续打卡和多租户配置|

### 1.2 三条可实测的构图规则

1. **把空白留给下一件事。** 首屏可读的对象名最多 7 个，其余收束成有数量的簇。静止时没有自转。视线从深蓝星核，经刻线，到签上那一句进展。首次无人脉时保留圈上的浅压点，不补假人。
2. **把证据放在手边。** 按下「看依据」，签沿横向拉出一张薄片，左边固定对象，右边是来源和日期。失去来源的地方明确写「原材料暂时找不到」。正文可选、可复制，技术 ID 收在「详细信息」里。
3. **把坐标还给人。** 任意工作面可用列表读完、用键盘做完。列表为无底纹目录，选中项仍与同一张读签相连。锁屏、换会话清掉私人内容，普通返回只退一层。

### 1.3 最能认出这套产品的细节

当你把同一件东西的两个版本并排钉在桌沿，按住「对光」，右签的凹口便伸出一根很细的竖尺。移动它，尺左露旧版，尺右露新版。**纸变了，尺下的对象不动。** 图片共享原点、缩放与平移，不作形变补齐。宽高比不同就留纸边。文字只有能定位到同一段时才对齐，否则改为两栏对读。松开恢复当前版。左右方向键每次移 5%，Home/End 到两端。任一版不可读取就显示该侧原因，不插值、不借用另一版像素。用它检查「这一笔改在哪」，也能核对「我当时究竟说过什么」。首版只做本地对读，不生成新文件。

|需要拍板的选择|本稿采用的默认值|试用时怎样判断|
|---|---|---|
|每天第一眼看什么|星核是自己，读签先放最近活跃项目，待确认只占签底一行|打开后能否立即接着昨天的工作|
|确认一句话要多郑重|本人逐条核对，原生确认后落印。仅这一刻出现折光|等待时是否知道原句还没变，确认后能否找到旧版|
|一键同步要囊括什么|仅执行已启用项，明示本次范围。云端拉取另按一次|按下前能否说出这次会写到哪里|

<a id="space"></a>

## 2. 信息架构与空间景深模型

### 2.1 只有三层，命令盘和检修抽屉可跨层呼出

```mermaid
flowchart TD
    O["L0 昼光星仪"] --> P["L1 项目书页 / 复盘"]
    O --> M["L1 记忆显影台"]
    O --> A["L1 灯箱与托盘"]
    O --> G["L1 知识星轨 / 整理桌"]
    O --> H["L1 关系罗盘"]
    O --> S["同步仪表匣"]
    O --> B["多端信号桥"]
    P & M & A & G & H & S & B --> D["L2 一张档案抽屉"]
    K["Ctrl+K 命令盘"] --> O
    K --> D
    K --> T["工程检修抽屉"]
    T --> J["任务 / 预算 / 凭据状态 / 日志"]
    D --> R["返回原对象和阅读位置"]
```

```text
剖面                  可操作范围                         退回
 z3   ┌ 临时命令盘 / 原生确认 ┐   只接管当前动作         Esc 取消
 z2       └──── 档案签 ──────┘   右侧 392–480 或底页      Esc 还焦
 z1  ══════════ 工作面 ══════════ 原处替换盘面             Alt+左
 z0  ─── 星仪底座 / 短刻线 / 桌沿 ─── 始终保留方位
                     ↑ 检修抽屉从下方滑出，和档案签互斥
```

坐标按 1440 × 900 CSS px 验图。外沿 48，上缘 68，底沿 76。可用宽 1344 分为 896 工作区、32 空隙、416 读签。签内距 24，正文行长约 22 汉字。星仪外径 `min(工作区宽−64, 可用高−56, 700)`，圆心在工作区中心左移 12。读签上沿对应 1/4 盘高，刻线与签中部的凹口对齐。工作面和读签共享桌面背景，不画竖向分栏底。

- ≥1280 用并排构图。1024–1279 外沿 28，签宽 344，标签最多 5 个。760–1023 签收成 88 高底页，拖起或 Enter 展开至 60% 高，主盘按剩余高缩放。更窄或 200% 放大时用顺序目录，底部一个详情页，始终保留上一个对象名与返回键。
- 临时命令盘居于当前焦点上方，直径 312，环上只有「找、记、整理、同步、检查」五个扇区。键入立即收成同宽检索条和最多 7 行命中。中文输入法组合中忽略 Enter 与快捷字母。上下选项，左右换域，Enter 到对象，Esc 恢复。写动作只开表单。
- 焦点历史仅在内存保存 `{space, entityKind, id, versionId, filter, anchorId, offsetPx, angle, focusKey}`。L2 内跳到另一份证据就原位替换并压入返回栈，最多 12 项。关抽屉不清托盘。对象消失时回到相邻项并说「这条已经归档了」。未保存草稿遇到切换时保留在当前会话，退出时询问，切勿静默提交。

### 2.2 旧 15 视图逐一迁移

以 `app/desktop/main_window.py:55–70` 的 `NAV_ITEMS` 为序。以下每个对象既能在桌沿点击，也可通过命令盘按中文名称找到。

|现有键与名称|新位置与首个动作|L2 或原生保留能力|
|---|---|---|
|dashboard 总览仪表盘|L0 拨至当前项目|读进展、待确认项、上次校验时间|
|search 智能检索|Ctrl+K，输入词组|按类型定位原件、关联资产、用途|
|memories 个人记忆中心|星核或中环 → 显影台|五类记忆、来源、修订、审批与纠错影响|
|people 人际关系表|外环人脉 → 罗盘|名片、互动、圈子、软归档、导出到 Vault|
|knowledge 知识库管理|手稿页 → 读笔记|原始材料、事实与推断、修订、适用条件|
|graph 知识图谱|手稿页翻至星轨|读边的证据、邻域、冲突裁决|
|projects 项目管理|内环 → 项目书页|目标、计划、进度、技术笔记、复盘、相关库|
|assets 资产库|外环标本 → 灯箱|版本、验证、关联、托盘、只读导入|
|github 数据源与 GitHub|灯箱「来源」或检修「来源」|已登记目录、候选、扫描、仓库选择与注册留原生|
|notion Notion 同步|仪表匣第二枚珠|六库、显式拉取、冲突、重试|
|tasks 任务中心|桌沿正在运行的任务 → 检修|任务进度、协作取消、失败后重试|
|ai AI 模型与成本|检修「用量」|预算、模型切换、凭据是否就绪|
|agents Agent 与 MCP|信号桥。收件箱移到整理桌，复盘移到项目，规则归仪表匣|客户端活动、39 工具、权限、审批、Vault|
|backups 备份与恢复|仪表匣第三枚珠|加密与校验分列，目录选择、隔离恢复留原生|
|settings 日志与系统设置|右下缺口 → 检修|脱敏日志、自检、导出、原生凭据管理|

**≤2 步的计量**从任一稳定面到目标可操作状态，每次点击或组合键算一步。输入检索词、阅读、填写、最终写入与安全确认分别测量，不把它们伪装成两步完成。桌沿常驻「项目　记忆　标本　手稿　人脉」，右侧信号、同步、检修为有文字可访问名的短键。

|目标|第一步|第二步|到达标准|
|---|---|---|---|
|续上工作|点盘上项目或桌沿项目|点最近一项（已对准可省）|光标可放进进展|
|找某一版|Ctrl+K 输入名称|Enter|版本尺已可用，空格预览|
|核对推断|点「待我核对」|选一句|出处、当前版本、单条确认可见|
|记下一件事 / 一次见面|Ctrl+K 输入「记」或人名|选动作或该人的「记一次」|输入框获焦|
|处理剪藏 / 看矛盾|手稿|收件箱或红缺口|可选材料或对读双方|
|手动同步 / 查备份|同步珠|按大键或点备份行|已请求或出现校验结果|
|核查一次拦截 / 看预算|信号或检修|点被拦记录或用量|理由、下一步或剩余额度可见|

## 3. 视觉设计系统与实体材质 Token 规范

### 3.1 从一枚图标展开

母版 `app/desktop/resources/pmos.svg` 是 256 方格。圆心 (128,128)，外托半径 114，内刻环 61，四色弧半径 85、线宽 17.5，四个锚点在轴线上，星核尖端离心 52，中心白点半径 7.2。保留母版的方位和光向。功能盘沿仅取弧的 **2px 内唇** 表现状态，宽弧只在品牌图标和一次落印中完整出现。四色由右上顺时针依次为蓝、绿、金、红，印刷色与正文墨色分别配对。

```css
:root {
  color-scheme: light;
  --day: #fff; --porcelain: #f8fafc; --foot: #e8eef6;
  --paper: #f5f1e9; --sheet: #fffdf8; --frost: #eff4f8;
  --rim-hi: #dce4f0; --rim: #cbd5e1; --rim-lo: #b8c5d8;
  --ink: #17253b; --muted: #4d5f73; --quiet: #596777;
  --keyline: #718198; --focus: #174fb2;
  --blue-1: #5b9bff; --blue-2: #1a73e8; --blue-ink: #164fa6; --blue-bg: #eaf2ff;
  --green-1: #34a853; --green-2: #1e8e3e; --green-ink: #196438; --green-bg: #eaf6ed;
  --gold-1: #f9ab00; --gold-2: #fdd663; --gold-ink: #805000; --gold-bg: #fff3d5;
  --red-1: #ea4335; --red-2: #f28b82; --red-ink: #a02b25; --red-bg: #fff0ed;
  --star: linear-gradient(135deg,#3b82f6,#1e3a8a 45%,#111827);
  --glaze: radial-gradient(ellipse 78% 78% at 35% 24%,#fff,#f8fafc 62%,#e8eef6);
  --edge: linear-gradient(135deg,#dce4f0,#cbd5e1 50%,#b8c5d8);
  --emboss: inset 0 1px 0 #ffffffed,inset 0 -1px 0 #abbcd075,
            0 2px 3px #3446610c;
  --dish: inset 0 2px 2px #fff, inset -2px -3px 5px #8094b52b,
          0 2px 1px #69799224, 4px 18px 36px #4b566519;
  --recess: inset 0 2px 4px #3b526b26,0 1px 0 #fffe;
  --lacquer: linear-gradient(178deg,#fff 0%,#f5f8fd 48%,#e7edf7 100%);
  --key-up: inset 0 1px 0 #fff,0 1px 0 #cdd7e5,0 3px 0 #b4c1d2,0 5px 6px #192e481a;
  --key-down: inset 0 1px 2px #36496326,0 1px 0 #b4c1d2;
  --s1: 4px; --s2: 8px; --s3: 12px; --s4: 16px; --s6: 24px; --s8: 32px; --s12: 48px;
  --r-slip: 4px; --r-key: 9px; --r-tray: 18px; --r-base: 28px;
  --z-ground: 0; --z-work: 10; --z-record: 20; --z-dial: 30; --z-alert: 40;
  --sans: "Microsoft YaHei UI","PingFang SC","Noto Sans CJK SC",sans-serif;
  --scale: Consolas,"Cascadia Mono",monospace;
  --snap: cubic-bezier(.2,.8,.2,1); --press: 72ms; --read: 160ms; --settle: 320ms;
}
.dish { background: var(--glaze); box-shadow: var(--dish); border-radius: 50%; }
.frost { background: linear-gradient(145deg,#ffffffeb,#edf3f9f5); box-shadow: var(--emboss); }
.cap { background: var(--lacquer); color: var(--ink); border: 1px solid var(--keyline);
       min-block-size: 44px; border-radius: var(--r-key); box-shadow: var(--key-up); }
.cap:active { transform: translateY(2px); box-shadow: var(--key-down); }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 3px; }
.tick { font-family: var(--scale); font-variant-numeric: tabular-nums; }
@media (prefers-reduced-motion: reduce) {
  .cap:active { transform: none; }
  .art, .orbit, .stamp, .face { transition: none; animation: none; }
}
```

|信号|形状和短语|使用约束|
|---|---|---|
|蓝|一截向前的细弧「正在整理」|定位、焦点、进行中。选中只加深内圈|
|绿|闭合刻度与勾「已核验」|收到指定版本的成功回执才闭合|
|金|空心菱形「等你看看」|跳过、待审、离线回退、部分完成|
|红|错位双线与止口「需要处理」|冲突、失败、硬拦截。红不表示低亲密或低置信|

大面积色面按 90% 基底、约 8% 墨与轮廓、≤2% 光谱点睛控制。以整屏无图片区域抽样，彩色图片不计。谱色只作纹理，文字用 `*-ink`。弱分隔线不可单独指示可操作边界，焦点不得被溢出裁切。

### 3.2 一条记忆的四种实物

|字段值及直读文案|材料截面和识别记号|触摸与边界|
|---|---|---|
|A · `user_stated` 我确认过|1.5px 亮边、2px 底沿的实瓷。实心印，中央四尖星留白|轻按开修订。改写前展示新旧两句|
|B · `source_backed` 有材料支持|双线晶片，45° 磨边 3px，纸签有方形孔|点孔直接看引文。材料失联另加金缺口，不自动改级|
|C · `ai_inferred` AI 的推断|描图纸背景透明度 82%，斜纹间距 6px，半圆缺口|拉出来源与原句，单条手动确认|
|D · `unconfirmed` 还没核实|杏色便签，右上 10px 折角、虚线底边|先补背景，允许保留。D 也可能是自己随手记的|

由 `verification_status` 唯一派生 A–D。`confidence` 是 0–1 的独立量，折入依据栏。`active / expiring_soon / expired / archived / merged / revoked` 用日期戳或「并入…」表示，过期的 A 保留印记，退出当前自我认知核。审批是盖住动作区的小纸封，绝不提前改变底材。透明度只作用于背景伪元素。

### 3.3 排印、纹理和光

|用途|字号 / 行高 / 字重|细节|
|---|---|---|
|当前对象|28 / 38 / 600|只出现一次，最多两行，完整名在详情可读|
|书页标题、段题|20 / 30 / 600，16 / 24 / 600|左对齐，段前 24|
|中文正文、控件|15 / 25 / 400，14 / 22 / 600|正文每行 22–36 字，长文最大 48 字|
|来源、时间、刻度|13 / 20 / 400，12 / 16 / 400|数字用 Consolas，金额小数点对齐，中文回到无衬线|
|触控和焦点|最小 44 × 44，间距 ≥4|4px 光点也有命中域。重叠时收簇，键盘按极角顺序|

静态底盘用 CSS 双层背景和遮罩做窄瓷唇。SVG 按母版画星心，刻度 60 根，长短 8/4px，每 5 根一长，线宽按设备像素吸附。可选冰霜纹理仅在一个 96px 图块离屏烘焙一次，`feTurbulence fractalNoise baseFrequency=.72 numOctaves=1 seed=19` 接 `feColorMatrix` 压至 0.018 alpha。文案区不用滤镜。纸页只有贴地阴影，升起的小样才多一层接触影。Canvas 只画轨迹、密集边与短命折光，文字和控件留在 DOM。禁用滤镜时用实色凹边，强制颜色模式改用系统文字、边框与符号。

<a id="motion"></a>

## 4. 标志性微交互与物理动效剧本

统一用 `m·x″ + c·x′ + k·(x−目标)=0`，质量 m=1，时间单位秒。下表 k 为刚度，c 为阻尼，时长为视觉收束上限。直接拖动时位置 1:1，不挂弹簧。释放时承接速度，每帧按真实 Δt 积分，单步 ≤1/120s，帧间隔上限 32ms。位移 <0.3px 且速度 <3px/s 即停，到上限贴终值。可中断的动画从当前位置反向。异步等待不计入时长。

|动作与触发|k / c / 时长|逐拍画面与提交点|精简 / 减少动效|
|---|---|---|---|
|01 拨星仪。指针离起点 >6px 才锁定该环|340 / 32 / 360ms|盘缘跟手，签停住。松手取末 70ms 的角速度，预测 120ms，最多越 2 格。最近刻度与右端准线相合，签名换入，背后短影收回。方向键一格，Home 回最近|精简无惯性。减弱时直接切项，朗读「第 3 个，共 8 个」|
|02 给一句推断盖印。打开单条依据，选择「确认为 A 级」，本人确认|620 / 40 / 280ms|请求中只有纸封。收到新修订且回读 A，0–70ms 印面下压 2px，70–145ms 从中心向外显出瓷白，120–260ms 在四个尖端各折出三粒 1–2px 色片，飞 8–20px。280ms 显示时间和「看上一版」|精简保留压痕。减弱只换材质与文字。拒绝、超时、旧回执均无印无粒子|
|03 灯箱浮片。聚焦后按住 Space 或点放大|420 / 36 / 310ms|先锁定槽位与版号，80ms 抬起 6px，原尺寸缩略图通过 FLIP 对齐到最多 960 × 680 的浮片。高清解码后 90ms 换图，反向回原槽。滚动已移走原槽则收向托盘，不飞越屏幕|精简用 640px，减弱原地替换。加载失败保留原尺寸并说明|
|04 翻名片与换圈。点纸角或 Enter，改亲密度需另存|300 / 30 / 380ms|以左侧装订孔为轴，透视 1100px，0–165ms 转到 90°，交换可访问面，至 330ms 展平。选「按圈子看」时沿同一半径转入对应扇区。改级收到成功回执才径向换圈|精简仅滑开纸签，减弱用正反页签，不变焦。被遮住的一面不可聚焦|
|05 同步大键。点击或聚焦后按空格，松开在键内触发|760 / 46 / 210ms|按下 72ms 下沉 2px，松开回弹。队列出现空心珠，任务开始蓝弧走过一次。实际进度按 0–1 填弧。成功逐珠闭合，冲突停在金色断口，备份只有校验通过才落勾|精简只更新弧长，减弱显示「已完成 2 项，另 1 项跳过」。按住不连发|
|06 剪藏过显影槽。选择一份收件并松手在槽内|390 / 34 / 每格 240ms|原纸留在收件箱，取一枚纸边索引放入槽。后端报告一步完成，小方窗从空压痕变实。4、5 共用一次提取时允许连续落两格。第 8 格分出冲突纸条，第 9 格露出笔记边|精简只亮当前一步。减弱用有序清单。积压事件直接合到最新一步，缺事件不计时补格|
|07 双证据校准。点红色断边|460 / 39 / 260ms|固定证据 A 的首句，B 沿同一基线滑入。只有一致的来源与段落号才对齐，差异词加下划线。释放对读键退回当前边|直接左右并读，窄屏上下连读，保留行号|

```mermaid
sequenceDiagram
    participant U as 本人
    participant V as 纸签
    participant H as 本地确认窗
    participant D as 记忆服务
    U->>V: 看来源，选中一句
    V->>H: 请求确认这句话和当前修订
    alt 取消
        H-->>V: 保持纸面
    else 确认
        H->>D: 绑定单条与修订，提交一次
        alt 当前版本一致且允许写
            D-->>V: 新修订与等级
            V->>V: 核对对象仍在眼前，再落印
        else 内容已变或需审批
            D-->>V: 对读新版本或显示纸封
        end
    end
```

所有动效以 `space + entity_id + revision + request_id` 校验晚到回执。切到另一人后只更新原实体缓存。失焦、取消指针、Esc、IME 组合、系统休眠会释放按键和临时预览。提交后关闭动画不取消持久任务。空闲无持续 `requestAnimationFrame`。读屏仅播报稳定的选项、阶段、异常、结果。

<a id="surfaces"></a>

## 5. 全核心界面逐页详设蓝图

### 5.0 通用状态机

以下图中的「在线」只指本机服务可达。**公网中断**时本机读写继续，外部 AI 和云同步按能力降级。**本地引擎不可达**时立即冻结写入，不缓存待发送写操作。隐私遮罩、重新连接和最近一次成功时间仍可用。重连先重新握手和取快照，再开放写入。骨架不能显示伪数据。

```mermaid
stateDiagram-v2
    [*] --> Loading
    Loading --> Empty: 已授权且结果为空
    Loading --> Ready: 收到快照
    Empty --> Loading: 首次创建或导入
    Ready --> Pending: 用户提交
    Pending --> Ready: 提交成功并校对版本
    Pending --> Conflict: 409 或 412
    Conflict --> Ready: 取消或回读
    Conflict --> Pending: 核对差异后重新提交
    Pending --> Blocked: 403 或待审批
    Loading --> Blocked: 无查看权限
    Blocked --> Loading: 审批回执或重新解锁
    Ready --> Offline: 本机链路中断
    Pending --> Offline: 结果未知
    Loading --> Offline: 引擎不可达
    Offline --> Loading: 握手并对账
    Loading --> Error: 非网络错误
    Pending --> Error: 失败
    Error --> Loading: 重试读取
```

呈现优先级为锁定或敏感拦截 > 本机断联 > 版本冲突 > 已知错误 > 加载 > 空态或正常。独立面板局部处理，避免一处失败遮住整桌。每张表的七行定义进入条件、留在原地的内容及出口。表内「离线」同时给出外网与本机差别，未另写本机行为的遵循上段。

### 5.1 昼光星仪 · 先看我在做的事

```text
  ✦  记忆星盘                 今天，周四                    [ 找一找 Ctrl K ]
          .——— 标本  12 ——————— 人脉 ———.                  ┌ 接着上次 ────────
       .´      ·  ·  最近记下的  ·        '.               │ 图册打样
      (        ( 项目   ✦ 我   ● 图册 )    ) ────┤         │ 封面已定，还差两张图
       ' .          ·       ·          . ´                 │ [继续写进展]
           '———————————————'                               └ 另有 2 句等你核对
   项目    记忆    标本    手稿    人脉            [信号]    [○ ○ ◇ 同步]   [检修]
```

**主焦点**为星核斜上方的一件当前工作，**次焦点**为对准线旁的下一步。星核只取有效的本人亲述或有材料支持的身份与目标，点开可查出处。内环活跃项目，中环近期记忆，外环上半为标本、下半为人脉。以扇区平移翻簇，文字保持正向。点一个项目就把内圈展开成纸页，页脊有「目标 / 计划 / 进展 / 技术 / 复盘」，下沿固定相关标本与知识，周报可在这里翻阅。新建项目只要名称。

|状态|画面、文案和下一步|
|---|---|
|首次空态|只有四向浅刻度。「先给今天的事起个名字。」新建项目或记目标|
|加载骨架|先画无字瓷盘，签上两根压线。没有假数字、旋转占位|
|正常|焦点在上次仍有效的项目，否则最近更新项。「上次写到『封面已定』」|
|冲突裁决|进展保存遇版本变化，原签分成「你写的 / 现在的」，复制片段后重新保存|
|高敏拦截|核中不放私密正文和未确认身份。「有一句话需要你看过。」通往单条审批|
|离线降级|无网照常展开本地项目，云珠留空。本机断联只余底盘与「连接本机」|
|错误|聚合失败可单独打开目录检索，横幅「星盘没摆好，资料仍可从目录打开」仅在目录可用时显示|

### 5.2 个人记忆 · 把出处垫在句子下面

```text
   关于我    目标    偏好    经历    决定                 [待我核对 2]
     ┌ 有材料支持 ──────────────────────┐       ┌ 依据 ─────────────
     │ 交付时会保留可编辑文件。          │       │ 摘自「打样记录」第 3 段
     └──────────────────────────────────┘       │ “把源文件也留下。”
       ┌ AI 的推断 · 第 2 版 ───────────┐ ──┤   │ 提炼于周二   [看前后文]
       │ 我可能更喜欢浅色的封面。        │       │ 关联 1 条   修订 2 次
       └────────────────────────────────┘       └ [暂时保留] [确认为 A 级]
```

**主**为完整一句，**次**为依据原文。主体按五类分册，可切「有效 / 快到期 / 已收起」。一次只能取一张印面。依据栏显示来源种类、来源定位、摘录、谁提出、日期、历次变化、关联项与可能受影响的知识。无来源显示「没有附材料」，不填假引文。编辑草稿与确认分开提交。拒绝一份改写保留原记录。两句相似可对读，合并先选主句并逐条展示去向，含 A 的跨级混合禁止直接合并。

|状态|画面、文案和下一步|
|---|---|
|首次空态|「最近有什么值得以后记得？」选分类，先保存为待核实|
|加载骨架|保留纸边和来源装订孔，确认键禁用，读完修订才可点|
|正常|「这是你在周二确认的。」可看依据、改写、收起，或选历史版比较|
|冲突裁决|同一条已被改过，逐句对照，过时的确认作废。知识矛盾另开双签|
|高敏拦截|硬敏感仅提示「内容里可能有凭据，已停止保存」。受保护改写显示「原句未动，等你决定」|
|离线降级|本地来源与修订可读，可手动记录。不能联网补原文。本机断联取消印面，重连先对账|
|错误|超时显示「还没收到结果，先查一下」，按原请求核对，禁止多盖一次|

### 5.3 博物馆灯箱 · 让版本尺替你记住哪张看过

```text
   [找标本…]   全部   图像   矢量   演示文稿   模型   技能    [来源]
    ┌ 01 ───────┐ ┌ 02 ───────┐ ┌ 03 ───────┐        封面剖面
    │   图像    │ │  选中小样 │ │  网格投影 │        出自 图册打样
    └───────────┘ └────┬──────┘ └───────────┘        V1 ━●━━━━○ V2
    ┌ 04 ───────┐      │ 浮片 16∶10                   看过渲染图 · 1 份依据
    │ 技能摘要  │      └──────────────                [引用这一版]
    └───────────┘                              托盘 ── 02 / V1   07 / V3
```

**主**为无框的图像阵列，**次**为一条向右延伸的版本尺。槽宽 176–256，高按 16∶10，槽间 16，底签 40。横纵原比例 `contain`，透明底显示细点。托盘只收 `(asset_id, version_id)`，同物两版可并排，最多 12 份，键盘按 R 加入。拖出只移除本次选择。「复制引用」复制无路径纯文本引用，交给另一项目时保留原归属。引用失效展示原因，绝不自动跳到最新版。

- 矢量图只展示安全栅格。演示文稿先取嵌入封面，有已安装且隔离的本地渲染器才提供页码。模型先给固定相机三视图，只有可信派生网格就绪才考虑后续旋转。技能显示「解决什么问题」和经筛查的用法，不执行脚本。演示文稿和技能是派生筛选，不往 `AssetType` 硬塞新枚举。
- 尺上每个点从该版证据计算。选中 V1 时新增验证明确写 V1，回 V2 后若无证据仍是「还没验证」。关联、标签、说明是资产元数据，不能代替版本证据。

|状态|画面、文案和下一步|
|---|---|
|首次空态|「把已有的图放上来看看。」原生选择只读来源或查看已登记目录|
|加载骨架|固定槽位与比例，先文字再缩略图。仅正在看的那张显示生成进度|
|正常|空格看大图，左右换版，Shift 选第二张对比。「已放入托盘 · 第 1 版」|
|冲突裁决|源文件已改变且无同哈希归档，「这一版的原件已变，不能拿新版代替」。查看其他版本|
|高敏拦截|服务端只回不可预览原因。无标题泄漏、无悬停大图、无复制和外拖|
|离线降级|只取本机引用或 CAS。外接盘不在时提示「接上原来的盘再试」，缓存不作在场证明|
|错误|损坏、超大、格式不支持分别显示「解不开 / 超过预览上限 / 暂无预览器」，其余槽位可滚动|

### 5.4 折光星轨与手稿整理桌 · 每一根线有证人

```text
 [收件箱 3]  [笔记]  [看关系]                           [只看有分歧的]
  收件纸条  ┐           来源 ◇                              ┌ 依据
  周四摘录 ─┘              ╲ 取自                            │ 第 2 段 · 条件不同
                    旧笔记 ○ ╳────○ 新笔记 ──┤              │ [两篇放在一起]
                           │ 支持                            │ [写下判断]
                         ○ 方法                              └
  显影槽    ▣    ▣    ▣    ▣    ▣    ▣    □    □    □
           接收  筛查  留源  理解  提炼  查找  连线  辨异  成稿
```

**主**为选择中的笔记与一跳证据，**次**为下沿九窗槽。选一条剪藏点「整理这一份」，也可把纸边索引拖入槽，不移动文件。默认本地规则提取。启用外部 AI 前另示将发送的内容类别、服务商与预算。进度按 `app/wiki/engine.py` 文件头和 `ingest_…` 实际顺序，不按报告中另一套概述。

|窗|后端可观察事实|纸面短句|
|---|---|---|
|1 接收|只读解析选中材料，计算内容指纹|读到 1 份材料|
|2 筛查|路径与正文均合格，失败止于此，外发为零|可以整理了|
|3 留源|登记或复用 `source_materials` 与 `01-Sources` 索引|原文出处已留好|
|4 理解|记录真实提取模式和降级原因|这次用本地规则整理|
|5 提炼|写 `knowledge`、修订和引文，原始事实与推断分行|提炼出 3 条要点|
|6 查找|排除自身，召回候选|找到 2 篇旧笔记|
|7 连线|逐条检查关系种类及 evidence，再落库|有依据的联系 1 条|
|8 辨异|识别冲突，另起裁决签。可选记忆支线仅创建 C|这两处说法不同|
|9 成稿|写 `02-Knowledge`，刷新关系索引与首页|笔记已整理好|

|关系值|读法与图形|读签先问|
|---|---|---|
|RELATED_TO|有关，细弧|哪段材料把它们放在一起？|
|DEPENDS_ON|依赖，箭头指向前置项|缺了它会怎样？|
|PART_OF|属于，方头指向整体|这是哪部分？|
|CONTRADICTS|矛盾，红色双断口|条件相同吗？|
|SUPPORTS|支持，实线与小勾|支持哪句判断？|
|DERIVED_FROM|取自，向源端渐细|原文在哪一段？|
|APPLIED_IN|用于，末端小方框|在哪次项目里用过？|

边默认采用灰墨，选中才上色。原生 `knowledge_relations` 与项目、来源、显式关联记忆投影分图例，投影画虚线、标注生成依据且不可编辑。没有证据的历史边收在「待补依据」，不装饰画布。冲突是否已裁决来自 `knowledge_conflicts.status`，不由红边数量推算。裁决只记录判断，可另行修订笔记。

|状态|画面、文案和下一步|
|---|---|
|首次空态|「把一份剪藏放进收件箱。」可从原生入口选文件，或把一段文字记成笔记|
|加载骨架|固定九个空窗，邻域加载保留中心，切换时取消旧查询|
|正常|「已成稿，另有一处说法不同。」点第 8 格直接打开对读|
|冲突裁决|上下文、两段原文和修订并排。可写判断、暂搁或注明误报，不覆写旧笔记|
|高敏拦截|第二窗红止口，后续标为未执行。硬拦截无「仍然上传」按钮|
|离线降级|标明「本地规则整理」，可用本地检索和证据关系，禁用需要外部模型的候选提取|
|错误|第 9 步失败显示「笔记已入库，导出没完成」。仅重试导出，步骤未知就显示最近一次已知进度|

### 5.5 关系引力罗盘 · 翻到上次聊过的那一页

```text
  [按亲近程度]  [按圈子]    同学   家人   合作者             [找人]
        .       ○ 阿岚        .                         ┌ 阿岚   ○○○○·  ↷
      .     (   ( 我 ) ·  )     . ──┤                   │ 合作时先发提纲
        .         ○          .                          │ 喜欢…  尽量避免…
          近  5 ───── 1  远                             ├ 上周五  讨论样张
                                                        └ [记一次见面]
```

**主**为选中的一张可翻名片，**次**为最近互动和答应要做的事。极径 `r/R = .24 + .16 × (5−closeness)`。5 最近，1 最远，空圈不显示数字。按圈子时以八类关系切扇区，圈内角度按稳定 ID 排列。碰撞先沿切线错位，再收成显示人数的纸叠。初次只有一个人就把名片放大到 360 宽，不变更其真实半径。拖动只浏览，不改变亲密度。无「多久没联系」红色催促、无推测关系评分。

翻面才申请私密字段。正面只给称呼、角色、圈子。背面有喜好、雷区、协作偏好、沟通风格和互动记录。姓名相同以组织或备注区分，不自动合并。联系信息再点一次「查看」，失焦或 30 秒后收起。记互动默认本地今天，补记过去不覆盖更晚联系日。归档人和收起某次互动分开。

|状态|画面、文案和下一步|
|---|---|
|首次空态|「先记一个常一起做事的人。」姓名必填，亲密度初始 3，可调整|
|加载骨架|正面不动，背页压出三条横线。未授权不预取私密字段|
|正常|「上次说好，周五发样张。」记一次、补后续、翻回|
|冲突裁决|名片在别处已更新，对比有变化的字段，保留本地尚未发送的互动草稿|
|高敏拦截|联系方式默认遮住。含凭据的备注拒写，提示具体字段名，不回显原值|
|离线降级|本地编辑仍可用，显示 Vault 待导出。本机断联立即合上名片并释放背面内容|
|错误|时间线失败只重载时间线，新增提交结果未知时先按请求号核对|

### 5.6 桌面机械遥测仪表匣 · 一眼看懂哪一路还没到

```text
   合起   [ ✓ 笔记  ◇ 云端  ✓ 备份 ]       展开  440 × 自适应
         ┌──────────────────────────────────────────────┐
         │ ✓ 本地笔记     [开]  ◴ 30 分     14:20  已导出 │
         │ ◇ 云端镜像     [开]  ◷ 3 小时      尚未授权   │
         │ ✓ 加密备份     [开]  ◵ 每天        校验通过   │
         │ 本次选笔记、备份                       [调整] │
         └─────────── [ 一键全同步 ] ───────────────────┘
```

**主**为三条互不代替的状态珠，**次**是一个行程 2px、宽 180 高 52 的深蓝烤漆键。开关控制自动执行，点行尾可显式「只运行这项」。旋钮点按弹出原有档位，拖动每 15° 一格，键盘可输入精确分钟，松手才保存。保留已有自定义值。自动总开关关闭时解释「自动运行已暂停，仍可手动执行」。

|通道|初始种子 / 预设分钟|本次动作与核验口径|
|---|---|---|
|本地笔记|30 / 15、30、60、360|先核对 Vault 手改，再导出无冲突项。人物只向 `04-People` 导出|
|Notion|180 / 30、60、180、360、1440|默认增量推送六库。拉取项目、知识另设明示动作，禁止暗含全量覆盖|
|备份|1440 / 360、720、1440、4320|配置目标优先，常用 D 盘。已加密、校验通过、存在第二份介质三个独立事实|

显示配置实值，不用种子覆盖用户设置。大键默认仅含启用通道，执行前列范围，停用项须在「调整」显式加入。本机未授权的云端可跳过并说明。首次外发、改变范围、强制裁决均需原生确认。各任务独立回执，**不承诺同一时间点**。想备份最新导入结果时先等导入成功，再单独备份。

|状态|画面、文案和下一步|
|---|---|
|首次空态|「还没有校验过的备份。」提供只做本地加密备份|
|加载骨架|三个哑白珠，禁用写控件，不能将未知显示为关闭|
|正常|「两项完成，云端还没授权。」点珠能看上次结果、下次时间与任务|
|冲突裁决|按镜像分列本地与对方，单项看差异。未支持的类型仅查看，不出现全局强推|
|高敏拦截|缺凭据仅通向原生设置，敏感材料停止外发。禁止退回明文备份|
|离线降级|网络中断只影响云端，未挂载目标盘明确失败，不私自另存到系统盘|
|错误|「备份已写入，校验没通过。」留住前一次可用恢复点，可只复核本次，不显示全绿|

### 5.7 多端信号桥 · 看见谁动了哪一笔

```text
  [ Ctrl K   找对象或动作…… ]                           [查看工具权限]
  Antigravity  ───○  14:02  查找笔记       ┐
  Codex        ───────◇ 14:05 请求改写     ├──┤  等你决定 · 原句未变
  Gemini       ┄┄┄   还没有记录            │          [看这次请求]
  ChatGPT      ───×  13:46 权限不足        ┘          [为什么被拦]
                   时间向右 →            只看写入   只看被拦
```

**主**为最近一笔可解释的活动，**次**为最低权限和实际授予权限的对照。四个命名通道来自登记别名，未登记客户端归「其他来源」，同一客户端的不同会话用细分轨迹。只有发生事件才画一段约 96px 的轨迹。静默仅写「最后一次活动」，没有心跳就不声称在线。点信号读动作类别、是否通过、影响对象的安全称呼和耗时，不显示提示词、参数、返回全文。点「查看工具权限」按实际目录列 39 项，权限只读。

命令盘输入「封面」先显示跨域结果，输入「记 偏好」进入草稿，输入「同步」只聚焦范围预览。输入「回到刚才」恢复上一个焦点。检索是本地确定性召回，不调用付费推理。高风险命令不存在快捷确认键。

|状态|画面、文案和下一步|
|---|---|
|首次空态|「还没记录到调用。」可看工具清单。历史会话单列|
|加载骨架|留轨道和静态客户端别名，绝不假走信号|
|正常|「Codex 查找了笔记，没改内容。」按允许、拦截、待审筛选|
|冲突裁决|同对象两个请求争同一版，先后列出，过期请求只能重新核对|
|高敏拦截|显示「这次只允许读取」或「触及受保护记忆」，不显示请求内容|
|离线降级|外网断开仍可看本机已记录活动。事件断流标末次时间并补拉|
|错误|缺历史说明「这段时间的活动没有完整记录」，不连接两段轨迹冒充连续|

### 5.8 工程检修抽屉 · 把低频操作收进桌沿

```text
   当前工作仍在原处                                      [收起 Esc]
  ╔═ 任务 ═ 用量 ═ 来源 ═ 自动化 ═ 日志 ═ 自检 ═══════════════════╗
  ║ 今天    0.36 / 2.00 美元     本月  2.75 / 10.00    [看估算] ║
  ║ 当前模型   从服务读取          [更换]       凭据  已配置       ║
  ║ 运行中   备份  ────┤  校验中                 [查看任务]     ║
  ╚══════════════════════════════════ [导出脱敏诊断] ════════════╝
```

**主**为上次选中的工具或本次失败项，**次**为与它相关的一条安全提示。下抽屉占视口高 46%，可展开至 80%。输入框仅有预算数字、来源筛选、模型选择，无密钥输入。金额同时给实际与估算，日/月独立硬限。模型切换说明「影响这个服务接下来的请求，重启后恢复配置」。不自动加额，不静默换付费服务。

任务按「运行中、等待重试、已结束」排，取消时只写「已请求停止」。来源页仅允许已登记 ID 扫描。日志按等级与时间翻阅，默认看异常。导出需告知目标是本机指定诊断目录，成功显示文件名和大小。配置凭据、变更默认备份位置与隔离恢复均进入原生管理流程，不给网页任意路径访问。

|状态|画面、文案和下一步|
|---|---|
|首次空态|「还没有任务。先检查本机是否就绪。」分项显示检查结果|
|加载骨架|用量与凭据写「正在核对」，不显示 0 美元或未配置|
|正常|「今天还可用 1.64 美元，含估算。」切换前显示旧值和新值|
|冲突裁决|模型或预算已变化，刷新差异并丢弃过期授权。任务已结束时移除取消按钮|
|高敏拦截|预算触顶显示「今天先停在这里」，可查看明细。日志不提供解除脱敏|
|离线降级|允许本地诊断和日志。已配置与已连通分开。引擎不可用显示原生重连|
|错误|导出失败显示可读原因和重试项，保留可复制的无敏感请求编号|

## 6. 前端技术栈选型与本地承载架构

### 6.1 推荐一套桌面实现，留一条可退路径

**推荐在现有 PySide6 主进程内增设可选的新工作面，装载本地打包的 React + TypeScript SPA。** 新工作面采用匹配 Qt 版本的 PySide6-Addons / Qt WebEngine 和 WebChannel。Vite 仅用于构建，产物连同字体回退、图标、Worker 打包到应用资源。用户电脑离线启动不要求 Node，不起 Vite，不从 CDN 取件。原生 Widgets 保留为默认回退和安全确认入口。跨栈增加安装体积、WebEngine 更新与回归成本，M1 要测冷启动和安装增量，通过才把新工作面升为默认。

|选择|优点|成本与判定|
|---|---|---|
|纯 Widgets + QPainter|现有 Essentials 足够，启动路径短|复杂转场、可访问图形与虚拟化需手写。保留为故障回退|
|本地 SPA + Qt 宿主|复用现有进程、运行时、原生动作与安装入口。CSS 控制触感|增加 WebEngine 进程与打包体积。选择此方案，先验证桥接与内存|
|普通浏览器 SPA|前端调试简单|浏览器端凭据、端口、跨站和本机握手需另建边界。本期只跑模拟数据|
|Tauri / 独立 WebView2|可复用系统渲染器|新增宿主、安装更新与跨进程授权。仅在 WebEngine 实测超预算时重评|

```mermaid
flowchart LR
    W["旧 Qt 视图"] --> D["DesktopServiceBridge"]
    U["本地 SPA"] --> Q["WebChannel 白名单动作"]
    Q --> B["Python 后端会话与安全投影"]
    N["原生单次确认"] --> B
    B --> F["同进程私有 ASGI 入口"]
    A["127.0.0.1 现有客户端"] --> H["公开 FastAPI 鉴权"]
    H --> X["应用服务与领域策略"]
    F --> X
    D --> X
    C["MCP 进程"] --> X
    X --> DB["SQLite WAL / SHA-256 CAS"]
    X --> T["唯一任务执行者"]
    DB --> E["提交后事件"]
    E --> B
    E --> H
```

图中 X 是共享代码和同一数据库约束，MCP 进程不共享 Python 内存。新旧入口都调用应用层，禁止网页或 Qt 视图直连 SQL。私有 ASGI 入口在进程内投递，**不监听第二个地址**。字节预览和事件复用后端服务，按 §7.3、§7.6、§7.10 转发。保留 `window.error_banner / lbl_error / navigate_to(key) / nav_list / views` 以及旧检索、人际、MCP 测试挂点。原生导航把 key 翻译成空间动作。新栈加载失败显示原因并打开旧视图，避免重复启动 Runtime。

**发行版兼容提示**　调研后段在同一工作区观察到 v2.1.0 打包改动。本文仍以指定的 v2.0.0 为基线。新增的 `packaging/pmos.spec:80–108` 中，`common_excludes` 明确排除了 QtWebEngine、QtWebEngineCore、QtWebEngineWidgets 和 QtWebChannel。现有打包配置无法直接承载本方案。**把打包验证提前到 M1 的第一天**，先交付可离线打开的最小页面，再投入完整动效。

- 保留精简 Widgets 构建。另增工作面构建配置，只在该配置解除相关排除，核对间接 Qt 依赖、WebEngine 子进程、资源包、语言包、平台插件及打包的前端资源。以发行目录启动，无开发机的 Python、Node、Qt 环境也能打开。记录两种构建的安装体积、启动时长与空闲工作集之差。
- 资源依照 `app/core/config.py:get_bundle_root()` 的只读边界打包，可写状态沿用 `get_frozen_runtime_root()`，依次尊重 PMOS_PROJECT_ROOT、PORTABLE_MODE、用户本地应用数据目录。安装与便携模式分别在新目录和带旧数据的目录验一次。不得把数据库、凭据或个人缓存打入安装包，也不能从可写数据目录加载替代脚本。若发行体积或启动未过门槛，继续使用旧端，单独评估 WebView2。

### 6.2 让引擎各管一件事

|层|确定选型|实现界线|
|---|---|---|
|页面与读签|React、TypeScript strict、CSS Modules、设计变量|复用同一 DocumentSlip、EvidencePair、VersionRuler、StatusBead。Canvas 后有等价目录|
|数据|Pydantic v2 → 私有 OpenAPI → 生成 TS 类型。TanStack Query|仅内存，按会话、实体、过滤、版本分键。受保护详情离开即清，写后失效，禁自动重试写|
|空间与流程|Zustand 保存角度、焦点、托盘。XState 管确认、审批与长任务|业务事实只留查询缓存，状态机不复制数据库，组件不猜成功|
|动作|Motion 弹簧、Web Animations、Pointer Capture|连续角度用 MotionValue 或 ref，禁止逐帧 React setState。合成只变 transform、opacity|
|图形|静态 SVG + Canvas 2D + DOM。Worker 做邻域布局和碰撞|三环几何直接算，图谱以中心分层再作有限次松弛。WebGL 只给以后经安全转换的复杂模型，首版不要求独显|
|性能与质量|TanStack Virtual、ResizeObserver、Vitest、Playwright、pytest + Qt 离屏及真机|浏览器测模拟适配器，宿主另测真实消息、系统缩放、锁屏与授权|

### 6.3 启动、缓存与流畅性预算

1. **启动**先画资源内的空盘和焦点框，后台并行握手、查星仪。第二拍才查同步、权限、待办。禁止在热路径调用 `get_dashboard_snapshot()`，它会取至多 10,000 项资产、构图、聚合备份及 Vault 状态。禁止启动时扫 D 盘、跑完整性检查、触发云同步。未就绪的统计返回未知。
2. **灯箱**每次取 48 个轻量条目。虚拟化按行，视口前后各 2 行，节点 ≤96。可视加载并发 4，后台预取 2，重解码后端并发 2。滚动换向取消过期请求。DPR 封顶 2，按槽宽选 256/640/1280，原位预览最大 1920。解码预算按 `宽×高×4` 计，普通 96 MiB、精简 32 MiB，LRU 淘汰时释放位图和对象 URL。敏感详情、原始字节、正文不写浏览器磁盘。
3. **星轨**首页最多 36 个标记，身边最多 7 个文字。图谱首载 80 节点，单视窗硬限 300 节点 / 800 边。后端先选中邻域，Worker 按 ID 固定初始角，每批 8 次、最多 64 次松弛，拖拽期间停止布局。空间索引做命中。只重绘变更层。超限给「还有分支，选一点展开」，不假称全库。切换中心中止旧计算。
4. **可持续运行**事件合并间隔 100ms，终态立即交付。无网不探测公网。隐藏窗口关闭预取与动画，回来后按事件水位追平。未保存草稿只在内存，锁屏清理私密状态。持续 2 秒帧间隔 p95 >22ms 或内存超额即停纹理、折光、阴影动画，降 DPR 到 1，保留正文与键盘。稳定 10 秒后仅在用户允许时恢复。减少动效始终优先。
5. **共存**现有 CLI 的 API 与桌面模式都能 `start_jobs=True`，而桌面另有 60 秒定时器。先取得同一库的唯一运行权，再执行重启恢复、任务消费和三端轮询。旧端、API、MCP 无执行权时只投递任务。未完成此改造前，限单宿主试用，禁止双重调度。

<a id="handoff"></a>

## 7. 给 GPT 的后端实现契约与接口增量规格

### 7.0 工作台实现补记 · 迁移 012–014

以下补记对应 v2.1.0 之后的未发布源码。其余章节保留 v2.0.0 基线审计和原始设计目标。开发时以 [工作台路由表](../app/workbench/routes.py)、[响应模型](../app/workbench/models.py) 和自动化用例为准。下列地址共用 `/api/v1` 前缀，仅通过 Qt WebChannel 交给私有 ASGI 应用。不能把这些操作挂在外部客户端使用的服务器上。

| 界面与操作 | 请求和成功响应 | 状态与约束 |
| --- | --- | --- |
| 最近工作 | `GET /spatial/orrery` → 200 `Orrery`，新增 `recent_work: list[RecentWork]`、`unverified: int` | 在选入星仪的进行中项目中按 `updated_at DESC,id DESC` 取前四项。`RecentWork` 有 `id,label,updated_at,progress,next_action`。进展和计划先脱敏再截至 140 字。续写必须读完整 `Book` 及 `rev`，不能把截断文案写回去 |
| 保存项目 | `PATCH /projects/{project_id}`，如 `{"description":"第二次打样"}` → 200 `Book` | `protected_fields` 列出不能编辑的字段。对比打开编辑器时的原值，只发送改变的键。未传值保留，未遮罩文本可显式清空。空变更或 null 返回 422，伪造受保护值返回 403。缺版本为 428，版本过期为 412 |
| 分开计数 | `GET /memories/counts` → 200 `{"unverified":7,"approvals":1}`，示例值 | `GET /memories?needs_verification=true` 与第一项共用有效期、可信度条件。`GET /approvals?status=pending` 对应第二项。前者是仍有效的 C/D 级记忆，后者是待处理申请 |
| 录入与恢复笔记 | `POST /knowledge` → 201 `Article`。`GET /knowledge/{knowledge_id}/revisions/{number}` → 200 `Snapshot`。`POST /knowledge/{knowledge_id}/rollback`，如 `{"target_revision":1,"reason":"找回原稿"}` → 200 `Article` | 路径键为 `knowledge_id`。同一未改动草稿重试复用操作编号。保存成功关闭编辑器。恢复需当前版本及本人确认，结果追加修订 |
| 同步对照 | `GET /vault/conflicts/{conflict_id}` → 200 `VaultComparison` | 只读已登记的知识与记忆。包含 `rev,base_revision,local_revision,local,remote,body_only,can_keep_local,can_accept_remote,needs_approval,awaiting_approval,comparison` 等字段。不可读取的正文不允许确认 |
| 单条裁决 | `POST /vault/conflicts/{conflict_id}/resolve`，提交 `resolution` 及对照返回的 64 位小写十六进制 `comparison` → 202 `Ticket` | `resolution` 仅允许 `keep_local` 或 `accept_remote`。本机逐条确认。失效的对照返回 409，排队后有变动则任务失败，刷新对照后再操作。选择 A 级记忆的新正文后先送交审批 |
| 裁决回看 | `GET /vault/resolutions?limit=8` → 200 `Page[VaultDecision]`，`GET /vault/resolutions/{resolution_id}` → 200 `VaultRecord` | 列表仅含编号、标题、本机版本、决定与时间。按需读取裁决时脱敏后的两份正文，不下发 Markdown 文件头。`request_approval` 仅表示送审 |
| 原稿范围 | `GET /backups/scope` 或 `PATCH /backups/scope`，如 `{"include_inbox":true}` → 200 `BackupScope` | 返回 `rev,include_inbox,secondary,offsite`。修改需要当前版本和本机确认。`GET /backups` 的每个恢复点新增 `includes_inbox,inbox_file_count,inbox_skipped_count`。范围以备份执行时的设置为准 |
| 费用 | `GET /system/usage` → 200 `Usage` | 新增 `retry_calls,failed_calls,unconfirmed_calls`，按 UTC 本月统计。相同请求组的每次尝试使用独立行，可能同时属于重试和失败，不可相加推算请求总数 |

Qt 桥用 `requestId` 传递 UUID，由宿主映射至 `Idempotency-Key`，`rev` 则映射至 `If-Match: "r3"` 这样的强版本条件。写入和回执落在同一 SQLite 事务内。重复编号与不同请求体组合返回 409。回执已经持久化、原响应已从内存淘汰时先刷新核对。分页沿用有界、不透明的 `cursor`，每页 1–100 条。锁屏撤销会话，未保存草稿和正文缓存不跨会话保留。

```mermaid
flowchart TD
    A[读取已登记笔记和 SQLite 修订] --> B{能否核对共同基线}
    B -->|否| C[冻结自动覆盖，保留双方]
    B -->|是| D{哪一端发生变化}
    D -->|两端| C
    D -->|仅本机| E[写入前再次核对磁盘原稿]
    D -->|仅镜像且正文边界可靠| F{已确认的记忆}
    D -->|都没改| Z[保持原样]
    C --> G[逐条对照，原生确认，后台复核]
    G -->|已过期| C
    G -->|保留本机| E
    G -->|采用镜像| F
    F -->|是| H[本机逐条审批并复核原稿]
    F -->|否| I[追加本机修订]
    H -->|批准且版本一致| I
    H -->|已变动| C
    E -->|落盘时又发生编辑| C
    E -->|成功| J[登记新的共同基线]
    I --> J
```

可重复检查见 `tests/test_workbench_safety.py`、`tests/test_inbox_backup.py`、`tests/test_ai_attempts.py`、`tests/test_database_and_migrations.py` 和 `workbench/smoke.py`。界面验收须同时核实名单中的全部姓名、两端原文、表单保存后的抽屉数量与真实数据库记录。

### 7.1 基线审计与存量路由全表

以下清单来自 `app/api/server.py:create_app` 装饰器的静态扫描，行号指处理函数。共 **53** 个操作，GET 24、POST 25、PATCH 4。除 `/health`，默认通过 `auth_dep`。本章表格的绝对前缀统一为 **`/api/v1`**。无前缀的 `/people` 即 `/api/v1/people`。路由表的「直」可沿用安全返回，「投」复用服务、为新工作面换安全投影，「改」需要领域或事务改造，「留」只保留原生/旧客户端，SPA 无权调用。旧客户端仍看旧契约，涉及安全的强制收紧见 §7.5、§8。

|行|现有操作|当前输入 → 输出|新端处理|
|---:|---|---|---|
|161|GET /health|无 → HealthResponse|直，仅进程存活，不推断 DB 健康|
|171|GET /projects|status,limit 100/500 → ProjectListResponse|投，游标和轻摘要|
|185|POST /projects|CreateProjectRequest → 201 Project|投，身份由后端定|
|197|GET /projects/{project_id}|ID → Project|投，去 vault_note_path，补 rev|
|205|GET /assets|project_id,asset_type,validation_status,limit 100/500 → AssetListResponse|投，分页、版号、预览能力|
|226|POST /assets|CreateAssetRequest，file_path 与 content 二选一 → 201 AssetCreateResponse|留，网页禁止传本机路径，原生默认只读引用|
|309|GET /assets/{asset_id}|ID → Asset|投，去 source_location/storage_location，补关联|
|316|PATCH /assets/{asset_id}|UpdateAssetMetadataRequest → Asset|投，只放行名称、描述、标签与用法|
|342|POST /assets/{asset_id}/validate|RecordValidationRequest → 201 ValidationSubmitResponse|改，新端强制指定已选版本与依据|
|382|GET /assets/{asset_id}/versions|ID → VersionListResponse|投，按版本读证据与验证状态|
|390|POST /search|SearchQuery，已有 offset,limit → SearchAPIResponse|投，仅资产检索。跨域走 §7.4|
|402|POST /sources/scan|SourceScanRequest → 202 JobSubmitResponse|改，限定单个已启用本地源|
|427|GET /jobs|status,job_type,limit 100/500 → JobListResponse|投，不回 payload/result 原文|
|436|GET /jobs/{job_id}|ID → JobRecord|投，安全进度与业务结果分开|
|443|POST /jobs/{job_id}/cancel|actor 查询参数 → JobRecord|投，身份从会话取，允许取消尚未完成|
|454|POST /sync/notion|NotionSyncRequest → 202 JobSubmitResponse|留，新端转受限套件推送|
|469|GET /sync/status|无 → SyncStatusResponse|直，内容只覆盖 Notion|
|488|POST /sync/notion/pull|无 → 拉取报告字典|改，入队、单独授权，默认项目和知识|
|493|GET /system/status|无 → SystemStatusResponse|投，只留健康、计数与配置布尔值|
|556|GET /system/usage|无 → UsageSummary|投，限制 by_provider 字段，补统计时区|
|565|GET /system/diagnostics|check_db_integrity 默认 true → SystemHealthReport|投，新端默认浅检，深检原生按需|
|569|POST /system/diagnostics/export|无 → exported_path,filename,size_bytes,exported_at|投，去绝对路径，二次脱敏|
|583|PATCH /projects/{project_id}|UpdateProjectRequest → Project|改，比对版本，区分本地成功与镜像失败|
|604|GET /memories|query,category,verification_status,expiration_status,min_confidence,include_inactive,limit → items 含 grade|投，列表不传整份档案|
|633|POST /memories|CreateMemoryRequest → 201 记录及 verification_grade|改，初始 D 或有依据 B，确认独立|
|653|GET /memories/{memory_id}|ID → MemoryProvenanceBundle 字典、内嵌 grade|投，修订快照逐字段筛查|
|660|PATCH /memories/{memory_id}|UpdateMemoryRequest → MemoryUpdateResult 字典|改，禁止身份/升级字段，结构化待审|
|681|POST /memories/{memory_id}/archive|ArchiveMemoryRequest → 同上|改，软状态，受保护时排队|
|695|POST /memories/{memory_id}/rollback|RollbackRequest → 同上|改，旧版 A 不借回滚恢复为新肯定|
|702|POST /memories/merge|MergeMemoriesRequest → 同上|改，多版本校验、全事务、禁止混级提权|
|716|GET /knowledge|query,source_project_id,knowledge_type,validation_status,limit → 列表字典|改，当前带词时先限量再筛，需先筛后分页|
|746|POST /knowledge|CreateKnowledgeRequest → 201 记录|改，拒绝用 api:actor 充当引文|
|770|GET /knowledge/{knowledge_id}|ID → knowledge,relations,revisions|投，补来源片段和未决冲突|
|781|PATCH /knowledge/{knowledge_id}|UpdateKnowledgeRequest → 记录|改，强制修订与来源，不能自报 verified|
|801|POST /knowledge/{knowledge_id}/rollback|RollbackRequest → 记录|改，强制比对当前版|
|813|POST /knowledge/links|LinkKnowledgeRequest → 201 关系|改，服务已查依据长度，再防重复覆盖|
|827|GET /graph|center_id,depth 1–5,include_projects/memories/sources,max_nodes 10–500 → 快照和 mermaid|改，增加 relation_types 和有界邻域|
|846|GET /conflicts|status,limit → 知识冲突列表|投，不含两端镜像冲突|
|854|POST /conflicts/{conflict_id}/resolve|ResolveConflictRequest → 冲突记录|改，限定未决及双方版号|
|865|POST /wiki/ingest|WikiIngestRequest → 单结果、聊天集合或项目结果|留，现为同步多入口，新端用选定材料任务|
|930|POST /wiki/process-inbox|use_ai 查询默认 true → 整批字典|留，不能作单份进度源|
|934|GET /sources/materials|status,limit → 已登记材料列表|投，区别未登记 Inbox 文件|
|942|GET /vault/status|无 → VaultStatus 字典|投，去路径、按需读|
|946|POST /vault/sync|无 → 导入导出计数与冲突路径|留，修复冲突保护后走套件|
|960|POST /reviews/daily|ReviewGenerateRequest → 日报及笔记路径|投，输出纯文本，镜像另报|
|966|POST /reviews/weekly|同上，days 1–90 → 周报及路径|投，同上|
|972|GET /reviews|review_type,limit → 报告列表|投，分页、过滤敏感段落|
|980|GET /agents/sessions|limit → agent_sessions 原始行|投，去 session_metadata，补真实调用流|
|987|GET /approvals|status 默认 pending → 申请列表含 payload|改，隔离摘要与单条差异|
|994|POST /approvals/{approval_id}/decide|ApprovalDecisionRequest → 审批记录|改，绑定本人、原版本和原子执行|
|1004|GET /automation/rules|无 → 规则列表|投，隐藏原始 config 和异常|
|1009|POST /automation/tick|force_all 查询默认 false → 规则报告|留，绝不作为全同步按钮|
|1013|POST /ai/switch-model|SwitchModelRequest → provider,previous_model,current_model,available_models|改，限定可用模型、运行时作用域|

目标契约按 HTTP 方法与相对路径去重共 **90 项**，46 项沿用现有方法和路径，44 项新增。原 53 项中有 7 项不向新工作面开放，分别为旧的资产导入、资产搜索、Notion 直接推送、Wiki 多入口摄取、整箱处理、Vault 直接同步与通用自动化 tick。相同路径有时只是沿用语义，响应仍需安全投影。44 项按功能拆成握手与对账 4、星仪与命令 2、记忆与审批 3、标本 4、人员与互动 11、知识与 Wiki 5、同步与备份 7、任务/信号/事件 4、来源和检修 4。先交付 M1 子集，避免把 90 项变成首屏依赖。

|首个可联调切片|后端最小实现|前端先证明什么|
|---|---|---|
|能开桌|session/open、session、session/close、health、spatial/orrery|断公网打开，看到首个真实对象，关闭即清空|
|能找到|commands/search、projects 列表与详情、assets 列表与详情|从星仪到一件标本，再原路退回|
|能信任|events/stream、jobs、jobs/{job_id}、operations/{request_id}|第二窗口改动能看见，断流重连不重投|

M1 只开放上述读取和会话动作。010 的索引尚未建立时，星仪通过有界 SQL 分组，无法辨认的格式暂归 other。其余能力缺席时使用本地模拟夹具独立评审，不在真实资料旁混入模拟对象。

**容易写错的地方**

- `docs/API_DESIGN.md` 的关系过滤未暴露给现有 REST，聊天字段实际叫 `chat_file_path`，审批值实际是 `approved/rejected`。常见列表 `total_count=len(items)` 只是这次返回量。`/search` 的 offset 和总数是另一套语义。`/system/status` 不含人物、审批和备份概况。报告旧段落出现 14 视图、34 工具，以 `NAV_ITEMS` 及 `TOOL_REQUIRED_PERMISSION` 的 15、39 为准。
- `app/core/job_manager.py` 有 15 个 JobType，`container.py` 仅注册 10 个处理器。缺 `github_sync / ai_summarization / knowledge_extraction / validation_processing / wiki_ingest`。新端必须在启动时声明实际可用能力，不能凭枚举点亮按钮。
- `service_bridge.py` 的人员、套件、日志、备份、预算等方法可作为行为参照。桥含文件操作与展示文案，不能直接把对象序列化给网页。尤其 `get_backup_overview` 会建目录及枚举磁盘，`read_recent_runtime_logs` 是读全文再截尾。
- 代码中 `server.py` 的 POST/GET 鉴权与浏览器零凭据之间有缺口。建议让**两张路由表共用一套应用服务**。现有公开 App 继续服务原客户端，新增 `create_workbench_app(runtime)` 复用路径与 HTTP 语义，仅供进程内 ASGI 适配器和隔离测试。下文所有新接口和收紧的 DTO 默认在私有 App 注册，公开 App 不挂载私有子应用。这样旧列表不会突然丢字段。公开端需要的安全修复下沉到共享服务，不能靠换 App 隔离业务越权。

### 7.2 共用类型、错误、幂等和读一致性

以下 `python` 块按出现顺序拼接即为 **Pydantic v2 契约模型**，服务端另按每组约束实现事务、跨字段验证和权限判断。使用项目已有枚举，不复制两份取值。验证时在仓库根目录和项目虚拟环境下拼接执行，无需构造 Runtime。末尾导入的 HealthResponse、SyncStatusResponse 分别用于 §7.11 与 §7.9。表内路径用花括号标路径参数，尖括号外的 JSON 可直接做请求夹具。`—` 表示无请求体。除注明外成功 200，`Page[X]` 统一为列表。所有请求字段未列即拒绝，禁止网页指定 actor、路径、鉴权、权限或任务 payload。

```python
from datetime import date
from typing import Annotated, Generic, Literal, TypeVar
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from app.core.models import AssetType, ProjectStatus, ValidationStatus
from app.core.job_manager import JobStatus, JobType
from app.memory.models import MemoryCategory, MemoryExpirationStatus, MemoryVerificationStatus
from app.memory.people_manager import RelationshipType
from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.classification.knowledge_manager import KnowledgeRelationType
from app.mcp.permissions import MCPPermissionLevel

class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)

class Patch(Data):
    @model_validator(mode="after")
    def verify_delta(self):
        fields = self.model_fields_set - {"reason"}
        if not fields or any(getattr(self, k) is None for k in fields):
            raise ValueError("请提供至少一项有效改动，不能传 null")
        return self

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,96}$")]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Note = Annotated[str, StringConstraints(min_length=1, max_length=1000)]
Unit = Annotated[float, Field(ge=0, le=1)]
Count = Annotated[int, Field(ge=0)]
Rev = Annotated[int, Field(ge=1)]
Time = AwareDatetime
Kind = Literal["project","asset","memory","knowledge","person","source"]
Provider = Literal["openai","gemini"]
Mirror = Literal["pending","synced","conflict","failed","off"]
T = TypeVar("T")

class Page(Data, Generic[T]):
    items: list[T]
    total: Count
    next_cursor: str | None
    as_of: Time

class Item(Data):
    id: Id
    rev: Rev

class Fault(Data):
    code: Id
    message: str
    request_id: Id
    retryable: bool
    field: str | None = None
    current_rev: Rev | None = None

class Receipt(Data):
    request_id: Id
    state: Literal["pending","committed","rejected","unknown"]
    target_id: Id | None = None
    result_rev: Rev | None = None
    job_ids: list[Id] = []
    code: Id | None = None

class Change(Data):
    target_id: Id
    rev: Rev
    mirror: Mirror
    affected_ids: list[Id] = []

class Ticket(Data):
    job_id: Id
    job_type: JobType
    status: JobStatus

class Revision(Data):
    number: Rev
    at: Time
    author: str
    reason: str
    operation: str

class Excerpt(Data):
    source_id: Id | None
    label: str
    locator: str
    quote: str | None
    state: Literal["available","missing","redacted"]
```

**传输规则适用本章全部增量表。**

|项|必须实现|
|---|---|
|格式|JSON UTF-8，RFC 3339 UTC 带 Z，日期 YYYY-MM-DD。样例简写 `m1` 等代表真实 ID。普通 JSON 正文上限 256 KiB，超限 413。数字、布尔在请求入口按 JSON 类型严格验证。Query 重复键只允许声明的数组|
|列表|所有 Page 接受 `limit=48`（1–100）与可省的 `cursor`。首次在同一读事务先过滤、鉴权再计总量、排序及取 limit+1。默认 updated_at 降序、id 降序。无更新时间用 created_at。特例见各组。total 仅计本会话可见量。末页 next_cursor=null|
|续页|游标是服务端内存中的随机定位号，绑定会话、集合、过滤指纹、上页末排序元组和集合变更代数，闲置 5 分钟失效。用键集比较，不跳过相等时间戳。集合变化 409 cursor_stale，过期 410 cursor_expired，跨会话或改条件 422 invalid_cursor，前端按原锚点刷新|
|缓存|JSON、事件、缩略图一律 `Cache-Control: no-store`，仅允许 §6 的进程内受控复用。详情可带 `ETag: "r7"` 作为写前置条件，不用共享 HTTP 缓存。目录和能力取数在本地会话最多复用 30 秒。受限信息每次重新授权|
|写入|所有改变业务状态的操作由后端桥附 `Idempotency-Key`（UUID，亦为 X-Request-Id），同一意图重试沿用。缺键 400。会话开闭和只读 POST 查找/揭示除外。修改已有对象另须 `If-Match: "r7"` 对应目标 rev，缺失 428，旧值 412。创建、投递独立任务、导出无前置，明示例外从各表|
|版本|记忆与知识 rev 取 current_revision，其余实体配置用新增单调版本列或 §7.12 侧表，所有写端共同维护。不得用秒级时间戳充当锁。资产 rev 是元数据并发版本，version_id 是不可变内容版本，不能混用。列表查询不自动披露完整内容|
|幂等实现|唯一键 (本机主体,操作,幂等键)，另存规范化目标、body 与前置版本的摘要。先校验权限，再查幂等，再查版本。同键异参 409 key_reused，同键同参不重复副作用。提交回执和业务变更同事务。24 小时内返回原状态码及原安全结果，敏感结果只保存对象/修订引用，重建不了则 409 result_changed 并引导查 Receipt。到期不自动重发|
|PATCH|只更新出现的字段，所有 Patch 至少一项。省略保持，显式 null 拒绝，允许清空的文本用空串、列表用 []。按 `model_fields_set` 检查后 `model_dump(exclude_unset=True)`，禁止把缺省值整表回写。可空响应字段按定义返回|
|副作用|数据库和审计、事件、待导出记录一起提交。导出、调用外部 API、文件渲染在事务之外。失败保留本地结果，mirror=failed 或任务告警，严禁让客户端重做已成功录入。长任务统一 202，完成依据 Job 与领域结果|

|HTTP|稳定代码与前端决策|
|---|---|
|400 / 401|missing_key / session_required、session_expired。401 锁住内容，重新握手|
|403|forbidden、sensitive_blocked、confirmation_required、budget_exceeded、unsafe_source。硬拦截不可通过审批放行|
|404 / 405|not_found（也用于父子不匹配或不可枚举的私密资源）/ method_not_allowed|
|409 / 410 / 412|state_conflict、source_drift、key_reused、cursor_stale、result_changed / source_missing、cursor_expired / stale_revision。先读当前版本|
|413 / 415 / 422 / 428|too_large / unsupported_preview / invalid_field、invalid_cursor、missing_evidence / precondition_required|
|429 / 500 / 503|busy / internal_error / worker_unavailable、provider_offline、feature_unavailable。429、短暂 503 带 Retry-After 秒数。只自动重试安全读，最多两次|

错误例 `{"code":"stale_revision","message":"这句话刚改过，请再看一遍。","request_id":"req7","retryable":false,"current_rev":4}`。Pydantic 422、Starlette HTTPException 和领域异常均归一为 Fault。去掉 input、ctx、堆栈、磁盘路径、原始异常和请求全文。存量 403 的 detail 不作机器协议。202 待审是有结构的受理状态，不能显示「已修改」。

### 7.3 本机握手与请求对账

```python
class Hello(Data):
    protocol: Literal[1]
    build: Name

class Session(Data):
    protocol: Literal[1]
    expires_at: Time
    app_version: str
    capabilities: list[Id]
    event_watermark: Count
    worker_ready: bool

class Closed(Data):
    closed: Literal[True]
```

|操作|Query 或 Body 样例|成功响应及约束|
|---|---|---|
|POST /session/open|`{"protocol":1,"build":"desk-1"}` Hello|200 Session，先核验宿主上下文。不返回 session_id、密钥或 Cookie|
|GET /session|—|Session，能力例 `["orrery","preview","wiki_steps","activity"]`，未支持隐藏动作|
|POST /session/close|`{}`|Closed，重复关闭返回同结果，撤销流和窗口能力|
|GET /operations/{request_id}|—|Receipt，只能读本人提交。未知返回 state=unknown，禁止据此重投|

握手建立在 Python 创建的窗口上下文上，`Hello` 只是版本协商，单靠 JSON、Header、Host 或来源都不能创建受信会话。私有 App 先验 ASGI scope 内的对象身份，无法通过 HTTP 头构造。30 分钟无人工操作锁屏，最长 8 小时，保活与后台通知不续期。协议不符 409 state_conflict，切回旧界面。写请求发送前给页面非授权用途的请求号，用于断线对账。

### 7.4 星仪、跨域命令和项目书页

```python
class Hit(Data):
    kind: Kind
    id: Id
    label: str
    hint: str
    version_id: Id | None = None

class Mark(Data):
    id: Id
    kind: Literal["project","memory","asset_group","people_group"]
    label: str
    n: Rev
    weight: Unit
    slot: Count
    filter_keys: list[Id] = []

class Orrery(Data):
    as_of: Time
    watermark: Count
    identity: Hit | None
    goal: Hit | None
    marks: list[Mark] = Field(max_length=36)
    recent: Hit | None
    approvals: Count
    conflicts: Count
    inbox: Count | None

class Find(Data):
    text: Annotated[str, StringConstraints(min_length=1,max_length=120)]
    kinds: list[Kind] = []
    limit: int = Field(7,ge=1,le=20)

class ProjectIn(Data):
    name: Name
    description: str = ""
    project_type: Name = "general"
    tech_stack: list[Name] = []
    status: ProjectStatus = ProjectStatus.ACTIVE

class ProjectPatch(Patch):
    name: Name | None = None
    description: str | None = None
    status: ProjectStatus | None = None
    tech_stack: list[Name] | None = None
    project_type: Name | None = None
    goals: str | None = None
    plan_summary: str | None = None
    progress_summary: str | None = None
    technical_notes: str | None = None
    retrospective: str | None = None

class Book(ProjectIn, Item):
    goals: str
    plan_summary: str
    progress_summary: str
    technical_notes: str
    retrospective: str
    updated_at: Time
    related: list[Hit]
    mirror: Mirror
```

|操作|Query 或 Body 样例|返回|
|---|---|---|
|GET /spatial/orrery|`?projects=8&memories=12&groups=8`|Orrery。上限分别 10、14、12，默认如例，最少 1、1、2|
|POST /commands/search|`{"text":"封面","kinds":["asset","project"],"limit":7}` Find|`list[Hit]`，只读，空 kinds 搜全部，最多 20 条，不翻页，更多进该域|
|GET /projects|`?status=active&q=图册&limit=20`|Page[Hit]，status 可省略|
|POST /projects|`{"name":"图册打样"}` ProjectIn|201 Book，origin 固定 manual|
|GET /projects/{project_id}|—|Book，related 各域最新 3 条，更多由对应列表查询|
|PATCH /projects/{project_id}|`{"progress_summary":"封面已定"}` ProjectPatch|Book，先存本地再异步刷新项目笔记|

为保证每次选点可复现，在同一事务抓取 `watermark` 和快照。核心每类取 active、A 优先于 B、再按更新时间和 ID 降序的首项，未通过敏感检查的跳过。内环只取 active 项目。中环取 active/expiring_soon，未确认只显示安全简称。与 `recent` 同项可同时出现在盘面和读签。`recent` 取最近更新的活跃项目，空则 null。权重定义 `fresh=1/(1+max(0,距更新整日数)/14)`，项目与记忆 `weight=fresh`。标本按 §7.6 的 facet、人脉按 relationship_type 聚类，`weight=.6×fresh(最近项)+.4×ln(1+n)/ln(1+同类最大n)`。先按权重取名额，再按稳定 ID 排序发从 0 起连续 slot。两类分占 groups 的上取整与下取整，超额在各类最后一槽合成「其余」，filter_keys 返回当次集合的非入选键，点击时传重复的 facet 或 relationship_type 查询参数作同字段并集。普通簇只有一个键，非簇为空数组。无成员不建簇。权重只控制点径 `4+5×weight`，不表示信任。

前端半径为 `.41/.65/.87 R`，内中环 `θ=2π×slot/N + 用户偏移`。外环各类单独编号，标本 `θ=π+(slot+.5)π/N`，人脉 `θ=(slot+.5)π/N`，屏幕 y 向下。`x=cx+r cosθ, y=cy+r sinθ`。不传像素，不把旋转写回数据库。扇区内选中项用短引线对到刻线，越界循环不把人脉转成标本。`inbox=null` 表示还没取得索引，`conflicts` 只统计 open 知识冲突。检索排序按精确名称、前缀、分词命中分桶，桶内更新时间和 ID 降序，命令先去重，命中不含路径。列表的 `q` 与 `query` 均为 1–120 字，省略即全部，使用本地 FTS 与中文子串补召回，禁止拼接 SQL 或向日志写词。

### 7.5 记忆、单条盖印与审批

```python
class MemoryIn(Data):
    title: str = Field("",max_length=200)
    content: str = Field(min_length=1,max_length=8000)
    category: MemoryCategory
    source_id: Id | None = None
    verification_status: Literal["unconfirmed","source_backed"] = "unconfirmed"
    confidence: Unit = 0.7
    related_memory_ids: list[Id] = []
    tags: list[Name] = []
    expires_at: Time | None = None

    @model_validator(mode="after")
    def check_source(self):
        if self.verification_status == "source_backed" and not self.source_id:
            raise ValueError("有材料支持的记忆必须关联来源")
        return self

class MemoryPatch(Patch):
    title: str | None = Field(None,max_length=200)
    content: str | None = Field(None,min_length=1,max_length=8000)
    category: MemoryCategory | None = None
    tags: list[Name] | None = None
    related_memory_ids: list[Id] | None = None
    reason: Note

class MemoryCard(Item):
    title: str
    category: MemoryCategory
    verification_status: MemoryVerificationStatus
    verification_grade: Literal["A","B","C","D"]
    expiration_status: MemoryExpirationStatus
    confidence: Unit
    updated_at: Time

class MemoryFile(MemoryCard):
    content: str
    source: Excerpt
    tags: list[str]
    expires_at: Time | None
    related: list[Hit]
    revisions: list[Revision]
    impacted: list[Hit]

class Confirm(Data):
    intent: Literal["confirm_this_memory"]
    reason: Note

class Retire(Data):
    mode: Literal["archived","expired","revoked"]
    reason: Note

class Rollback(Data):
    target_revision: Rev
    reason: Note

class Compare(Data):
    id: Id
    rev: Rev

class Merge(Data):
    primary_id: Id
    duplicates: list[Compare] = Field(min_length=1,max_length=10)
    reason: Note

class Applied(Change):
    grade: Literal["A","B","C","D"]
    operation: str

class Waiting(Data):
    approval_id: Id
    target_id: Id
    status: Literal["pending"]
    base_rev: Rev

class ReviewItem(Item):
    target_id: Id
    base_rev: Rev | None
    status: Literal["pending","approved","rejected"]
    action_type: str
    summary: str
    requested_by: str
    created_at: Time
    can_approve: bool

class Diff(Data):
    field: str
    before: str
    after: str

class ReviewDetail(ReviewItem):
    changes: list[Diff]
    source: Excerpt

class Decision(Data):
    decision: Literal["approved","rejected"]
    note: str = Field("",max_length=1000)

class Decided(Data):
    approval: ReviewItem
    applied: Applied | None

class Snapshot(Data):
    revision: Revision
    title: str
    content: str
    source: Excerpt
    grade: Literal["A","B","C","D"] | None
```

|操作|Query 或 Body 样例|返回与前置|
|---|---|---|
|GET /memories|`?query=封面&category=preferences&verification_status=ai_inferred&expiration_status=active&min_confidence=0.3&include_inactive=false`|Page[MemoryCard]，原查询项均可省，min_confidence 0–1|
|POST /memories|`{"content":"喜欢看剖面图","category":"preferences"}` MemoryIn|201 MemoryFile，B 要求可追溯 source_id|
|GET /memories/{memory_id}|—|MemoryFile。把 memory_id/current_revision 映为 id/rev，受保护内容先核验|
|GET /memories/{memory_id}/revisions/{number}|`number=2`，路径正整数|Snapshot，按本条历史快照读，仅比较|
|PATCH /memories/{memory_id}|`{"content":"更喜欢浅色封面","reason":"补上条件"}` MemoryPatch|200 Applied 或 202 Waiting，reason 以外至少一个变更|
|POST /memories/{memory_id}/confirm|`{"intent":"confirm_this_memory","reason":"我核对过这句话"}` Confirm|200 Applied，仅当前单条 B/C/D，受信确认后操作为 confirm|
|POST /memories/{memory_id}/archive|`{"mode":"archived","reason":"已结束"}` Retire|200 Applied 或 202 Waiting|
|POST /memories/{memory_id}/rollback|`{"target_revision":2,"reason":"恢复原措辞"}` Rollback|200 Applied 或 202 Waiting，新建修订，不改旧快照|
|POST /memories/merge|`{"primary_id":"m1","duplicates":[{"id":"m2","rev":2}],"reason":"同一句"}` Merge|200 Applied。If-Match 对主条，逐个校验副条，任一不同则全部 412|
|GET /approvals|`?status=pending&limit=20`|Page[ReviewItem]，默认 pending，按 created_at 降序|
|GET /approvals/{approval_id}|—|ReviewDetail，允许展示的字段逐一 diff，禁止 payload_json|
|POST /approvals/{approval_id}/decide|`{"decision":"approved","note":"已核对原文"}` Decision|Decided，If-Match 对申请，批准还要核验 base_rev，拒绝时 applied=null|

**落印的最小往返样例**。申请修改与确认是不同命令。示意 ID 不具有授权含义，下面的例子没有任何密钥字段。

```http
POST /api/v1/memories/m1/confirm HTTP/1.1
Content-Type: application/json
If-Match: "r3"
Idempotency-Key: 826700b7-156d-406a-b688-50404c4880da
X-Request-Id: 826700b7-156d-406a-b688-50404c4880da

{"intent":"confirm_this_memory","reason":"我核对过这句话"}
```

成功 HTTP 200 对应 `{"target_id":"m1","rev":4,"mirror":"pending","affected_ids":["k1"],"grade":"A","operation":"confirm"}`。同一条记录的后续受保护改写若返回 HTTP 202 `{"approval_id":"ap1","target_id":"m1","status":"pending","base_rev":4}`，保持第 4 版，打开待审签。不能只根据镜像 pending 判断有待审批。

**必须先改服务再开放印章。** `memory_manager.py:_is_automated_actor` 按前缀判断，默认 `api_client` 不在自动化前缀里。现有请求允许传 actor、显式确认布尔值，MCP 也有 user_authorized。C→A 有专门守卫，D→A、创建、回滚、合并和镜像写回不能依赖同一个前缀判断。服务器把认证主体分为外部调用、自动任务、本人窗口。任何外部输入的 `actor="user"` 或 true 都不能证明按过确认键。现有允许直接自报的旧测试须改为受信上下文测试，并补伪造身份反例。

1. 新建默认 D，来源可核对才允许 B。AI 候选只能 C/D。A 级唯一入口是单条 Confirm 或在原生窗口明确亲述的等效命令。后端原生窗展示本次原句、来源、版号，返回的一次性授权仅在后端内存，绑定对象、动作、正文摘要、会话和 rev，60 秒过期。未确认 403，非有效记录或已 A 409。复用 `MemoryManager.confirm_memory` 的操作语义与默认 confidence=0.95，保留旧来源、推断历史、影响范围，追加修订，回读同一条。
2. 现实现受保护改写可能**先建审批再抛 PermissionDeniedError**，且检测主要覆盖正文、失效状态和分类。新增应用命令统一保护 A 的实质及来源变更，先筛查再写待审，返回 202 Waiting。对相同目标、基线、动作及拟变更做唯一待审约束。过时申请不可批准，只能拒绝后重提。旧缺基线的申请 `can_approve=false`，不可补猜版本。
3. 现 `decide_approval` 仅对 `memory_update_user_stated` 有应用逻辑，执行改写与更新审批分两次写。重构为单写事务，锁定 pending、校正 rev、验证允许字段、更新记忆/FTS/修订/审计、置 approved、写事件。其他 action 没有执行器则只可拒绝。批准改写 A 要本人核对**新句**，不得拿审批批量改变等级。
4. 含 A 的合并和跨等级合并 409，首版只合并同级非 A 正常条目，副条软标 merged，记录全部来源与去向。回滚不恢复高于现值的等级，历史 A 到当前非 A 只恢复文字并置 D，随后另行亲认。当前 A 回滚须审批。B 改正文丧失材料支持时退 D。外部 AI 改 B 不得承接 B。任何分支禁止跳过敏感筛查。变更事务内核对修订，不能先查后无条件覆盖。

### 7.6 灯箱、版本证据与安全预览流

```python
Facet = Literal["image","svg","slides","model","skill","other"]
PreviewKind = Literal["raster","excerpt","none"]

class Tile(Item):
    name: str
    asset_type: AssetType
    facet: Facet
    project_id: Id | None
    version_id: Id
    version_number: Rev
    validation_status: ValidationStatus
    preview: PreviewKind
    updated_at: Time

class Specimen(Tile):
    description: str
    tags: list[str]
    usage_instructions: str
    related: list[Hit]

class AssetPatch(Patch):
    name: Name | None = None
    description: str | None = None
    usage_instructions: str | None = None
    add_tags: list[Name] | None = None

class Edition(Data):
    id: Id
    version_number: Rev
    file_size: Count
    created_at: Time
    change_description: str
    validation_status: ValidationStatus
    evidence_count: Count
    archived_copy: bool
    preview: PreviewKind
    views: Count

class ProofIn(Data):
    asset_version_id: Id
    validation_type: ValidationEvidenceType
    result: ValidationOutcome
    details: Note
    environment: str = Field("",max_length=200)

class Proof(ProofIn):
    id: Id
    created_at: Time

class Proven(Data):
    record: Proof
    asset_id: Id
    computed_status: ValidationStatus
    rev: Rev

class Reference(Data):
    asset_id: Id
    version_id: Id
    version_number: Rev
    text: str

class PreviewText(Data):
    version_id: Id
    text: str
    truncated: bool

class Preparing(Data):
    state: Literal["rendering"]
    retry_ms: int = Field(ge=250,le=5000)
```

|操作|Query 或 Body 样例|返回|
|---|---|---|
|GET /assets|`?facet=svg&project_id=p1&validation_status=verified&q=剖面&limit=48`|Page[Tile]，另可选 asset_type，同一 facet 多值取并集，不同条件相交|
|GET /assets/{asset_id}|—|Specimen，正文与用法按文本展示|
|PATCH /assets/{asset_id}|`{"add_tags":["剖面"]}` AssetPatch|Specimen，元数据与标签同事务|
|GET /assets/{asset_id}/versions|`?limit=20`|Page[Edition]，version_number 降序|
|GET /assets/{asset_id}/versions/{version_id}/evidence|`?limit=20`|Page[Proof]，created_at 降序，不回 evidence_uri 原值|
|POST /assets/{asset_id}/validate|`{"asset_version_id":"v1","validation_type":"rendered_image","result":"passed","details":"核对过印刷样张"}` ProofIn|201 Proven。If-Match 对资产，核对该版属于该资产|
|GET /assets/{asset_id}/reference|`?version_id=v1` 必填|Reference，text 固定 `pmos:asset/a1/version/v1`，仅纯文本，不注册 URI 启动器|
|GET /assets/{asset_id}/thumbnail|`?version_id=v1&size=256`|200 二进制或 202 Preparing。size 默认 256，限 256/640/1280|
|GET /assets/{asset_id}/preview|`?version_id=v1&size=1280&view=1`|200 二进制或 PreviewText，生成中 202 Preparing。size 默认 1280，限 640/1280/1920，view 默认 1|

历史尺的状态按 `ValidationManager.compute_status_from_records` 分组计算，无证据 unverified，仅失败 rejected，失败混其他 partially_verified，存在通过且无失败 verified，其余 partially_verified。只在目标为当前版时刷新 `assets.validation_status`。新建版本的验证从头开始。旧版 `archived_copy` 只指是否拥有同哈希 CAS 对象，完整性在读取时另验。`asset_versions` 没有单独验证列。历史证据若 details 为空由投影提供「旧记录未附说明」并标明，不能伪造依据。

**筛选与流协议**

- 后端在导入或后台索引时生成 facet。优先级为明确的技能清单或技能标签 → 已识别演示文稿容器 → svg → model_3d → 图像或栅格渲染 → other。不得把所有文档当 PPT、所有脚本当技能。`views=0` 表示无像素视图，PDF/PPT 页或模型视角从 1 算，越界 422。只有封面就返回 1。技能用摘要占位，固定视图 1 的正文走 PreviewText，缩略图无支持返回 415。
- 两条流都要求 version_id。按 `(asset_id,version_id)` 同查，查不到 404。先过 §8 文件授权再取同哈希 CAS，否则只读该版登记文件。引用已变化 409 source_drift，文件不在且无 CAS 410 source_missing。校验失败禁止取「最近一版」代替。敏感排除和受限资产默认不产出画面或引用。
- 二进制使用 FastAPI `StreamingResponse`，OpenAPI 200 同时声明 `image/webp` 与 `image/png` 的 `type:string, format:binary`，文本响应为 `application/json`。安全衍生物完成后才分 64 KiB 输出，设置 Content-Length、X-Content-Type-Options=nosniff、Cache-Control=no-store，不透传文件名、Range 或元数据。长边 ≤size，不放大小图。取消消费释放句柄。原始 SVG、HTML、模型、Office、脚本字节永不进入渲染层。
- 解码首期上限为输入 64 MiB、展开后 128 MiB、单张 32 MP、衍生输出 8 MiB、单任务 5 秒。文字先在 256 KiB 上限内筛查完整内容，再取 UTF-8 边界内 12 KiB。超限 413。SVG 禁外链、实体、脚本、foreignObject 后在隔离进程栅格化。PPT 只读受限 ZIP 白名单封面。模型仅吃无需外部依赖的受支持几何数据。缺安全渲染器时 415，明确显示可用能力。不得拉起用户的 Office 或执行宏。
- 内存缓存键 `(session,asset_id,version_id,content_hash,size,view,renderer_version,policy_rev)`。同键只生成一次，202 例 `{"state":"rendering","retry_ms":350}`，客户端按提示且仅可见时重取，10 秒后停，界面手动重试。命中也要复核授权及引用可用性。无浏览器持久缓存，无原图下载接口。

### 7.7 人际关系与互动 CRUD

```python
Closeness = Annotated[int, Field(ge=1,le=5)]

class ProfileFields(Data):
    name: Name
    nickname: str = ""
    organization: str = ""
    role: str = ""
    relationship: str = ""
    relationship_type: RelationshipType = RelationshipType.OTHER
    closeness: Closeness = 3
    how_met: str = ""
    first_met_date: str = ""
    last_contact_date: str = ""
    birthday: str = ""
    contact_info: str = ""
    likes: str = ""
    dislikes: str = ""
    traits: str = ""
    work_preferences: str = ""
    communication_style: str = ""
    notes: str = ""
    tags: list[Name] = []
    related_project_ids: list[Id] = []
    related_memory_ids: list[Id] = []

from pydantic import create_model
def partial_model(source: type[Data]) -> type[Data]:
    return create_model(source.__name__+"Patch", __base__=Patch, **{
        n: (Annotated[f.annotation | None, *f.metadata] if f.metadata else f.annotation | None, None)
        for n,f in source.model_fields.items()
    })

ProfileFieldsPatch = partial_model(ProfileFields)

class Person(Item):
    display_name: str
    role: str
    organization: str
    relationship_type: RelationshipType
    closeness: Closeness
    last_contact_date: str
    status: Literal["active","archived"]
    updated_at: Time

class Back(Person):
    profile: ProfileFields
    contact_hidden: bool
    mirror: Mirror

class Contact(Data):
    contact_info: str
    hide_after_seconds: Literal[30]

class Archive(Data):
    archived: bool

class InteractionIn(Data):
    interaction_date: date
    summary: str = Field(min_length=1,max_length=2000)
    channel: Name = "线下见面"
    follow_up: str = Field("",max_length=1000)
    mood: str = Field("",max_length=80)

InteractionInPatch = partial_model(InteractionIn)

class Interaction(InteractionIn, Item):
    person_id: Id
    created_at: Time
    archived: bool

class TimelineChange(Data):
    interaction: Interaction
    person_rev: Rev
    last_contact_date: str
    mirror: Mirror
```

|操作|Query 或 Body 样例|返回和前置|
|---|---|---|
|GET /people|`?q=阿岚&relationship_type=friend&min_closeness=3&include_archived=false&limit=48`|Page[Person]，均可省，亲密度 1–5，按 closeness、last_contact_date、id 降序|
|POST /people|`{"name":"阿岚","relationship_type":"colleague","closeness":4,"work_preferences":"先发提纲"}` ProfileFields|201 Person。可同名，不自动合并|
|GET /people/{person_id}|—|Back，核验可看背面后才取，profile.contact_info 固定空串，contact_hidden 表示有隐藏内容|
|POST /people/{person_id}/reveal-contact|`{}`|Contact，仅本人再次解锁，强筛查、禁缓存，失败 403|
|PATCH /people/{person_id}|`{"closeness":5,"likes":"纸质样书"}` ProfileFieldsPatch|Person，If-Match 对本人记录，不能把遮罩空值带回|
|POST /people/{person_id}/archive|`{"archived":true}` Archive|Person，false 恢复，不删除历史|
|GET /people/{person_id}/interactions|`?include_archived=false&limit=30`|Page[Interaction]，按 interaction_date、created_at、id 降序|
|POST /people/{person_id}/interactions|`{"interaction_date":"2026-12-12","summary":"讨论样张","follow_up":"周五发提纲"}` InteractionIn|201 TimelineChange，If-Match 对人物|
|GET /people/{person_id}/interactions/{interaction_id}|—|Interaction，父子不匹配返回 404|
|PATCH /people/{person_id}/interactions/{interaction_id}|`{"follow_up":"样张已发"}` InteractionInPatch|TimelineChange，If-Match 对互动|
|POST /people/{person_id}/interactions/{interaction_id}/archive|`{"archived":true}` Archive|TimelineChange，If-Match 对互动，false 恢复|

- 人物和互动 CRUD 的删除均为**可恢复软归档**。现 `PeopleManager` 有增、列和物理删除互动，没有修改互动、互动版本或墓碑。不得直接接 `delete_interaction`。新增互动归档列、版本和索引，旧端删除按钮也应转相同命令。已归档人物不收新互动，409。人物归档不级联抹掉互动。
- `classmate/mentor/friend/family/colleague/senior/industry/other` 严格对应模型。写入日期 YYYY-MM-DD 或空，生日另许 MM-DD，校验真实日期。互动不得晚于本机今天。旧值无法解析只显示原文字，不参与日期距离。其它自由文本每项 ≤2000，列表各 ≤64，关联 ID 查存在且去重。筛查所有字段含标签和随访。仅在用户明确编辑联系方式时单发该字段。
- 新增 `manual_last_contact_date` 隔离手填日期。迁移时若旧值等于最新互动，视作系统派生，保留旧值在迁移快照供核对，其余填手工基线。增改、归档、恢复均在同事务重新求 `max(手工基线, 未归档互动日期)`，刷新人物 rev、FTS、审计、导出待办。相关 SQL 在服务层。改动后通知人物、时间线、星仪失效。人物 Vault 单向清单须排除软归档互动，既有镜像只标已归档，不静默移除旧文件。

### 7.8 知识、证据图、整理任务与复盘

```python
class Writing(Data):
    title: Name
    content: str = Field(min_length=1,max_length=30000)
    source_citations: list[Note] = Field(min_length=1,max_length=32)
    knowledge_type: Name = "concept"
    core_concepts: list[Name] = []
    applicable_conditions: str = ""
    limitations: str = ""

class NewWriting(Writing):
    source_project_id: Id | None = None
    source_asset_ids: list[Id] = []

class EditWriting(partial_model(Writing)):
    reason: Note

class LinkIn(Data):
    source_knowledge_id: Id
    target_knowledge_id: Id
    relation_type: KnowledgeRelationType
    evidence: str = Field(min_length=4,max_length=1000)
    confidence: Unit = 0.75

    @model_validator(mode="after")
    def reject_self_link(self):
        if self.source_knowledge_id == self.target_knowledge_id:
            raise ValueError("不能把同一条知识连到自身")
        return self

class Edge(Data):
    id: Id
    source_id: Id
    target_id: Id
    relation_type: KnowledgeRelationType
    evidence: str = Field(min_length=4)
    confidence: Unit
    origin: Literal["record","projection"]
    source: Excerpt | None

class Node(Hit):
    entity_id: Id
    degree: Count
    conflict_ids: list[Id]

class Network(Data):
    nodes: list[Node]
    edges: list[Edge]
    truncated: bool
    missing_evidence_count: Count
    watermark: Count

class Clash(Item):
    a: Hit
    b: Hit
    a_rev: Rev
    b_rev: Rev
    summary: str
    evidence: str
    severity: Literal["low","medium","high"]
    status: Literal["open","resolved","dismissed"]
    resolution_note: str

class Resolve(Data):
    status: Literal["resolved","dismissed"]
    resolution_note: Note
    a_rev: Rev
    b_rev: Rev

class Article(Writing, Item):
    source_citations: list[Note] = Field(default_factory=list)
    source_project_id: Id | None
    facts: list[str]
    inferred_notes: list[str]
    extraction_mode: str
    validation_status: ValidationStatus
    sources: list[Excerpt]
    revisions: list[Revision]
    conflict_ids: list[Id]
    relations: list[Edge]
    mirror: Mirror

class Material(Item):
    title: str
    source_type: str
    state: Literal["inbox","processing","processed","failed","archived"]
    updated_at: Time

class WikiIn(Data):
    inbox_id: Id | None = None
    title: Name | None = None
    text: str | None = Field(None,min_length=1,max_length=30000)
    project_id: Id | None = None
    use_ai: bool = False
    preferred_provider: Provider | None = None
    extract_memories: bool = False

    @model_validator(mode="after")
    def check_source(self):
        if (self.inbox_id is None) == (self.text is None):
            raise ValueError("请选择一份收件或输入一段文字")
        if self.inbox_id and self.title is not None:
            raise ValueError("收件标题从材料读取")
        if not self.use_ai and (self.preferred_provider is not None or self.extract_memories):
            raise ValueError("本地规则模式不调用模型")
        return self

class Stage(Data):
    step: int = Field(ge=1,le=9)
    state: Literal["waiting","running","done","skipped","blocked","failed","warning"]
    at: Time | None
    code: Id | None = None

class WikiRun(Data):
    job_id: Id
    status: JobStatus
    stages: list[Stage] = Field(min_length=9,max_length=9)
    extraction_mode: Literal["ai_openai","ai_gemini","deterministic_offline"] | None
    source_id: Id | None
    knowledge_id: Id | None
    conflict_ids: list[Id]
    candidate_memory_ids: list[Id]
    relation_count: Count
    deduplicated_source: bool

class Period(Data):
    target_date: date | None = None
    end_date: date | None = None
    days: int = Field(7,ge=1,le=90)
    save_to_vault: bool = True

class Report(Data):
    id: Id
    review_type: Literal["daily","weekly"]
    period_start: date
    period_end: date
    title: str
    summary: str
    mirror: Mirror
```

|操作|Query 或 Body 样例|返回|
|---|---|---|
|GET /knowledge|`?query=打样&source_project_id=p1&knowledge_type=concept&validation_status=unverified`|Page[Hit]，先过滤再分页|
|POST /knowledge|`{"title":"封面","content":"纸张影响颜色","source_citations":["打样记录 第3段"]}` NewWriting|201 Article，默认 unverified，拒绝空引文和 actor 占位|
|GET /knowledge/{knowledge_id}|—|Article，关系和冲突指本条。历史缺引文显示「来源待补」提示，不计有效引文|
|PATCH /knowledge/{knowledge_id}|`{"content":"同样油墨在两种纸上颜色不同","reason":"注明条件"}` EditWriting|Article，保留真实引文，禁止更改事实来源身份|
|GET /knowledge/{knowledge_id}/revisions/{number}|路径 number 为正整数|Snapshot，grade=null|
|POST /knowledge/{knowledge_id}/rollback|`{"target_revision":1,"reason":"恢复原条件"}` Rollback|Article，旧快照若缺来源先补引文|
|POST /knowledge/links|`{"source_knowledge_id":"k1","target_knowledge_id":"k2","relation_type":"SUPPORTS","evidence":"打样记录第三段比较了两种纸张"}` LinkIn|201 Edge。禁止自环。同向同类已存在 409，不隐式覆盖|
|GET /graph|`?center_id=k1&depth=2&relation_types=SUPPORTS&relation_types=CONTRADICTS&max_nodes=80&include_projects=true&include_memories=true&include_sources=false`|Network。中心可省，深度 1–5，节点 10–300，其余默认如例，未传种类取全部|
|GET /conflicts|`?status=open&limit=30`|Page[Clash]，按 created_at 降序，只返回可见双方|
|POST /conflicts/{conflict_id}/resolve|`{"status":"resolved","resolution_note":"纸张不同，两项都保留","a_rev":1,"b_rev":3}` Resolve|Clash，If-Match 对冲突，另核对两实体，已裁决 409|
|GET /sources/materials|`?status=processed`|Page[Material]，已登记来源，不下发 origin_uri|
|GET /sources/materials/{source_id}|—|Excerpt，安全节选 ≤600 字，定位符去路径和查询参数|
|GET /wiki/inbox|`?limit=30`|Page[Material]，只列受控收件索引，按更新时间降序|
|POST /wiki/runs|`{"inbox_id":"in7","use_ai":false}` 或 `{"title":"摘记","text":"两张样纸","use_ai":false}` WikiIn|202 Ticket，job_type=wiki_ingest，inbox 模式 If-Match 对材料|
|GET /wiki/runs/{job_id}|—|WikiRun，非此类型 404，stages 固定 1 到 9|
|GET /vault/status|—|VaultView，见 §7.9|
|POST /reviews/daily|`{"target_date":"2026-12-12","save_to_vault":true}` Period|Report，拒绝显式 end_date/days|
|POST /reviews/weekly|`{"end_date":"2026-12-12","days":7}` Period|Report，拒绝 target_date，日期默认按服务当前报告周期|
|GET /reviews|`?review_type=weekly`|Page[Report]，按 period_end、id 降序|

现有 `KnowledgeGraphEngine.build_graph` 先限量取近期实体，并遍历关系，再投影和裁剪，旧节点可能缺席。新增查询先按中心查主键，若不存在 404。按广度分层双向找邻接，保留有向语义，类型筛选对显式边及投影同时生效。按深度、未决冲突优先、ID 排序，裁去端点缺失的边。只在可见集合计算 degree，超限 `truncated=true`。未指定中心取最近知识。同 ID 跨表歧义时可追加 `center_kind=knowledge|memory|project|source`，Node.id 和 Edge 两端以 `kind_原始ID` 标识防碰撞，Node.entity_id 留给详情查询。POST 链接仍用原始知识 ID，返回的 Edge 采用同样的组合端点 ID。禁止把服务返回的 Mermaid 字符串当作 HTML 执行。

**Wiki 必补四处**

1. `VaultManager.list_inbox_files` 当前按已处理 origin_uri 排除，改写同名文件可能被忽略。建后台索引，仅后端保存规范化位置、大小、mtime、内容哈希。inbox_id 不由相对路径直接编码。投递与消费两次核对文件版本，拒绝离开根目录或已变化的输入。只接受 inbox_id 与 text 二选一。text 可选标题。禁止 URL、HTML、任意路径。`use_ai=false` 时禁止 preferred_provider 与 extract_memories=true。外发先过本人授权、筛查与预算。
2. `_register_default_job_handlers` 新增 WIKI_INGEST，先验证工作器可用。现有 INBOX_PROCESS 仅批量结果，不能模拟九步。给引擎注入可选进度观察器，按 §5.4 的九个边界记录开始、成功、降级、失败及时间。4/5、7/8 在代码中部分合并，拆出可验证回调，未执行写 skipped。步骤 2 硬拦截后余项 skipped，任务 failed。可恢复的外部提取失败写 warning 和真实模式。禁止本地大模型或静默付费切换。可选候选支线限 C，现代码 confidence 上限 0.75。
3. `source_materials.status=processed` 在第 3 步就可能写入，来源去重也不保证知识去重。补独立运行表，以来源哈希、项目、提取选项与管线版本做指纹。重复任务返回原 job_id。已写知识则复用 knowledge_id。阶段 5 的知识落库与检查点同事务，失败恢复不得重建知识。第 9 步导出失败走镜像重试，不再调用 AI。
4. 新知识按段保留原文摘录、事实、推断与来源定位。现 `is_ai_inferred` 是篇级标志，不能断言每句都是原文。旧稿无法定位时写「这段还没核对原文」，不猜分段。`source_citations` 缺失的历史记录允许读取空列表，新增和修改仍须非空。单条知识的 provenance 不承诺原件必在 CAS。

### 7.9 自动同步、冲突与加密备份

```python
RuleId = Literal["rule-vault-sync","rule-notion-sync","rule-encrypted-backup"]

class Schedule(Patch):
    enabled: bool | None = None
    interval_minutes: int | None = Field(None,ge=5,le=10080)

class Lane(Data):
    rule_id: RuleId
    rev: Rev
    enabled: bool
    interval_minutes: int = Field(ge=5,le=10080)
    last_run_at: Time | None
    next_due_at: Time | None
    is_due: bool
    last_status: Literal["never_run","queued","ok","warn_conflict","error","skipped_no_token","unknown"]
    last_success_at: Time | None
    credential_ready: bool
    active_job_id: Id | None
    issue_code: Id | None
    conflict_count: Count

class Suite(Data):
    automation_enabled: bool
    any_enabled: bool
    items: list[Lane] = Field(min_length=3,max_length=3)

class RunSuite(Data):
    include_obsidian: bool
    include_notion: bool
    include_backup: bool

    @model_validator(mode="after")
    def require_lane(self):
        if not (self.include_obsidian or self.include_notion or self.include_backup):
            raise ValueError("至少选择一项")
        return self

class RunLane(Data):
    rule_id: RuleId
    status: Literal["queued","already_running","skipped_no_token","error"]
    job_id: Id | None
    code: Id | None

class RunReply(Data):
    items: list[RunLane]
    partial: bool

class VaultView(Data):
    initialized: bool
    notes: Count
    inbox: Count
    conflicts: Count
    as_of: Time

class MirrorClash(Item):
    provider: Literal["vault","notion"]
    entity_type: str
    entity_id: Id
    label: str
    changes: list[Diff]
    can_accept_remote: bool
    can_keep_local: bool

class ChooseSide(Data):
    resolution: Literal["keep_local","accept_remote"]

class Backup(Data):
    id: Id
    created_at: Time
    verified_at: Time | None
    location_label: str
    encrypted: bool
    verification_status: str
    status: str
    total_size_bytes: Count
    secondary_verified: bool | None
    offsite_verified: bool | None
```

|操作|Query 或 Body 样例|返回|
|---|---|---|
|GET /automation/sync-suite|—|Suite，顺序固定笔记、云端、备份|
|PATCH /automation/sync-suite/{rule_id}|`{"enabled":true,"interval_minutes":45}` Schedule|Lane，If-Match 仅对规则配置，未知 ID 404，2 分钟 422|
|POST /automation/sync-suite/run|`{"include_obsidian":true,"include_notion":true,"include_backup":true}` RunSuite|任一新排队 202 RunReply，否则 200 RunReply。全 false 422|
|GET /sync/status|—|现有 `app.api.schemas.SyncStatusResponse`，按 by_status 分组|
|POST /sync/notion/pull|`{}`|202 Ticket，明确拉取并核验，复用 notion_sync 新增受控操作类型|
|GET /sync/conflicts|`?provider=notion&limit=20`|Page[MirrorClash]，provider 必填 vault 或 notion，按检测时间倒序|
|POST /sync/conflicts/{conflict_id}/resolve|`{"resolution":"keep_local"}` ChooseSide|202 Ticket，If-Match 对单条争议，需原生确认|
|GET /backups|`?limit=20`|Page[Backup]，按 created_at、id 降序，仅读 backup_records|
|POST /backups/{backup_id}/verify|`{}`|202 Ticket，按记录定位，受控 backup 处理器走 verify_only 分支，不新建包|

示例为队列收到请求的瞬间，下列结果不表示写了两份备份。

```json
{"items":[
  {"rule_id":"rule-vault-sync","status":"queued","job_id":"j1","code":null},
  {"rule_id":"rule-notion-sync","status":"skipped_no_token","job_id":null,"code":"not_configured"},
  {"rule_id":"rule-encrypted-backup","status":"already_running","job_id":"j2","code":null}
],"partial":true}
```

- `AutomationManager.get_sync_backup_suite / update_rule_schedule / run_sync_backup_suite / poll_due_sync_and_backup` 是现有入口。沿用 5–10080 分钟的服务限制，不能按 SQL 的 ≥1 放宽。自动轮询每 60 秒只处理启用到期项，手动运行按明确勾选，不改变 enabled。仅后端强制 `via_job_queue=True`。上次调度、上次成功、正在运行分别从规则、终态、活跃任务读。缺失插件或 worker 时 503。未能确定数据就显示未知。
- 现有返回 `{results,errors}`，job 的 pending 映射为 queued，already_running 必须查回在跑的 job_id。只回请求的通道，含 skipped 或 error 即 partial=true，各行独立。必须把 `_has_active_job` 的先查后投改为校验与入队共事务，联动轮询、旧入口、MCP。相同操作复用，不同意图占同一通道返回 busy。不得把拉取任务展示成推送完成。`queued` 不等于 ok，`completed` 也可能有业务冲突。备份校验任务不会改变自动创建周期。
- 六库是 `projects/assets/versions/knowledge/validation_records/sources`。`pull_remote_changes` 默认只拉项目和知识。`NotionSyncEngine.resolve_conflict` 的 keep_local 目前调用全量强推，accept_remote 重置锚点并按类型拉取。**禁止直接挂成单条按钮**。新增只处理一个 mapping 的处理器，记录两侧指纹与远端编辑基准。执行前再核对，基准变化停止、重取差异。保留现有整分钟时间偏差修复与重试。远端不支持条件写时仍有并发窗口，保留远端原值快照并回读校验。无法确保不覆写时禁用强推，只提供对读。非项目/知识默认不接受远端覆盖。
- 当前 Vault 先导入再 `sync_all_to_vault`，出口遍历写回且有知识/记忆 1000、项目/人 500 的上限。新增统一输出保护，冲突、外部已改或无法判定时跳过受影响文件，刷新首页、日常自动写、Wiki 导出均走同一守卫。A 级正文的 Vault 手改进入待审，不能继承旧调用的 `explicit_user_confirmation=True`。两侧均留快照，只允许显式处理授权的受控镜像，永不改用户投入的剪藏或资产。超限改游标分批。vault_job 报告含冲突时写 warn_conflict。
- 备份强制加密、包含 DB 与配置范围内 CAS、完成后验证，默认位置从 runtime 读取。`status=completed && encrypted && verification_status=verified` 且记录指向本次包才出现绿色勾。`secondary_verified/offsite_verified=null` 说明无独立校验材料。路径存在不能证明 3-2-1 完成。恢复与目录变更留原生隔离流程。

### 7.10 任务、SSE 与多端信号桥

```python
class Job(Item):
    job_type: JobType
    status: JobStatus
    progress: Unit
    message: str
    cancel_requested: bool
    retry_count: Count
    next_retry_at: Time | None
    updated_at: Time
    outcome: Literal["ok","warning","blocked","error"] | None
    issue_code: Id | None
    related_id: Id | None
    can_retry: bool

class Tool(Data):
    name: Id
    min_permission: MCPPermissionLevel

class Agent(Data):
    id: Id
    client: str
    project_id: Id | None
    started_at: Time
    ended_at: Time | None

class Activity(Data):
    id: Id
    at: Time
    client: str
    tool: Id
    required: MCPPermissionLevel
    granted: MCPPermissionLevel
    action: Literal["read","write","run"]
    decision: Literal["allowed","blocked","pending","failed"]
    reason_code: Id | None
    duration_ms: Count
    target: Hit | None

class Event(Data):
    seq: Count
    topic: Literal["job","sync","approval","memory","project","asset","person",
                   "wiki","knowledge","conflict","activity","system","reset"]
    entity_id: Id | None
    rev: Rev | None
    at: Time
    step: int | None = Field(None,ge=1,le=9)
    progress: Unit | None = None
    request_id: Id | None = None
```

|操作|Query 或 Body 样例|返回|
|---|---|---|
|GET /jobs|`?status=running&job_type=backup&limit=20`|Page[Job]，过滤可省，按 updated_at、id 降序|
|GET /jobs/{job_id}|—|Job，message 来自白名单模板，不透传 progress_message、result、payload|
|POST /jobs/{job_id}/cancel|`{}`|Job，If-Match 对任务，终态 409，运行中只保证收到请求|
|POST /jobs/{job_id}/retry|`{}`|202 Ticket，If-Match 对失败任务，仅 can_retry=true。新任务关联原任务|
|GET /agents/sessions|`?limit=20`|Page[Agent]，started_at 降序，无 session_metadata|
|GET /agents/tools|—|`list[Tool]`，从 TOOL_REQUIRED_PERMISSION 排序生成，按运行版本核对|
|GET /agents/activity|`?client=Codex&decision=blocked&action=write&limit=20`|Page[Activity]，过滤可省，按 at、id 降序|
|GET /events/stream|`?after=104` 或 `Last-Event-ID: 104`|200 text/event-stream，每帧 data 为 Event，无分页，头优先|

**事件到界面的映射**

|topic|entity_id 对象|收到后只做这些事|
|---|---|---|
|job、wiki|任务 ID|合并同任务进度，终态读取 Job 或 WikiRun，补全真正完成的步骤|
|sync、approval|规则 ID 或审批 ID|刷新一条线路或待审签。若批准写成新记忆，另有 memory 事件|
|memory、project、asset、person|业务主键|失效对应详情、目录与星仪，编辑中的旧稿保留并提示变化|
|knowledge、conflict|笔记或争议 ID|更新证据栏及可见邻域，图的位置不重排|
|activity、system|调用 ID 或空|刷新允许查看的活动或系统状态，不携带敏感业务字段|
|reset|空|暂停合并，取快照、重建订阅、重读可见详情|

**SSE 帧与重新连接**。示例中的最后一个空行是帧界。规则参考 [MDN 事件流格式](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)。

```text
id: 105
event: wiki
retry: 2000
data: {"seq":105,"topic":"wiki","entity_id":"j7","rev":6,"at":"2026-12-12T08:05:00Z","step":5,"progress":0.55}

```

```mermaid
sequenceDiagram
    participant U as 工作面
    participant B as 后端桥
    participant S as 事件表
    participant J as 任务执行者
    U->>B: 取快照与水位 w
    B->>S: 读取 seq 大于 w 的事件
    J->>S: 事务提交状态与事件
    S-->>B: 按 seq 递增交付
    B-->>U: 只发变更提示
    U->>B: 重取受影响资源
    alt 断流且水位仍可用
        B->>S: 从最后已处理序号续读
    else 事件过期或队列溢出
        B-->>U: reset 后重取授权快照
    end
```

- 事件表使用 SQLite 自增 seq，不依赖单进程内存。启动先取带水位的快照，再从该水位订阅。无 after 则从已授权时的最新水位开始。每 15 秒 `: ping`，读端断流 2/4/8/16/30 秒带轻微抖动重连。保留最近 24 小时且最多 50,000 条，客户端队列上限 256。水位过旧、超前、恢复换库或慢消费者溢出发送 `event: reset` 后断流，reset 不作为业务提交。空库 reset 允许 seq=0，普通事件 seq≥1。重复 seq 丢弃，收到未知 rev 只触发读取，不推测变更。事件不得塞入正文、路径或凭据。会话过期立即结束，关闭任务视图不取消任务。不可用时只轮询可见任务（2 秒）与未决摘要（30 秒）。
- `GET /events/stream` 是后端接口，Python 桥与 SSE 共用一个异步增量读取器，发 Qt signal。不经 JS EventSource 传鉴权。流测试直接对 ASGI send 帧做断言，别用等到 EOF 才返回的整包读取。禁代理缓冲和压缩攒包。
- 任务真值 `pending → running → completed / failed / retry_scheduled / cancelled`，到期重试再进入 running。`cancel_requested=true` 不保证回滚已提交步骤。重复重试先核原结果，禁止任意复制旧 payload。新增重试白名单只含可幂等扫描、镜像待办、具备检查点的 Wiki 和只读校验。正在写加密包、结果未知的远端写均先核对。
- `app/mcp/tools.py:_record_agent_session` 由创建项目上下文等路径记录，不能据此还原所有读写。`permissions.py` 当前分层为 read 20、candidate_submission 11、metadata_update 6、admin 2。示例 `memory_read / people_create / memory_update / sync_notion` 各属一层，层级从低到高。新埋点放在实际工具分发外层，覆盖权限拒绝、验证失败、成功读取、已提交写与排队。一次调用一个 call_id，不记录参数与输出。客户端名标清「登记名称」，不等于可信身份。只读请求也需新活动记录才可点亮信号。

### 7.11 检修、来源与模型

```python
from app.api.schemas import HealthResponse, SyncStatusResponse

class Source(Data):
    id: Id
    label: str
    source_type: str
    enabled: bool
    last_scanned_at: Time | None
    pending_count: Count

class Scan(Data):
    source_id: Id
    incremental: bool = True

class Rule(Data):
    rule_id: Id
    rev: Rev
    name: str
    enabled: bool
    risk_level: Literal["low","high"]
    interval_minutes: Rev
    last_status: str

class Toggle(Data):
    enabled: bool

class Budget(Data):
    daily_limit_usd: float = Field(ge=0)
    monthly_limit_usd: float = Field(ge=0)
    per_task_max_tokens: int = Field(ge=256)

class Usage(Budget):
    rev: Rev
    daily_spend_usd: float
    monthly_spend_usd: float
    daily_actual_usd: float
    daily_estimated_usd: float
    monthly_actual_usd: float
    monthly_estimated_usd: float
    total_calls: Count
    total_tokens: Count
    budget_paused: bool
    timezone: Literal["UTC"]
    scope: Literal["runtime"]

class Model(Data):
    provider: Provider
    rev: Rev
    configured: bool
    enabled: bool
    current_model: str
    available_models: list[str]

class Switch(Data):
    provider: Provider
    model: Name

class System(Data):
    app_name: str
    version: str
    configured: dict[Literal["openai","gemini","local_api","github","notion"],bool]
    migrations: list[str]
    job_worker_running: bool
    file_monitor_running: bool
    models: list[Model]

class Check(Data):
    name: str
    state: Literal["ok","warning","failed","unknown"]
    message: str

class Exported(Data):
    filename: Name
    size_bytes: Count
    exported_at: Time

class LogLine(Data):
    at: Time
    level: Literal["DEBUG","INFO","WARNING","ERROR","CRITICAL"]
    component: str
    message: str
    request_id: Id | None
```

|操作|Query 或 Body 样例|返回|
|---|---|---|
|GET /health|—|HealthResponse，仅公开旧应用允许匿名|
|GET /sources|`?limit=20`|Page[Source]，按 label、id 升序，含登记的 GitHub 源，无本机路径|
|POST /sources/scan|`{"source_id":"s1","incremental":true}` Scan|202 Ticket。缺 ID 不扫描全部，非本地或未启用 422|
|GET /automation/rules|—|`list[Rule]`，5 条默认规则，三端项跳到套件|
|PATCH /automation/rules/{rule_id}|`{"enabled":false}` Toggle|Rule，仅 rule-inbox-auto 与 rule-daily-summary，其他走 §7.9，高风险 403|
|GET /system/status|—|System，不返回 masked_preview、指纹、环境变量或原始配置|
|GET /system/usage|—|Usage，rev 为预算配置版本，UTC 日月，不随用量变动|
|PATCH /system/budget|`{"daily_limit_usd":2,"monthly_limit_usd":10,"per_task_max_tokens":32000}` Budget|Usage，三值一并验证，If-Match 对预算，原生确认，非持久化|
|POST /ai/switch-model|`{"provider":"gemini","model":"gemini-2.5-pro"}` Switch|Model，样例取自旧测试，实际必须在该服务当前 available_models 内，If-Match 对 provider|
|GET /system/logs|`?level=WARNING&limit=50`|Page[LogLine]，按 at 倒序，仅最近 500 条脱敏缓存，level 精确匹配|
|GET /system/diagnostics|`?check_db_integrity=false`|`list[Check]`，默认 false，true 返回 403，深检留原生|
|POST /system/diagnostics/export|`{}`|201 Exported，固定本机目录，文件名限 basename，不接受路径|

预算读 `CostController.get_usage_summary`，默认配置日 2 / 月 10 美元、单任务 32000，实际取运行值。金额最多两位小数，0 表示禁止有成本的请求。切换读取 provider.default_model()，不能只读 YAML。现 `update_limits` 是逐字段改内存，必须先完整验证再一次生效。新端仅修改当前运行时，明确提示重启恢复。多进程并发必须共享预算预留账本或统一经过执行者，无法约束时禁用外部 AI 动作。计划成本超限、估价缺失或未获外发许可拒绝请求，计入未结算预留，结算按网关实际/估算口径展示。外部费用最终以提供商账单为准。

`GET /system/logs` 新建服务端有界尾读与脱敏索引，丢弃未识别格式，去除换行注入和异常原文。诊断固定允许字段表二次过滤。敏感规则、凭据轮换、目录注册、候选准入、历史项目导入、GitHub 深度分析、恢复、备份位置均**保留原生处理**。网页动作只映射为 `openNative(view)`，允许值 `sources / assets / credentials / backups / diagnostics`，由宿主映射旧视图，不能传可执行命令或路径。未实现的原生子操作不得标为已完成。

### 7.12 数据落点、事务与开发交付顺序

|迁移|既有权威数据|设计结论|
|---|---|---|
|001|projects、assets、asset_versions、validation_records、asset_tags/relations、agent_sessions、jobs、audit_logs、source_registry 与 FTS|版本行禁止 UPDATE，验证外键指向版本。资产 hash 不是事件 ID|
|002|scan_runs、source_file_state、discovery_candidates、github_repositories|候选不等于已入库。仅登记源可扫，GitHub 外部引用不自动验证|
|003|ai_usage_records、failed_ai_analyses、knowledge_assets、knowledge_relations、knowledge_fts|不下发失败响应摘录。knowledge_assets 只到资产，版本钉选留本地托盘|
|004|jobs 的进度、结果、取消、重试、非空幂等键唯一索引|队列去重已有基础，HTTP 重放和跨触发器互斥仍需补|
|005|notion_databases、notion_sync_mappings、backup_records|按 entity_type+entity_id 识别镜像，旧 sync_records 不能代表六库|
|006|source_materials、personal_memories、memory_revisions、knowledge_revisions、knowledge_conflicts、people_entities、review_reports、vault_sync_state、pending_approvals、automation_rules|记忆主键 memory_id，等级与状态分立，审批表本身无基线修订。项目与知识扩展列在这次加入|
|007|people_entities 扩展、people_fts、person_interactions|互动表没有 updated_at、撤回标志或 rev，联系人有 1–5 约束|

新增迁移由后端工程师在各阶段实施。建议仅追加下列迁移，编号以实现时下一个空号为准。**本轮没有生成 SQL 或改动迁移**。应用前先热备并验证，复用 MigrationRunner 校验，不改 001–007。所有命令统一写队列，事务内调用接受同一 connection 的服务方法，禁止写队列嵌套等待。连接提交后才通知渲染器。

|建议批次|最小新增结构与索引|一致性要求|
|---|---|---|
|008 并发与回执|entity_versions(kind,id,rev) 联合主键。operation_receipts(principal,operation,key,digest,state,target_id,result_rev,job_ids,created_at) 联合唯一。ui_events(seq INTEGER PRIMARY KEY AUTOINCREMENT,topic,entity_id,rev,at,safe_data)。mirror_outbox(kind,id,rev,provider,state) 联合唯一|存量非修订实体从 1 起，新旧写端一起维护。追加变更代数、时间清理索引。回执不得存原始请求|
|009 人与记忆|pending_approvals 增 base_rev、request_digest。person_interactions 增 updated_at、archived_at。人物增 manual_last_contact_date。索引 (person_id,archived_at,interaction_date,created_at,id)|同一 pending 意图唯一，历史审批无基线拒绝直接批准。迁移前后核对人数、互动数与旧日期|
|010 读模型与整理|assets(updated_at,id)、projects(status,updated_at,id) 索引。asset_facets(asset_id,version_id,facet,views)。inbox_index(id,internal_ref,hash,rev,state)。wiki_runs(job_id,fingerprint,source_id,knowledge_id,mode,checkpoint)。wiki_steps(job_id,step,state,at,code) 联合主键|步骤 1–9 检查约束，同一有效指纹唯一。内部引用只在后端。对结构化推断新增按 knowledge_id、revision、段号定位的出处表|
|011 调度与活动|scheduler_lease(db_id,owner,epoch,expires_at)、lane_claims(lane PRIMARY KEY,job_id,operation)、mirror_conflicts(id,provider,entity_id,base_local,base_remote,rev,state)、agent_activity(call_id,at,client,tool,required,granted,decision,action,duration_ms,target_id,reason_code)、budget_reservations(request_id,amount,period,state)|按 at 与 (client,at) 建索引。每库仅一个恢复者。租约 30 秒、10 秒续期、epoch 防旧执行者提交，过期先核对外部结果。单通道并发唯一，预算预留串行|

建议在 `app/api/` 增私有路由与 DTO，`app/core/` 放应用命令、授权上下文、读模型和事件服务，`app/desktop/` 只负责资源、窗口与消息适配。先从 DTO 生成 OpenAPI 并冻结请求夹具，桌面和后端共同跑同一批成功、拒绝、断流样例。使用 pytest 的 tmp_path、新建测试库和 mock 服务，禁止连接生产数据。下表是实现时必须写出的测试断言，并非本轮已跑的回归。

|建议测试名|最小输入与关键断言|
|---|---|
|test_private_scope_and_redaction|仅伪造 Host、Origin、actor 或 true 均无法开会话或升 A。含测试哨兵的 422、导出、事件不回显|
|test_orrery_snapshot_page|同一时间戳造 130 个对象，48+48+34 无重复。写入后续页 409，星仪 ≤36、单人不重复|
|test_approval_race|两窗口持 r3 请求批准同一条，只有一个修订 r4，第二次 409/412。同键重放返回首个结果|
|test_no_grade_shortcut|C、D、跨级合并、旧 A 快照、Vault 手改、MCP 自报授权逐一拒绝越权。本人单条成功才出现 confirm 修订|
|test_version_isolation|V1 通过后导入 V2，V2 未验证。预览 V1 不取 V2，跨资产版号 404，漂移 409，丢失 410|
|test_people_timeline|亲密 0、6 为 422。同人补录较早互动不倒退，修改最新、软归档、恢复重算，跨人改互动 404|
|test_suite_races|轮询与点击并发每路仅一任务。无 Notion 凭据跳过，5/10080 可存，4/10081 拒绝。核验失败无绿勾|
|test_one_mapping_only|两个冲突只裁决其一，第二个映射和远端字节不变。检测到 Vault 双改后导出不会覆盖|
|test_wiki_resume|缺 AI 走规则，缺依据拒边。第 5 步后模拟中断，重启仅一条知识。第 9 步重试不再次付费|
|test_sse_replay|105 后断流，重新订阅只取 >105，过期 reset，同事务回滚无事件，锁屏停止推送|
|test_tools_and_spend|比较权限表 39 项，成功读与越权各一条活动。两次并发只够一次预算时仅一次出网|
|test_exports_and_preview|越界、重解析点、改过的引用、损坏缩略图、超限容器、内嵌外链全部安全拒绝。原件 SHA-256 和修改时间不变|

## 8. 安全、隐私与工程边界设计

### 8.1 让前端永远没有可保管的密钥

```mermaid
sequenceDiagram
    participant W as 资源内工作面
    participant Q as Qt 宿主
    participant B as Python 后端
    participant R as 私有应用服务
    Q->>B: 注册受信窗口与临时能力
    Q->>W: 加载固定应用资源
    W->>Q: open 协议与构建号
    Q->>B: 白名单动作与绑定窗口
    B->>R: 进程内 scope 校验
    R-->>W: 能力和水位，无凭据
    W->>Q: 请求写入单条对象
    Q->>B: 校验来源、参数与动作
    B->>Q: 需要时弹原生差异确认
    Q-->>B: 本人决定，绑定本次变更
    B->>R: 事务校验版本和权限
    R-->>W: 安全 DTO 或 Fault
```

1. 宿主只装载内置的 `qrc:/workbench/index.html` 和打包资源，使用无持久存储的独立 [QWebEngineProfile](https://doc.qt.io/qt-6/qwebengineprofile.html)，禁远程调试、下载、新窗口、导航到任意页面、远程资源与本地任意文件。仅可信主框架绑定 [Qt WebChannel](https://doc.qt.io/qt-6/qtwebchannel-javascript.html)。新导航、渲染器崩溃、锁屏即撤销，默认拒绝 iframe、Service Worker、剪贴板自动读取。
2. 页面只有枚举操作 `call(op,params,requestId)`、取消安全读和事件信号。op 由私有路由清单生成，例如 `memory.confirm`，服务端固化方法、路径模板、允许的查询键与体模型，禁止任意 URL、任意调用 Python 对象和通用文件操作。路径段按 Id 校验。Qt 不暴露 runtime。后端用单独异步循环调私有 ASGI，UI 线程不等网络、SQL 或解码。字节流由桥限流，以 ≤64 KiB 原始块编码分段转交，最多 2 张在途，每张接收完组 Blob，关闭 revoke，后台只传派生物。
3. 私有 scope 必须持有同进程注册对象的引用，和活动窗口、应用代次绑定。关闭后清除该引用。页面及其消息、URL、环境配置、LocalStorage、会话存储、日志、剪贴板永远没有 API Key、Token、签名链接或加密主密钥。现有 `CredentialManager` 的 masked_preview 也不进入新 DTO。凭据由后端专用 Windows DPAPI 管理流程处理。状态仅「已配置 / 未配置 / 无法读取」。拒绝在页面实现录入、复制、显示或轮换密钥。
4. 公开 Uvicorn 只允许 `127.0.0.1:8765`（端口按实际配置），启动验证必须拒绝其他地址、allow_non_loopback=true 和关闭鉴权。现 `validate_bind_host` 允许更多回环别名，此为产品收紧。只接受固定 Host 和回环 peer，忽略转发头，不信任随机端口服务，禁重定向。公开旧 API 沿用后端 DPAPI 管理的 Bearer 或 X-API-Key，仅健康检查匿名，生产禁公开交互文档。**新工作面不经公开 API 领票**，没有 Web 登录表单。
5. 公开端生产 CORS 允许来源为空，拒绝携带浏览器 Origin 的业务请求（包括 null），无 Origin 的原生客户端仍强制鉴权。私有 App 不挂 CORS。现 `server.py` 为配置来源、allow_credentials=false、GET/POST/PATCH，不能解决网页身份。开发浏览器仅连同源 mock，无生产代理。Host、Origin 只作附加检查，参考 [OWASP 来源核对指南](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)。不启用通配符加凭据组合。
6. CSP 以 `default-src 'none'` 起步，脚本只允内置资源，禁止 eval，样式允许受控构建样式和动效所需的属性，图像限内置与 blob，`connect-src 'none'`，禁止对象、表单、远端字体与框架。Worker 静态资源在打包宿主实测，受限时退回分帧布局。渲染 Markdown 时关闭原生 HTML 和远程图片，路径、URL、代码和 Mermaid 都按不可信文本处理。桥被调用也必须过领域授权，不能仅依靠 CSP。

### 8.2 原件、镜像与敏感内容

|边界|执行方案与停止条件|
|---|---|
|数据库与原件|SQLite WAL 与 SHA-256 CAS 是唯一权威记录和受管内容。引用模式可能没有归档字节。用户源目录、Skill、模型、PPT、剪藏只读。无删除、重命名、移动、覆盖、还原到原位置的页面能力|
|路径|仅通过已登记 ID 反查。限定允许的本机根或确切授权文件，拒绝网络路径、设备路径、备用数据流、越界和未授权链接。打开只读句柄后按 [Windows 最终路径 API](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfinalpathnamebyhandlew) 验证卷、最终路径与目录边界，检查重解析点。同一句柄限量读入隔离缓冲并校验 hash 后处理，禁止检查完重新按路径打开|
|内容|读前做分类和路径筛查，输出前再查节选、元数据、标签、引文、日志与错误。已知凭据模式永久阻止，无「仍然显示」。自动筛查无法证明任意图片不含秘密，未知或高风险图像不生成预览，需人工在受控原生流程审定。OCR 未接入时不宣称检查了图中文字|
|隐私|联系方式和人物私密内容按字段、按时限授权。遮罩先由服务端省略内容，不能用 CSS 糊住 DOM 真值。确认窗仅接受已筛查可展示的业务信息。失焦先遮罩，锁屏清查询、位图、事件缓冲、命令历史及受保护草稿|
|镜像|仅允许服务写受管 Vault 文件与已授权 Notion 数据库。项目和知识的受控拉取要过字段白名单、敏感筛查、修订与冲突保护。私人资料不因在本机可见就进入云端。监控排除 CAS、备份和受管输出，防自触发循环|
|高风险|外发、预算调整、确认 A、审批、敏感归档与冲突覆盖须看对象、来源、前后差异、影响范围。原生窗默认焦点「取消」。用户点同意后再次验版本，超时、换窗、内容变动均失效。硬拦截没有审批通道|
|系统运维|备份密钥、凭据和明文不随诊断导出。禁止自动上传。确认安全过滤覆盖归档中的配置范围。诊断包用合成敏感标记做回归。原生恢复只到隔离目录，校验报告独立展示|

### 8.3 已知边界与退路

这套设计针对单人 Windows 桌面、误操作、网页跨站、本地接口误用和不可信材料。无法替代 Windows 用户隔离，也无法保证同权限恶意进程或已失陷系统上的保密性。若私有桥、原生授权或 WebEngine 打包尚未验收，新端仅开放模拟数据或已审查的只读功能，继续用原生桌面。文件预览、冲突裁决、付费模型按能力逐项开启，禁用时写出具体原因。

## 9. 前后端并行分阶段实施路线图

```mermaid
flowchart LR
    A["M1 公共协议与只读桌面"] --> B["M2 记忆 / 人物 / 标本"]
    A --> C["M3 图谱 / Wiki / 三端"]
    B --> D["M4 信号桥 / 检修 / 发布"]
    C --> D
    B -. "复用版本与审核策略" .-> C
```

|里程碑|前端交付物|GPT 后端交付物|联合联调验收点与退路|
|---|---|---|---|
|M1 看见并找到|内置工作面、首屏瓷盘、命令盘、项目只读签、目录模式、降级开关。先实现 1440 与 1024 两张关键画面|私有应用、窗口握手、会话隔离、008 读模型基础、聚合、检索、任务只读、事件水位、DTO 与 OpenAPI 夹具|断公网从快捷方式打开并找到一个真实授权的测试项目。伪造会话 403/401。旧端仍可运行。冷启超标先压缩资源、延后图谱，不强制替换旧端|
|M2 核对并复用|单条记忆对读、原生确认、人物翻面与时间线、灯箱虚拟化、版本尺与托盘|一次应用 009 与完整 010，先启用资产索引。统一权限与乐观锁、人员与互动接口、不可变版本投影、安全缩略图。先位图与文本，再扩展格式|C→A 必须本人单条，双窗口冲突可复现。V1 通过 V2 空白。补录和归档日期可逆。无渲染器显式降级|
|M3 整理与保护|星轨、九窗槽、冲突对读、三端仪表匣、备份校验|启用 010 整理表，一次应用完整 011，先启用调度和镜像。实际九步回调、受控单项同步、单映射裁决、后台租约、加密校验和事件重放|断流恢复后不重复入库。模拟缺授权与 D 盘缺失。第二个镜像冲突保持不动。单条安全性未过时仅开放对读|
|M4 可观测与切换|信号桥、用量与模型、任务、日志、诊断、全键盘、200% 放大和低性能档|启用 011 剩余能力，补齐 MCP 全工具活动、跨进程费用控制、日志白名单与故障回退。冻结兼容测试|新旧入口共存只一名调度者。39 工具权限一致，越权有据可查。全部 DoD 留证后才切默认。退回旧视图不降级数据库|

迁移一旦应用即冻结，若需拆分则在首发前重编号，后续仅追加。前端用固定数据跑正常、空、冲突、待审、错误、离线夹具，后端对同版本夹具做契约测试。每次里程碑交付 OpenAPI 差异、测试报告、同尺寸前后截图、帧耗时记录与剩余风险。变更只按开关放量，任何回退均保留用户的权威数据与已完成修订。

<a id="acceptance"></a>

## 10. 视觉与体验验收清单（DoD）

验收使用隔离库和合成数据，固定随机种子 19。参考机器运行 Windows 11、4 核及以上、16 GB、SSD、集显、60Hz，记录实际 CPU/GPU、缩放、Qt 与构建版本。基准 48 项目、2500 资产含 300 组多版本、3000 映射、5000 记忆、1000 人、10000 次互动、10000 知识与 40000 边。另跑零数据、单人、仅有引用、未授权、无网和无备份盘。以下全是待验证目标，不是测试结果。

### 10.1 外观与操控

- [ ] 1440×900、1280×720、1024×768，100%/125%/150%/200% 检查。盘心、读签切口和准线偏差 ≤2 CSS px，无横向截字、双重滚动或焦点丢失。
- [ ] 静止 30 秒无自转、闪烁或粒子。首屏最多 7 个可读标签，1 人时无假星群，0 人时仍可创建。四弧方位、母版色值、星核与左上光向一致。
- [ ] 色弱和灰度图仍可分别认出四级材料、冲突和过期。正文对比度 ≥4.5:1，重要非文本控件 ≥3:1，焦点可见，热区 ≥44×44。
- [ ] 第 2 章七条高频路径逐一用鼠标和纯键盘走通。中文输入法未上屏时不提交。Esc 后回到原版本、原对象、原槽，滚动偏差 ≤4px。
- [ ] 第 4 章七段动作逐帧核对，按键行程 2±0.5px，超时和拒绝不落印，失焦无卡键，减少动效时无惯性、翻转、飞粒或非必要位移。
- [ ] 第 5 章 8×7=56 组页面状态分别留截图和可执行出口，错误可见且有恢复方法。首次空态无捏造数据。

### 10.2 性能与离线

|待测项|采样方法|签收线|
|---|---|---|
|离线冷启|发行包禁公网，30 次独立进程启动，分别记壳可见与首个真实对象可操作，另记重启 Windows 后首次|p95 壳 ≤1 秒，可操作 ≤2.5 秒，暖启 ≤1 秒。不得把骨架计作可操作|
|聚合与检索|预热 5 次后各 100 次，含无空格中文与旧项目|服务端 p95 星仪 ≤120ms，查找 ≤100ms，首屏聚合 JSON ≤48 KiB|
|拨盘与滚动|每场景连续 30 秒 ×3，采集呈现帧、长任务和输入时间|普通档平均 ≥55fps，帧间隔 p95 ≤20ms，输入至首帧 p95 ≤50ms，无单次 >100ms 主线程阻塞。精简档 ≥30fps|
|灯箱|2500 项来回滚动 5 趟，快速换版 50 次|占位立即出现，已缓存浮片 p95 ≤100ms，普通 4MP 位图冷预览 p95 ≤700ms。DOM 槽 ≤96，解码缓存 ≤96 MiB，无错版闪回|
|大图谱|从排名靠后的旧节点展开两跳、拖动、切换中心 20 次|首个有用邻域 p95 ≤500ms，节点/边不超上限，无悬空边，超限明显提示|
|任务反馈|记录提交事务结束至信号抵达 100 次，模拟断流与积压|正常 p95 ≤500ms，重连 5 秒内开始对账，不重复投递，空闲时无连续绘制|
|长期占用|连续开关抽屉、预览和图谱 100 次，比较第 10 与 100 次静置回收后的内存|渲染堆增长 ≤20 MiB，跟踪宿主及子进程总工作集，无残留流、对象 URL 或未释放文件句柄|

### 10.3 数据与安全签收

- [ ] 对照 53 个存量操作做兼容审查，逐条记录安全收紧导致的行为变化。私有 OpenAPI 与 TS 生成产物无漂移，§7.12 断言全部通过。
- [ ] 业务库、CAS、Vault 和用户源目录权限隔离。200 次预览、引用、导出、同步后，对照用户原始文件名、哈希、修改时间、数量，差异为零。拒绝任意路径、越界引用、链接逃逸与未授权文件。
- [ ] 生产监听仅 127.0.0.1。其他网页、旧 API 主体、MCP、自动任务均不能取得窗口能力或代替本人盖印。锁屏后所有未用授权失效。
- [ ] 用合成哨兵检查 DOM、无障碍树、桥消息、异常、网络记录、磁盘缓存、诊断包与事件，凭据零命中。不把真实密钥用于测试。
- [ ] A 级确认、审批、合并、回滚、冲突裁决保留来源、操作者、时间、修订和变更说明。相同意图重放零重复副作用。没有无依据关系自动进入正式图。
- [ ] 默认自动轮询不启动未授权外发。预算触顶不增加、不静默走其他付费服务。缺网络、缺授权、未执行、冲突和已验证备份五种状态能明确区分。
- [ ] 仅在测试介质执行加密备份、损坏包拒绝、隔离恢复与完整性核验。单一 D 盘包不标记异地已完成。旧端原有测试和新旧共存回归通过方可发布。

**最后做一次完整的桌面演练。** 断开公网，找到一张旧版图，读出它的验证依据。回到那句尚未确认的偏好，拒绝一次改写。再打开仪表匣，指出上一次真正通过校验的备份。全程不用记住目录、接口名或权限等级。拍板以这三次操作的录像、返回值和审计证据为准。
