# pcb-agent-workflow

**繁體中文** | [English](README.en.md)

用 Claude Code 或 Codex 當助手，在 KiCad 10 設計 PCB、交 JLCPCB 製造的一套工作流程。

這套流程來自一塊 4 層 GNSS 測試板（u-blox MAX-M10S，25 × 36.5 mm）從設計、審查、報價、送審、客服往返到確認生產稿的實際經驗。重複有用的做法寫成文件和 skill；踩過的雷寫成檢查項目。

**第一次做 PCB？** 從 [新手入門](docs/getting-started.md) 開始：從安裝 KiCad 走到在 JLC 下單，每一步寫你要做什麼、可以請 agent 做什麼、怎麼確認做對了。其他文件之後再看。

## 內容

| 路徑 | 內容 |
|---|---|
| [docs/getting-started.md](docs/getting-started.md) | **新手入門**：第一塊板的範圍、環境、原理圖、選料、板子規則、佈線、匯出、下單 |
| [docs/first-board-checklist.md](docs/first-board-checklist.md) | 送廠前的檢查清單，給人看，也給 agent 審查用 |
| [docs/glossary.md](docs/glossary.md) | 術語表：Gerber、BOM、CPL、DFM、工藝邊、Basic／Extended 料等 |
| [docs/workflow/collaboration.md](docs/workflow/collaboration.md) | 人與多個 agent 協作：單一寫入者、WORKLOG、接手順序、審查最多兩輪、哪些動作要使用者同意 |
| [docs/workflow/layout-routing.md](docs/workflow/layout-routing.md) | 佈局與佈線：三個停點、佈線前的約束表、分段佈線與鎖定、什麼時候停、佈完後分析器的分類、自動佈線器試跑心得 |
| [docs/workflow/kicad-tools.md](docs/workflow/kicad-tools.md) | KiCad 原生 CLI 與 KiCad MCP 的分工、常用命令、修改 PCB 前的保全 |
| [docs/workflow/release-package.md](docs/workflow/release-package.md) | 固定發行包：內容、雜湊清單、release-checks、版本資料夾命名 |
| [docs/workflow/jlc-ordering.md](docs/workflow/jlc-ordering.md) | JLC 下單：服務等級、BOM／CPL、配料核對、壓成本、送單設定、付款後流程 |
| [skills/jlc-support/](skills/jlc-support/SKILL.md) | 跟 JLC 客服、工程、業務窗口溝通的 skill：寫信結構、六種範本、期限計算腳本、工具搭配、停止條件 |
| [skills/jlc-production-review/](skills/jlc-production-review/SKILL.md) | 審查工廠生產稿與貼裝確認的 skill：把工廠 CAM 稿對齊回原始 Gerber 逐層比對、分類差異、核對貼裝；附比對腳本與 BOM／CPL 檢查 |
| [skills/readable-schematic-layout/](skills/readable-schematic-layout/SKILL.md) | 把原理圖與佈局畫成人類好讀、好除錯的 skill：內建 symbol、電源 symbol、實際畫線、依流向分區、文字不重疊；附 netlist 比對與腳號對焊盤檢查腳本，證明只改畫法、沒改電路 |
| [skills/kicad-enclosure-step/](skills/kicad-enclosure-step/SKILL.md) | 把 KiCad 板子匯出成含全部零件的 STEP，給外殼設計用：盤點缺模型的零件、找原廠模型或依規格書自畫、對齊、用暫存副本匯出（不改板檔），逐顆自動檢查位置，最後寫外殼注意事項 |
| [.claude-plugin/marketplace.json](.claude-plugin/marketplace.json) | Claude Code 與 Codex 共用的 plugin marketplace：每個 skill 一個 plugin，加上選用的寄信確認 hook |
| [plugins/jlc-send-guard/](plugins/jlc-send-guard/) | 選用的 Claude Code hook：Gmail 寄出類工具執行前強制確認 |
| [templates/](templates/) | 新專案用的 `AGENTS.md`、`CLAUDE.md`、`WORKLOG.md`、`README.md`，以及 KiCad 專案的 `.gitignore` |
| [scripts/](scripts/) | 發行包打包驗證、走線品質量測（`route_quality.py`）、Konnect stdio 呼叫器、本 repo 的隱私掃描與 skill 檢查（各 skill 專用的腳本放在 skill 自己的 `scripts/`） |
| [examples/max-m10s-breakout-revc/](examples/max-m10s-breakout-revc/README.md) | 實際下單過的範例設計包：KiCad 原生檔、Gerber、BOM、CPL、裝配圖、驗證紀錄 |
| [examples/max-m10s-breakout-revc-cad/](examples/max-m10s-breakout-revc-cad/README.md) | 上面那塊板的外殼設計用 STEP（含全部零件）、預覽圖與匯出設定；kicad-enclosure-step 的範例 |

