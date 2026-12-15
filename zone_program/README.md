# 专区程序（数据与智能专区）

这个目录是部署到企业微信「数据与智能专区」的程序，负责接收企微后台转发的请求，
通过官方 SDK（wwspecapisdk）调用知识集等接口。

## 请求/响应协议（自定义，需在管理端「能力」配置中保持一致）

- 应用侧 `request_data`（JSON 字符串，官方协议）：
  ```json
  {"input": {"func": "knowledge_base_add_doc", "func_req": {"kb_name": "知识集名", "doc_list": [{"doc_name": "腾讯网", "type": 101, "web_url": "http://www.qq.com"}]}}}
  ```
  `func` 为 SDK 方法名（白名单见 server.py `ALLOWED_FUNCS`），`func_req` 为该接口的参数对象。
- 专区程序返回 `response_data`：**SDK 接口的原始返回**（JSON 字符串），与输出协议一致。例：
  ```json
  {"errcode": 0, "errmsg": "ok", "doc_list": [...], "rejected_item_list": [...]}
  ```

参考实现见同目录 `demoloadsdk.py`（官方示例）。

## 部署前准备

1. 下载 SDK：https://developer.work.weixin.qq.com/document/path/100249
   Python 版需要 `wwspecapisdk.so`（放本目录）和 `pip install pycryptodome`。
2. 按镜像配置指引打包：https://developer.work.weixin.qq.com/document/path/99955
3. 管理端创建专区程序/能力，拿到 `program_id` 和 `ability_id`。
