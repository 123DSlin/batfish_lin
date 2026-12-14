# Q2 编码字段契约重生成

本次使用 `auto_traffic_symbolic` 的 Stage 1–4，复用 Q2 原始 SMT 和符号路由输入；未复用旧 Stage 1–4 或 `source-commands` 契约。输入声明 `symbolic_prefix_length_ranges=variable-inclusive-bounds`，因此未重新运行 Java 导出。

新来源为 Userstudy 的 `sources/q2_encoded_fields_20261214/q1`。Q2 registry、题目 JSON、全部 subspec 输入和阶段产物、两类路径契约以及前端缓存均已切换。Q1 和其他题目保持原来源。旧 Q2 和共享文件保存在 Userstudy 的 `q2_encoded_fields_backup_20261214`。

求解粒度为编码字段：IP/mask 联合释放；length 和范围上下界分别处理。不应用原始命令 CIDR 编译器。展示锚点由原命令位置映射到编码字段 ID，只负责定位，不增加源语法约束。`encoded_view.json` 是展示适配层，原始 Stage 3/4 公式未修改。完整合法 CIDR 命令修改范围不能由 IP/mask 字段契约单独推出。

生成命令：

```sh
.venv/bin/python auto_traffic_symbolic/tools/run.py auto_traffic_symbolic/runs/q2_encoded_fields_20261214/work --k 2 --workers 4 --timeout 180
.venv/bin/python auto_traffic_symbolic/4_plus_path_subspecs.py auto_traffic_symbolic/runs/q2_encoded_fields_20261214/work --k 2 --source d --destination 5.5.5.5/32 --final-node x --timeout 180 --output auto_traffic_symbolic/runs/q2_encoded_fields_20261214/work/stage4_plus
.venv/bin/python auto_traffic_symbolic/4_plus_forwarding_subspecs.py auto_traffic_symbolic/runs/q2_encoded_fields_20261214/work --k 2 --source d --destination 5.5.5.5/32 --final-node x --timeout 180
```

检查入口为 `verify.py`、`validation.json`、`installation.json`。11 个分支、189 项投影等价检查，最终 29 个字段、14 行。Stage 4、三条 whole-branch 路径契约和三条 forwarding 路径契约共 21 项覆盖见证检查通过：5.5.5.5/32 和 5.5.5.0/24 的 IP/mask 候选 SAT，6.6.6.0/24 UNSAT。三个路径覆盖的故障集合数量分别为 22、2、5，总计 29。

另通过 8 项 path-contract 测试、7 项 provenance 测试及三个生成 JS 文件的语法检查。安装后核对来源 manifest 哈希、共享文件哈希及活动 Stage 3/4 副本一致性。没有进行浏览器视觉验证。旧手工 English 没有复制到新公式；Q2 浏览器 English 缓存使用新命名空间，防止旧的精确 /32 描述覆盖新结果。

`refresh_data.py` 已支持按 registry 的 `encoded-fields` 标记读取展示适配层，后续刷新不会重新套用 source-command 编译。`key_subspec_english.py` 另外修正了空契约 Origin 元数据被误读为 English 的问题。