## 流程總覽

```mermaid
flowchart LR
  A1[原理圖<br/>停點一] --> A2[佈局<br/>停點二・約束表]
  A2 --> A3[分段佈線<br/>停點三]
  A3 --> B[驗證<br/>ERC / DRC / 分析器 / agent 審查]
  B --> C[固定發行包<br/>雜湊清單]
  C --> D[上傳與送審<br/>配料核對]
  D --> E[付款]
  E --> F[生產稿比對]
  F --> G[使用者確認]
  G --> H[到貨與實測]
  S([jlc-support<br/>客服與工程溝通]) -.-> D
  S -.-> E
  S -.-> F
  R([jlc-production-review<br/>生產稿與貼裝審查]) -.-> F
```

## 開始使用

### 新專案

把 `templates/` 裡的四個 Markdown 檔複製到 PCB 專案根目錄，把 `<...>` 換成自己的內容；`kicad-project.gitignore` 複製後改名為 `.gitignore`。專案已經有 `README.md` 的話，不要直接覆蓋，把範本的段落合併進去。之後每次接手，agent 會從 `README.md` 和 `WORKLOG.md` 讀起。

### 安裝 skill

四個 skill 各是一個 plugin，可以只裝需要的。Claude Code 與 Codex 讀同一份 marketplace（`.claude-plugin/marketplace.json`）和同一份 `SKILL.md`。

| plugin | 用途 |
|---|---|
| `jlc-support` | 跟 JLC 客服、工程、業務窗口溝通；附確認稿期限計算 |
| `jlc-production-review` | 審查生產稿與貼裝確認；附 CAM 比對與 BOM／CPL 檢查腳本 |
| `readable-schematic-layout` | 原理圖與佈局畫成好讀、好除錯的樣子；附 netlist 與腳號對焊盤檢查 |
| `kicad-enclosure-step` | 把板子匯出成含全部零件的 STEP 給外殼設計；附盤點、匯出、逐顆位置檢查與自畫模型腳本 |
| `jlc-send-guard` | 選用的 Claude Code hook，見下方「寄信確認 hook」；預設停用 |

**Claude Code**（在對話裡輸入）：

```text
/plugin marketplace add John-owo/pcb-agent-workflow
/plugin install jlc-support@pcb-agent-workflow
```

Claude Code 2.1.275 以後也可以一步完成：`/plugin install jlc-support --marketplace John-owo/pcb-agent-workflow`。更新用 `/plugin marketplace update pcb-agent-workflow`。

**Codex**（在終端機）：

```bash
codex plugin marketplace add John-owo/pcb-agent-workflow
```

```bash
codex plugin add jlc-support@pcb-agent-workflow
```

更新用 `codex plugin marketplace upgrade`。把 `jlc-support` 換成表中其他名稱，就能裝其他 plugin。裝好後重新開一個對話，跟 agent 說「幫我寫信催 JLC 的 DFM」「幫我比對工廠寄來的生產稿」「把原理圖改成好讀的畫法，不要改電路」「我要設計外殼，給我含全部零件的 STEP」，就會套用對應的 skill。

