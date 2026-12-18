# 衡澜模型｜线上部署包

## 当前版本说明
- 纯静态网页，可部署为 Render Static Site。
- 入口文件：`index.html`
- 保留用户确认的仪表盘与模块：市场扫描、AI选股、龙头挖掘、竞价机会、策略回测、交易复盘、风控管理。
- 页面中的行情、榜单和回测数字仍为演示数据；此包不包含真实行情服务端，也不包含同花顺 API 密钥。
- 不连接实盘下单。

## Render 部署
1. 将整个目录上传到一个 GitHub 仓库。
2. 在 Render 选择 New → Static Site，连接该仓库。
3. Build Command 留空，Publish Directory 填 `.`。
4. 部署完成后 Render 会生成一个 HTTPS 公网地址，可在 iPhone Safari 打开并添加到主屏幕。

## 接入真实行情前
需要先确认 Financial-API 的正式接口文档、授权范围、调用方式和速率限制；密钥必须保存在服务端环境变量，不得写入 `index.html` 或提交到 GitHub。正式接入需要增加服务端 API 代理，再把前端演示数据替换为接口返回数据。
