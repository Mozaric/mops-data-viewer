# 公開資訊觀測站資料瀏覽：實作紀錄

> 這是完成後補寫的紀錄（2026-12-23），不是事前計畫。實作時直接依設計進行，沒有先寫計畫，也沒有採用先寫測試的流程。

**目標**：以靜態網頁檢視 `data/` 內的官方 CSV。

**架構**：GitHub Actions 掃描 `data/` 產生清單並部署；瀏覽器依清單讀取原始 CSV，在前端解碼、合併、排序與篩選。

**技術**：HTML、CSS、JavaScript（ES modules）、Python 3 標準函式庫、GitHub Actions；測試使用 unittest 與 Playwright。

**設計文件**：[2026-12-22-mops-data-viewer-design.md](../specs/2026-12-22-mops-data-viewer-design.md)

## 檔案分工
| 檔案 | 職責 |
|---|---|
| `index.html` | 頁面結構與筆記內容 |
| `assets/lib.js` | 純函式：解碼、CSV 解析、標題拆層、比較與預設排序 |
| `assets/app.js` | 載入檔案、合併、畫面與互動 |
| `assets/style.css` | 深色外觀、固定欄位、高亮 |
| `scripts/build_manifest.py` | 掃描 `data/`，產生 `data/manifest.json` |
| `.github/workflows/pages.yml` | push 到 `main` 時產生清單並部署 |
| `.gitattributes` | 避免 Git 轉換 CSV 的換行 |
| `tests/test_manifest.py` | 檔名規則 |
| `tests/test_site.py` | 以 Chrome 操作網頁，並與 Python 讀取的 CSV 比對 |

## 已完成
- [x] **檔案清單**：解析檔名；不符規則者列入 `skipped`。
- [x] **資料讀取**：先試 UTF-8，失敗則用 Big5；相同文件與年度依欄名合併。
- [x] **表格**：多層標題、固定欄位、捲動時每次加入 150 列。
- [x] **排序與篩選**：三段式排序、四種篩選。
- [x] **顯示區塊**：勾選框與 local storage。
- [x] **高亮與長篇說明**：兩級員工人數高亮、同列說明一起展開。
- [x] **筆記**：用詞與資料表一致，查詢路徑已對照官網選單。
- [x] **資料夾調整**：CSV 由 `docs/` 移到 `data/`，`docs/` 改放文件。

## 測試涵蓋
- 兩張表的每一格都與 CSV 相同（忽略千分位逗號與空白）。
- 標題用字與 CSV 相同；筆記用詞與標題相同。
- 預設排序、三段式排序、無數值排最後、篩選組合。
- 區塊隱藏後標題與內容對齊；重新整理後保留選擇，且不影響另一份文件。
- 檔名警告、重複公司略過、讀取失敗訊息、UTF-8 檔案、多個年度（以測試用的假資料）。
- 員工人數高亮門檻、長篇說明同步展開、四位數名次不被截斷。

## 尚未驗證
- GitHub Actions 部署：要等第一次 push 後才能確認。
- 多個年度的官方檔案：目前只有 114 年度，僅以假資料測試過。