**腳本的相依套件**：`jlc-production-review` 的 CAM 比對腳本需要 Python 3.12 與固定版本的套件，在 skill 資料夾裡執行 `python -m pip install -r scripts/requirements-cam.txt`（建議裝在 venv）。`kicad-enclosure-step` 需要 KiCad 10；它的 `step_report.py`、`simple_model.py`、`verify_placement.py` 另需 [CadQuery](https://github.com/CadQuery/cadquery)（`python -m pip install cadquery`，建議裝在 venv），範例與重現指令見 [examples/max-m10s-breakout-revc-cad](examples/max-m10s-breakout-revc-cad/README.md)。其他腳本只用 Python 標準庫。

#### 手動安裝（不用 plugin）

複製 skill 資料夾到 agent 的 skills 目錄。先建立目錄再複製；沒有這個目錄時，複製指令會把 skill 的內容直接攤在 `skills/` 底下，agent 就找不到它。

```bash
git clone https://github.com/John-owo/pcb-agent-workflow.git
```

Claude Code（macOS／Linux／Git Bash）：

```bash
mkdir -p ~/.claude/skills && cp -r pcb-agent-workflow/skills/jlc-support ~/.claude/skills/
```

Codex（Codex 文件寫的使用者 skill 目錄是 `~/.agents/skills`；舊的 `~/.codex/skills` 未驗證）：

```bash
mkdir -p ~/.agents/skills && cp -r pcb-agent-workflow/skills/jlc-support ~/.agents/skills/
```

Windows PowerShell（Codex 的話把 `.claude` 換成 `.agents`）：

```powershell
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse -Force pcb-agent-workflow\skills\jlc-support "$HOME\.claude\skills\"
```

裝好後 `~/.claude/skills/jlc-support/SKILL.md`（或 `~/.agents/skills/` 底下的同一路徑）要存在。更新時重跑同一組指令。只想在單一專案使用，就放到該專案的 `.claude/skills/` 或 `.agents/skills/`。手動安裝不含 `jlc-send-guard` hook。

#### 寄信確認 hook（選用，只限 Claude Code）

`jlc-send-guard` 在 Gmail connector 的寄出類工具（名稱含 `send`、`reply`、`forward`）執行前，強制跳出確認，auto mode 也一樣。草稿工具不受影響。它預設停用，要用時自己啟用：

```text
/plugin install jlc-send-guard@pcb-agent-workflow
/plugin enable jlc-send-guard@pcb-agent-workflow
```

限制：

- 它用正規表示式比對工具名稱：`^mcp__.*[Gg][Mm][Aa][Ii][Ll].*__.*([Ss]end|[Rr]eply|[Ff]orward)`。connector 改名後可能漏攔，請在 `/mcp` 看你的 Gmail 工具名稱有沒有被涵蓋；名稱相近的其他工具可能被多攔，多攔只會多一次確認。
- **擋不住瀏覽器上的動作。** hook 看不到頁面網址和按鈕文字，所以 Claude in Chrome 點 Confirm、Submit 不在它的範圍內；那部分只靠 skill 的硬規則和 Chrome 擴充的網站權限。
- Codex 端沒有驗證過。Codex 的 plugin hook 要先經使用者信任才會執行，ChatGPT 的 Gmail connector 能不能被攔也不確定。
- 它是多一道防線，不取代 skill 的硬規則：寄出前仍要使用者在對話中明確同意。

### 用到的第三方 skill 與工具

這套流程實際用到下面這些別人做的 skill 與工具。本 repo 不附副本，請到各自的 repo 依說明安裝，授權以原 repo 為準。

**Skill**

| 來源 | 用到的 skill | 在流程裡做什麼 |
|---|---|---|
| [aklofas/kicad-happy](https://github.com/aklofas/kicad-happy)（MIT） | `kicad` | 原理圖、PCB、原理圖與 PCB 交叉分析，出廠閘門；佈完後的分析見 [layout-routing.md](docs/workflow/layout-routing.md) |
| 同上 | `emc`、`spice` | EMC 預審、子電路模擬 |
| 同上 | `datasheets` | 從 datasheet 抽腳位與電氣規格 |
| 同上 | `bom`、`digikey`、`mouser`、`lcsc`、`jlcpcb` | BOM 管理、查料與價格庫存、下載 datasheet、JLC 組裝規則 |
| [mattpocock/skills](https://github.com/mattpocock/skills)（MIT） | `grilling` | 動檔前把要使用者決定的事一次問完，例如改原理圖畫法前的正本、操作者、命名 |
| 同上 | `triage`、`to-spec`、`to-tickets`、`domain-modeling` | issue 分流、規格與工作拆分、`CONTEXT.md` 與 ADR；設定見下方 `docs/agents` |

**工具**

| 工具 | 在流程裡做什麼 |
|---|---|
| [mixelpixx/Konnect](https://github.com/mixelpixx/Konnect)（AGPL-3.0） | 主要的 KiCad MCP：讀寫原理圖、即時 PCB 編輯。版本固定與操作順序見 [kicad-tools.md](docs/workflow/kicad-tools.md) |
| [biosshot/kicad-copilot](https://github.com/biosshot/kicad-copilot)（MIT） | 舊的 KiCad MCP，保留作完整自動佈線的例外入口；部分工具會把設計外送 |
| [drandyhaas/KiCadRoutingTools](https://github.com/drandyhaas/KiCadRoutingTools)（MIT） | 多層自動佈線器，試跑結果與建議用法見 [layout-routing.md](docs/workflow/layout-routing.md) |
| [CadQuery](https://github.com/CadQuery/cadquery)（Apache-2.0） | `kicad-enclosure-step` 的 STEP 檢查與自畫模型 |
| [uPesy/easyeda2kicad.py](https://github.com/uPesy/easyeda2kicad.py)（AGPL-3.0） | 從 LCSC／EasyEDA 下載 footprint 與 3D 模型；下載來的模型條款沒有明確允許散布，只在內部使用 |

### docs/agents 是什麼

`docs/agents/` 是給 [mattpocock/skills](https://github.com/mattpocock/skills) 那套工程類 skill（`triage`、`to-tickets`、`to-spec` 等）讀的設定：issue 記在哪裡、triage 標籤叫什麼。沒安裝那套 skill 就用不到，可以忽略。

### Codex 與 Claude Code 交接

兩個 agent 輪流接手同一個任務時，交接格式見 [John-owo/codex-cc-handoff](https://github.com/John-owo/codex-cc-handoff)。

## 核心原則

- **一個工作目錄同時只有一位寫入者。** 換手時在 WORKLOG 記錄 owner 與停止點。
- **改 PCB 前先保全完整備份。** 雜湊清單只能識別檔案，不能還原。
- **ERC／DRC 通過，不等於電氣正確、板廠接受或實板能動。**
- **付款、送單、寄信、確認生產稿，每一次都等使用者同意。** agent 做到起草和準備為止。唯一的例外是催辦與純技術澄清：使用者可以說明範圍和期限，事先授權。
- **固定發行包與動態進度分開。** 交給工廠的版本不再改；訂單進度另外記。

## 限制

- 範例板完成了 ERC／DRC 與 agent 審查，並由 JLCPCB 製造與 SMT 組裝。兩片組裝板已完成實測：上電、UART、被動天線 3D 定位、PPS 1 Hz 與 I2C 皆通過；回灌 A-GNSS 輔助資料後，定位時間約縮短為冷啟動的 1/8。範例是送單時的發行包；工廠 CAM 之後做的微調不在裡面。實測程序與結果見 [examples/max-m10s-breakout-revc-tests](examples/max-m10s-breakout-revc-tests/README.md)。
- JLC 的期限、價格、料庫狀態是 2026-09 的觀察，以當下的網站和信件為準。
- 流程以 Windows、KiCad 10、JLCPCB 為主要環境。其他板廠可以參考溝通原則，但網站流程不同。

## 支援範圍

這套流程只在下面的環境驗證過：

| 項目 | 支援 |
|---|---|
| 作業系統 | Windows |
| EDA | KiCad 10 |
| agent | Claude Code、Codex（兩者都要能用）。plugin 安裝在 Claude Code 2.1.299、Codex CLI 0.163 測過 |
| 板廠 | JLCPCB |
| 收貨地 | 台灣（順豐） |

SKILL.md 與腳本是兩個 agent 共用的基準。只有 Claude Code 驗證過的加強功能另外標明：目前只有 `jlc-send-guard` hook。拿掉它，skill 一樣完整，硬規則照樣適用。

其他環境（macOS、Linux、其他 KiCad 版本、PCBWay 等其他板廠）可能可以用，但沒有驗證。這類 issue 會標成 `wontfix`，回覆「可能可用，未驗證」；溝通原則不受板廠限制，可以照用。

## 授權

MIT，見 [LICENSE](LICENSE)。範例中改自 KiCad 官方元件庫的 footprint 與 symbol，以及其他第三方內容的來源，見 [NOTICE](NOTICE)。原廠 datasheet 不隨附，範例 README 列有原廠連結。
