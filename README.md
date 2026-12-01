# 每日鎳價｜Nickel Daily

整合 LME 鎳價、庫存、SMM 高鎳生鐵及美元兌人民幣匯率，提供日期查詢、歷史紀錄、換算價與列印功能。

## 資料來源

LME Cash、3 Month 日價格優先取自大成鋼，失敗時使用 Westmetall；庫存以鉅亨網最新資料為優先，並以 Westmetall 補充歷史資料。SMM 高鎳生鐵（10–12%）最新報價取自 Metal.com（SMM 國際站），歷史均價及換算價沿用原始報表。美元兌人民幣匯率取自 StockQ。

## 計算方式

LME 月均價以所選日期當月截至該日已收錄的交易日計算；漲跌與前一筆已收錄交易日比較。每日紀錄固定顯示 SMM 均價及換算價。純鎳100%為鎳生鐵含鎳價值換算，並非純鎳金屬實際報價。換算價（USD/MT）＝人民幣均價 × 100 ÷ USD/CNY 匯率 ÷（1＋稅率），四捨五入至整數。

## 資料品質與設定

缺少資料以「—」表示，不以其他日期報價補值。Metal.com 美元區間按原始人民幣均價比例反推，屬估算值，以 * 標記。中國稅率預設 13%；進階設定可調整稅率及當日匯率，設定僅保存在目前瀏覽器，不修改原始資料。匯率自動擷取尚待改善，來源日期不明時不自動寫入正式每日匯率，請人工核對。

## 更新與使用限制


## 來源網站

- [大成鋼](https://www.tachen.com/nickel/nickelrpt.asp)
- [Westmetall](https://www.westmetall.com/en/markdaten.php?action=table&field=LME_Ni_cash)
- [鉅亨庫存](https://invest.cnyes.com/EOD/detail/NDWS)
- [SMM](https://hq.smm.cn/nickel/fullscreen)
- [Metal.com](https://www-old.metal.com/Nickel/202412310017)
- [StockQ](https://www.stockq.org/)

## 操作方式

選擇資料日期或使用前後日期按鈕；可直接列印。進階設定提供 Excel／網頁排版、稅率、匯率及資料更新功能。本機更新需啟動 `start_local.bat`；GitHub Pages 由 Actions 更新資料。

## 部署與維護

1. 將本資料夾內容放在 repository 根目錄，包含 `.github/workflows/update.yml`，預設分支使用 `main`。
2. Settings → Pages → Source 選擇 **GitHub Actions**。
3. Settings → Actions → General → Workflow permissions 允許 **Read and write permissions**。若組織政策或分支保護阻止機器人推送，需依公司政策設定可寫入的資料分支。
4. Actions → **Update nickel report** → **Run workflow**，先執行一次。

本機測試：Windows 安裝 Python 3.12 後執行 `start_local.bat`，首次需下載 Playwright、tzdata 與 Chromium。升級前備份 `data/prices.json`。目前尚未驗證 GitHub 雲端執行結果。

## V8 排程與補抓
台灣時間週一至週五 11:17、14:17、17:17、22:17；週一至週六 05:17、06:17。Actions → Update nickel report → Run workflow：target_date 可填 auto、yesterday（曆日昨天）或 YYYY-MM-DD；source 選擇寫回來源；mode 選 missing 或 refresh。來源仍全部查詢，僅選定來源與日期寫回。SMM/匯率歷史查詢受限，不以其他日期補值。HTML 人工補登僅儲存在本機瀏覽器，不同步 GitHub。預設最近完整日期，若無完整日期則顯示最新日期及缺漏。

### 本機指定日期補抓
使用 start_local.bat 開啟報表，展開進階設定，選擇自動／昨天／所選資料日期、來源及僅補缺漏／重新擷取，再按上網更新資料。歷史行情仍受來源可用性限制。


### V8.1
指定日期補抓時，若選擇 SMM 或全部來源，最新 SMM 報價仍依其實際報價日期保存，不回填目標日期。擷取結果、寫入日期及目標完整性分開顯示。StockQ 解析器未修改。

## V8.2
LME 增加來源日期範圍與筆數，Westmetall 較新時標示備援；StockQ 增加列辨識及失敗診斷，未確認日期仍不寫入。

### V8.3
StockQ 專屬頁優先；只接受主報價與來源日期，匯率按實際日期跨日保存。

### V8.4 FX
StockQ HTTP first, Yahoo CNY=X 5-minute fallback with Taipei timestamp. StockQ clock-only quotes are not automatically assigned a date; Yahoo is used instead. Explicit historical target uses daily data only if missing (refresh can replace), rejecting flat OHLC. No bulk historical backfill. Local and Actions install yfinance. Schedule unchanged.
