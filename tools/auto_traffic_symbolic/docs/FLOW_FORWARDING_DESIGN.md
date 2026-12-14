# Guarded forwarding 与 branch 子规约追溯

更新：2026-11-29。以用户确认的模型为准。

## 范围

已有每个设备的 branches、guard、branch-local 子规约。原 Stage 4 对设备的所有 branch 契约求 intersection；本功能回到 flow forwarding，记录路径上相关设备对应的 branch 及其原始契约。当前不做 intersection，不计算 traffic 容量约束。

Q3（k≤1）：F1、F2 都要求可达。Q4（k≤2）：仅 F1 要求可达；F2 后续按共同故障条件计算实际转发和流量。Q3 即使旧 JSON 未显式声明 reachabilityFlows，也以用户说明为准。

用户提供的 forwarding.json 仅帮助理解案例，不是算法输入，也不是需要建立的运行时依赖。

## 路径关联

从入口开始，按已有 forwarding 逐设备关联 branch；累计条件为故障预算与沿途 guard 的合取。SAT 才继续。保留路径、成立条件和每个设备对应的 branch/字段/行子规约，保留原始公式，不能把未使用的其他 branches 混入该路径。

不枚举所有故障，不要求逐故障建立记录；同一条路径的符号 guard 可以覆盖多个故障赋值。不同 flow 后续使用共同故障变量对齐。

NO_ROUTE 不是本阶段前置条件，不新增 NO_ROUTE branch 或子规约。若既有分支不足以继续，只报告当前位置的关联缺口。当前不扩展成完整可达性验证。

原始 provenance 的路由传播路径不等于实际数据路径；selected_peer 仅在已支持的直连 eBGP 边界内用于邻接映射。SR 必须按真实 SID/stack 转发，不能强行套用目的 MAIN branch。

## 当前进展

已实现直连 eBGP/接口转发的路径追溯及 Stage 3 契约关联。7 个测试通过。SR/递归 next-hop 未实现，完整 Q3/Q4 尚未验证。历史 symbolic_output_0010 的 seed 与 Stage 3 哈希不一致，被拒绝使用，未篡改历史产物。

详见 [实现说明](GUARDED_FORWARDING_IMPLEMENTATION.md)。
