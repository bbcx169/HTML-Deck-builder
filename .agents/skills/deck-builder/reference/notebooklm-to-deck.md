# NotebookLM ＋ 公司母版雙軌工作流（HTML 互動簡報 ⇄ 可編輯 PPTX）

本指引將「長報告 PDF → NotebookLM 逐頁大綱 → 結構化 `content.md` → 同時輸出互動 HTML 與可編輯原生圖表 PPTX」收斂成可重複執行的標準流程。

---

## 步驟一：拆解公司 `.pptx` 母版（一次建立、重複使用）

若單位要求沿用既有公司母版（`.pptx`，舊版 `.ppt` 請先在 PowerPoint 另存為 `.pptx`）：

```bash
python .agents/skills/deck-builder/scripts/extract-pptx-theme.py path/to/company-master.pptx --out my-deck
```

執行後會在 `my-deck/config/` 自動產生：
- `custom-theme.css`：抽出的公司色票與中英文字型 CSS 變數（`build.mjs` 自動載入）。
- `pptx-master-spec.json` / `pptx-master-skill.md`：供 AI Agent 讀取的母版版型、佔位符與素材規格。
- `master.pptx`：保留原始母版、Logo 與裝飾線，供後續 `export-pptx.py` 直接繼承。

接著在 `my-deck/config.yaml` 設定 `page.theme: corporate-master` 即可讓 HTML 簡報套用同一套企業識別。

---

## 步驟二：用 NotebookLM 把長報告拆成「逐頁卡片大綱」

在 NotebookLM 上傳 PDF 來源後，使用以下提示詞整理大綱：

```text
請將這份來源報告整理成面向「[填寫受眾，例如：一般大眾與利害關係人]」的簡報逐頁大綱，總頁數控制在 [15] 頁以內。

請用「逐頁卡片」格式輸出，每頁必須包含：
1. 頁次與頁面標題（簡潔有力）
2. 核心結論（一句完整句子）
3. 建議版型：數據型標註 [柱狀圖 / 長條圖 / 比較表 / 關鍵數字]，觀念型標註 [焦點卡片 / 流程圖 / 圖文頁]
4. 關鍵數據（若涉及跨頁表格，請明確標註年份、單位、實績 vs 目標）
5. 原文可回查來源（頁碼與表／章節編號）
```

抽查關鍵數字無誤後，交給 AI Agent 轉成 `my-deck/content.md`，每頁透過 `[source text="來源：..."]` 保留出處，數據頁優先轉為 `[chart type="column"]` 或 `[metric]`。

---

## 步驟三：雙軌輸出（HTML 互動版 ＋ 可編輯原生圖表 PPTX）

```bash
# 1. 產出單檔互動 HTML（支援 --out 另存新版與 --check 檢查）
node .agents/skills/deck-builder/scripts/build.mjs my-deck --out index-v1.html --check

# 2. 同一份 content.md 匯出可編輯 .pptx（內建原生 PowerPoint 圖表，可在 PowerPoint 點「編輯資料」改數字）
python .agents/skills/deck-builder/scripts/export-pptx.py my-deck --out my-deck/report-v1.pptx
```

---

## 步驟四：批次更新已生成的 PPTX 並另存新版

針對現成 `.pptx` 執行「全份中文內文字級下調一級、補安全頁尾並保留頁碼、指定 2025 實績柱狀改品牌橙色 `#F38200`、防遮擋檢核」：

```bash
python .agents/skills/deck-builder/scripts/patch-pptx.py my-deck/report-v1.pptx \
  --out my-deck/report-v2.pptx \
  --body-step -1 \
  --footer "2025 永續報告精華版｜公開資訊" \
  --keep-page-number \
  --skip-last \
  --chart-highlight "2025:#F38200" \
  --check-overlap
```

若要對 HTML 版本做相同批次更新，只需在 `my-deck/config.yaml` 加入兩行並另存新版：

```yaml
page:
  body_font_scale: -1

footer:
  slide_text: "2025 永續報告精華版｜公開資訊"
```

並在 `content.md` 的 `[chart]` 加上 `highlight="2025" highlight_color="#F38200"`，再執行 `build.mjs my-deck --out index-v2.html`。
