# .shares —— 三份 ChatGPT 讨论记录的本地转录

三份原始分享链接：

1. https://chatgpt.com/share/6b1905e2-9f58-83ec-b726-8e170d2b9c7b —— `share3.md`《容器平台解耦分析》
2. https://chatgpt.com/share/6b1905cf-aef8-83ec-aad9-1460f7ed0a66 —— `share2.md`《容器平台解耦分析 (1)》
3. https://chatgpt.com/share/6b1905bd-fb24-83e8-a247-5d60ebe441f6 —— `share1.md`《容器平台解耦分析 (2)》

**阅读顺序不是编号顺序**，是 `share3 → share2 → share1`：share3 产出 32 KB 的产品基线文档，
share2 接着做命名与服务器规划，share1 做 `xrf-ros2` 实机测绘与 50 并发容量推算。
标题里的 (1)/(2) 是后补的分段后缀，三份的 `create_time` 都是导出时间（2026-12-09 15:39–15:40），不能用来排序。

## 转录方式

分享页是 JS 渲染的 SPA，直接抓 HTML 拿不到正文。实际用的是分享页自己调用的接口：

```
GET https://chatgpt.com/backend-api/share/<share_id>
```

返回完整会话 JSON（含 `mapping` 与 `linear_conversation`），再由 `parse_shares.py` 线性化为
按时间排序的「用户 / 助手」对话 Markdown。

## 已知转录瑕疵

- 助手回复存在**流式重复**：同一段回答可能出现 2–3 次，或「半段 + 全段」拼接（协议
  `data-conversation-stream-protocol="2"` 的中间态被保存）。按内容去重即可，不影响结论提取。
- 若干条 `assistant` 消息内容为 `The output of this plugin was redacted.`，是工具调用占位，
  非实质内容。
- 原始 JSON（5.29 MB）已删除，只保留转录后的 Markdown（约 600 KB）；如需复核原文，
  按上面的接口重新抓取即可。

## 重新生成

```powershell
# 1) 抓取（PowerShell，-OutFile 才能保住 UTF-8 字节，管道会给 Content 做 latin-1 解码）
Invoke-WebRequest -Uri "https://chatgpt.com/backend-api/share/<share_id>" `
  -OutFile ".shares/share1.json" -UseBasicParsing `
  -Headers @{ 'User-Agent'='Mozilla/5.0'; 'Accept'='application/json' }

# 2) 转录
python parse_shares.py share1.json share2.json share3.json
```

`parse_shares.py` 同时兼容 `linear_conversation` 与 `mapping` 两种结构；
读文件用 `utf-8-sig`（抓下来的 JSON 带 BOM）。
