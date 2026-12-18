# 衡澜模型行情后台

1. 将 `.github/workflows/refresh-market-data.yml`、`scripts/refresh_market_data.py`、`data/market.json` 按目录结构上传到仓库根目录。
2. 在 GitHub 仓库 Settings → Secrets and variables → Actions → New repository secret 中添加：
   - Name: `HITHINK_FINANCE_API_KEY`
   - Secret: 你自己的 API Key（不要提交到代码仓库）
3. 打开 Actions → Refresh market data → Run workflow，手动运行一次。
4. 成功后会自动提交更新后的 `data/market.json`。定时任务每 10 分钟尝试运行一次；GitHub schedule 可能延迟，不保证实时。
5. 首次仅测试 `600519.SH`。确认 API 权限和返回结构后，再扩展更多数据接口。

前端请读取相对路径 `./data/market.json`。接口失败时应显示数据异常/暂无数据，不要用静态演示数字兜底。
