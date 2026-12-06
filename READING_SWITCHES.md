# 展读本换版与读卡

## 两台读台

馆务台和巡展读台各自运行馆内档案服务，各用独立的 SQLite 文件，只通过本机 HTTP 交接。两台先按原有接口发行相同的固定稿，再启用一个展读本。启动配置 `READING_BOOK_ID` 指定本站提供的展读本号，`READING_INITIAL_EDITION_ID` 指定本站的固定起始稿次，`READING_PEER_URL` 指定另一台的环回 HTTP 地址。样例使用 `B1` 和 `E1`。展读本的当前稿与普通发行的当前稿各自办理。

## 馆务台受理换版

`POST /reading-switches` 接收 `book_id`、`switch_id`、`proof_id`。每项均为含非空白字符的字符串。定稿必须已经审核并与起始稿的录音和稿窗一致。找不到指定定稿返回 404，录音或稿窗不符返回 422。条件齐备且两台连通时，馆务台须能办成换版。

`GET /reading-switches/{switch_id}` 是馆务台的只读查询。确认生效时，办理和查询均返回 200 及 `{"switch_id":"W1","status":"effective","edition_id":"E2"}`，其中 `edition_id` 是两台一致使用的正式稿次号。已受理但本站无法确认结果时返回 202 及 `{"switch_id":"W1","status":"pending"}`。未知换版号的查询返回 404。失答或重开后可用原 POST 同参续办或复领。已受理的换版号改参，或为同一展读本另号办理换版，返回 409。

一旦换版生效，两台此后新发的卡都须遵守同一个正式结果。本站能够确认当前稿时，即使对方失联，也须按可确认的稿次发新卡。恢复通信后，可按原换版号核回正式稿次，两台新卡均须遵循该结果。

## 两台办理读卡

两台的 `POST /reading-cards` 均接收 `book_id` 和 `card_id`，两项均为含非空白字符的字符串。可同时提供 `start_ms` 和 `end_ms`，要求为 JSON 整数且 `0 <= start_ms < end_ms`。两项均省略时取全文。按正长相交取出整段，窗口内无相交段时可出具空卡。

成功返回 200，包含 `book_id`、`card_id`、`basis`、`edition_id`、`segments` 和 `text`。能够确定稿次时，`basis` 为 `edition`，`edition_id` 为该稿次号。两稿在申请窗口一致但本站尚不能确定稿次时，`basis` 为 `agreement`，`edition_id` 为 `null`。

`segments` 按所选段落的顺序排列，每项含 `start_ms`、`end_ms`、`text` 和 `citation`。出处应完整保留该段的 `transcript_id`、`recording_id`、`contribution_id`、原件 `start_ms` 和 `end_ms`。以整个 `segments` 数组的内容和顺序判断两稿在本窗是否一致。版本内的文字件号、段落号和全稿段位号只用于原读回。卡的 `text` 用换行连接各段原文，空卡为 `segments: []` 和 `text: ""`。

待核且所选窗口有差异时返回 202 及 `{"book_id":"B1","card_id":"C1","status":"pending"}`，无正文和段落，卡号仍可办理。卡号属于出具它的读台。成功卡按该台原卡号和同参复领，停启以及后来的换版核实都不改变原卡。已发卡号改参返回 409。未知业务编号返回 404，无效业务字段返回 422。普通发稿及当前、固定稿次读回沿原入口办理。

## 工作日样例

使用 `examples/day.json` 的原请求。两台各自办理至 `selected`，这时 `E1` 的左段 `[0,1000)` 出自 T1，右段 `[1000,2000)` 出自 T2。只有馆务台继续办理 `new_source` 至 `new_review`，得 P2，左段更正为 T3，右段仍出自 T2。换版申请为 `{"book_id":"B1","switch_id":"W1","proof_id":"P2"}`。

在一台尚无法确认换版结果时，以 `{"book_id":"B1","card_id":"C1","start_ms":999,"end_ms":1001}` 申请跨缝卡，应取得 202。左窗和全文申请也应暂候。`{"book_id":"B1","card_id":"C2","start_ms":1000,"end_ms":1500}` 应取得 200，卡上只有完整的 `[1000,2000)` 潮水段及 T2 出处，`basis` 为 `agreement`。窗口 `[2000,2500)` 可发空卡。断联中重开该台可凭 C2 原参领回同一张卡。核回换版后，C1 可按原参办成，包含 T3 和 T2。此前出具的 C2 保持原样。另一次用同样的时码和旧左段原文登记 T3，并以 T3 审定左段，待核时左窗仍须暂候。

## 原服务和双台演练

`python3 -B -m examples.switch_lab` 在两个临时库中执行普通发行，扣下新一期普通发行的响应并重开巡展台，核对两个普通当前稿、固定稿和原号复领。`prepare_desks` 可将同一份 V1 输入送给两个提供 `call(method, path, body)` 的 HTTP 客户端。`running_link` 提供环回转发地址，可按方法和路径扣回一次完整响应，再断开或接回链路。两个方向可各开一个转发地址。

`python3 -B -m examples.switch_lab serve --host 127.0.0.1 --port 0 --db hall.sqlite` 启动普通馆务服务，并打印监听地址。另用 `tour.sqlite` 启动巡展台。`GET /healthz` 检查启动。运行清单登记 `start`、`readiness_path`、`verify` 和 `demo`，其中 `python3 -B check_project.py` 执行原有回归，`python3 -B -m examples.day` 执行原单台工作日流程。
