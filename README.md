# 河湾社区口述史馆文字稿服务

采编员登记人工转写的录音和原件。校对员按录音时码交稿，审核员核对覆盖及具名出处，发布员发行审核定稿。访客可以看当前读本或按时码找段，馆员可以按原稿次查回实际发行的文字。

## 运行

需要 Python 3.11，只使用标准库。在项目根目录运行。服务监听本机，`--db` 指定既有目录下的 SQLite 文件。重复启动保留录音、原件、送审件、裁决、稿次和当前指针。

```sh
python3 -B -m reading.server --db archive.sqlite --port 8765
```

完整回归使用控制台物化时提供的标准入口。

```sh
python3 -B check_project.py
```

下面的演示在自己的临时库和本机端口发送 `examples/day.json` 中的请求，演示缺口退修、补正、选段、普通换版、重开和发布首办复领。任一步骤与预期不符都会报错退出。

```sh
python3 -B -m examples.day
```

## 时间与正文

时码单位是整数毫秒，区段左闭右开。录音时长为正数，所有区段满足 `0 <= start_ms < end_ms`。原件和稿窗须在录音内，校对段须在稿窗内。JSON 时间字段必须是整数，布尔、浮点、空值或缺失返回 422。正文是 UTF-8 可表示的字符串，保存原值，包括空串、空格和换行。客户端提供的编号是非空白字符串，按原值比较。URL 路径里的编号按单个路径段作百分号编码。

## JSON HTTP 接口

成功及复领返回 200。所有 POST 接收 JSON 对象。示例中的字段名就是公开请求字段。

| 请求 | 输入示例 | 成功响应 |
| --- | --- | --- |
| `POST /recordings` | `{"recording_id":"R","duration_ms":2000}` | `{"recording_id":"R"}` |
| `POST /transcripts` | `{"transcript_id":"T1","recording_id":"R","contribution_id":"甲","start_ms":0,"end_ms":1000,"text":"石阶通着老码头。"}` | `{"transcript_id":"T1"}` |
| `POST /manuscripts` | `{"manuscript_id":"M","recording_id":"R","start_ms":0,"end_ms":2000}` | `{"manuscript_id":"M"}` |
| `POST /manuscripts/M/submissions` | `{"segments":[{"start_ms":0,"end_ms":1000,"transcript_id":"T1","text":"石阶通着老码头。"}]}` | `{"submission_id":"S1","status":"pending"}` |
| `POST /submissions/S1/review` | `{"decision":"approve"}` 或 `{"decision":"return","reason":"核对码头位置"}` | 审核结果，字段见下文 |
| `POST /editions` | `{"request_id":"L1","proof_id":"P1"}` | `{"edition_id":"E1"}` |
| `GET /editions/current` 或 `GET /editions/E1` | 可使用 `?start_ms=1000&end_ms=1500` | 发行稿次及段表 |

录音、原件、稿号和发布原号同参复领，合法异参返回 409。提交总是取得新号，保存本次录入顺序和段表，同一稿的相同起止坐标复用段位。提交可以暂缺段或带重叠，以便审核员定位问题。提交整笔受理后才记录为该稿的当前送审件。

审核按指定的提交号取材料。通过时冻结文字件和原件出处。`approve` 按起点排序并逐段核对是否恰好覆盖目标窗，再按原件号核对录音归属。审核响应含 `submission_id`、`status`、`proof_id`、`reason` 和 `code`。通过状态为 `approved`，有定稿号。退修状态为 `returned`，`proof_id` 为 `null`。人工退修返回 200。覆盖或出处校验退修返回 422，`code` 分别为 `coverage` 和 `provenance`，`reason` 标明问题所在。终态裁决和相应 HTTP 状态可以通过该审核地址重投有效请求取回。补正另行提交。

发布只领用审核定稿。已知未获准的提交号返回 409，未知定稿号返回 404。首办同时保存发行材料、原号记录和当前指针。复领旧发稿只返回旧稿次号。固定稿次按当次的发行段表读回。

读本响应含 `edition_id`、`proof_id`、`manuscript_id`、`recording_id`、稿窗 `start_ms` 和 `end_ms`、`segments` 及全文 `text`。每段含零起的发行 `position`、`passage_id`、`text_id`、`start_ms`、`end_ms`、`text` 和 `citation`。出处含 `transcript_id`、`recording_id`、`contribution_id` 及原件 `start_ms` 和 `end_ms`。选段窗必须成对提供起止值，段与窗有正长度交集时返回整个段及其出处。全文和选段正文按返回段序用一个换行连接。没有相交段时仍返回所查稿次，段表和正文为空。

未知对象或未发稿时返回 404。无效区间或字段返回 422。普通错误响应含 `error`。请求体无法解析为 JSON 时返回 400。存储失败返回 500，请求写入回滚。
