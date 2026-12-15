# 专区程序（数据与智能专区）

这个目录是部署到企业微信「数据与智能专区」的程序，负责接收企微后台转发的请求，
通过官方 SDK（wwspecapisdk）调用知识集等接口。

## 请求/响应协议（自定义，需在管理端「能力」配置中保持一致）

- 应用侧 `request_data`（JSON 字符串）：
  ```json
  {"api": "knowledge_base_add_doc", "body": {"kb_id": "...", "doc_list": [...]}}
  ```
- 专区程序返回 `response_data`（JSON 字符串）：
  ```json
  {"errcode": 0, "data": <SDK 原始返回的 JSON 对象>}
  ```

`api` 字段直接映射到 `ChatDataSDK` 的成员函数名，实际方法名（以 SDK 导出为准）：
`knowledge_base_list` / `knowledge_base_detail` / `knowledge_base_create` /
`knowledge_base_add_doc` / `knowledge_base_remove_doc` /
`knowledge_base_modify_name` / `knowledge_base_delete`。
不传 `api` 时回退用 `ability_id`（你配的 ability_id 正好是 `knowledge_base_add_doc`）。

## 部署前准备

1. 下载 SDK：https://developer.work.weixin.qq.com/document/path/100249
   Python 版需要 `wwspecapisdk.so`（放本目录）和 `pip install pycryptodome`。
2. 按镜像配置指引打包：https://developer.work.weixin.qq.com/document/path/99955
3. 管理端创建专区程序/能力，拿到 `program_id` 和 `ability_id`。
