# Three Scenarios: Normal / Negated Stable States (Control-Forwarding) 详细分析

根据重构后的代码 (`2_route_analyzer.py`)，整理 3 种场景下的 normal/negated stable states (control-forwarding) 情况。

---

## 场景分类说明

### 变量命名格式
- Control-Forwarding 变量: `|0_CONTROL-FORWARDING_{device}_{interface}|`

### 关键概念
- **Active Interface**: 用于转发的最佳路由的接口（valid_interfaces）
- **Non-Active Interface**: 不用于转发的接口（all_interfaces - valid_interfaces）
- **Unused Interface**: 在 `0_unused_control_forwarding.txt` 中定义的接口，会被过滤掉

### 判断条件
- **Case 0**: `len(ecmp_routes) == 0` 或 `len(valid_interfaces) == 0`
- **Case 1**: `len(ecmp_routes) == 1` 且 `len(valid_interfaces) >= 1`
- **Case 2**: `len(ecmp_routes) > 1` 且 `len(valid_interfaces) >= 1`
  - `is_ecmp_after_filtering = True`: `len(valid_interfaces) > 1`（真正的 ECMP）
  - `is_ecmp_after_filtering = False`: `len(valid_interfaces) == 1`（过滤后只剩一个接口）

---

## Case 0: No routes (无路由)

### 场景描述
- 设备没有到达目标 IP 的路由
- 或者所有路由的 NextHop 都是 null（无效路由）

### Normal State (正常状态)

**生成的 Control-Forwarding Variables:**
```python
{
    '|0_CONTROL-FORWARDING_r1_Ethernet1|': 'false',
    '|0_CONTROL-FORWARDING_r1_Ethernet2|': 'false',
    '|0_CONTROL-FORWARDING_r1_Ethernet3|': 'false',
    ...
}
```

**SMT 约束:**
```smt2
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet1| false))
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet2| false))
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet3| false))
...
```

**含义**: 所有接口都必须是 `false`（因为没有路由，所以没有接口用于转发）

**代码位置**: `_handle_control_forwarding_case_0`, lines 1114-1121

### Negated State (否定状态)

**生成的 Negated Constraint:**

**情况 A: 多个有效接口 (len(violation_conditions) > 1)**
```smt2
(assert (or (not (= |0_CONTROL-FORWARDING_r1_Ethernet1| false))
            (not (= |0_CONTROL-FORWARDING_r1_Ethernet2| false))
            (not (= |0_CONTROL-FORWARDING_r1_Ethernet3| false))
            ...))
```

**情况 B: 单个有效接口 (len(violation_conditions) == 1)**
```smt2
(assert (not (= |0_CONTROL-FORWARDING_r1_Ethernet1| false)))
```

**含义**: 如果以下任一条件成立，就违反了正常状态：
- 至少有一个接口不是 `false`（即至少有一个接口是 `true`，用于转发）

**逻辑**: 
- 正常状态要求：所有接口 = `false`
- 否定状态要求：至少有一个接口不是 `false`（即至少有一个接口 = `true`）
- 使用 `OR` 表示：如果任何一个接口不是 `false`，就违反了正常状态

**格式说明**: 
- 使用 `(not (= var false))` 格式而不是 `(= (or ...) true)` 格式
- 这样更便于与 normal state 对比查看：
  - Normal: `(assert (= |0_CONTROL-FORWARDING_r1_Ethernet1| false))`
  - Negated: `(assert (not (= |0_CONTROL-FORWARDING_r1_Ethernet1| false)))`

**代码位置**: `_handle_control_forwarding_case_0`, lines 1097-1112

---

## Case 1: One route (单路由)

### 场景描述
- 设备有一条到达目标 IP 的路由
- 该路由使用一个接口进行转发（例如: `Ethernet1`）

### Normal State (正常状态)

**生成的 Control-Forwarding Variables:**
```python
{
    '|0_CONTROL-FORWARDING_r1_Ethernet1|': 'true',   # 活动接口
    '|0_CONTROL-FORWARDING_r1_Ethernet2|': 'false',  # 非活动接口
    '|0_CONTROL-FORWARDING_r1_Ethernet3|': 'false',
    ...
}
```

**SMT 约束:**
```smt2
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet1| true))
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet2| false))
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet3| false))
...
```

**含义**: 
- 活动接口 (`Ethernet1`) = `true`
- 所有非活动接口 = `false`

**代码位置**: `_handle_control_forwarding_case_1`, lines 1154-1164

### Negated State (否定状态)

**生成的 Negated Constraint:**

**情况 A: 多个接口 (len(violation_conditions) > 1)**
```smt2
(assert (or (not (= |0_CONTROL-FORWARDING_r1_Ethernet1| true))
            (not (= |0_CONTROL-FORWARDING_r1_Ethernet2| false))
            (not (= |0_CONTROL-FORWARDING_r1_Ethernet3| false))
            ...))
```

**情况 B: 单个接口 (len(violation_conditions) == 1)**
```smt2
(assert (not (= |0_CONTROL-FORWARDING_r1_Ethernet1| true)))
```

**含义**: 如果以下任一条件成立，就违反了正常状态：
1. 活动接口 (`Ethernet1`) 不是 `true`（即 `false`）
2. 任何一个非活动接口不是 `false`（即 `true`）

**逻辑**: 
- 正常状态要求：
  - 活动接口 = `true`
  - 非活动接口 = `false`
- 否定状态要求：
  - 活动接口不是 `true`（即 `false`），或者
  - 至少有一个非活动接口不是 `false`（即 `true`）
- 使用 `OR` 表示：如果满足任一违反条件，就违反了正常状态

**格式说明**: 
- 使用 `(not (= var true))` 和 `(not (= var false))` 格式
- 这样更便于与 normal state 对比查看：
  - Normal: `(assert (= |0_CONTROL-FORWARDING_r1_Ethernet1| true))`
  - Negated: `(assert (not (= |0_CONTROL-FORWARDING_r1_Ethernet1| true)))`
  - Normal: `(assert (= |0_CONTROL-FORWARDING_r1_Ethernet2| false))`
  - Negated: `(assert (not (= |0_CONTROL-FORWARDING_r1_Ethernet2| false)))`

**代码位置**: `_handle_control_forwarding_case_1`, lines 1130-1152

---

## Case 2: ECMP routes (ECMP 路由)

### 场景描述
- 设备有多条 ECMP 路由到达目标 IP
- 这些路由可能使用多个接口进行转发（例如: `Ethernet1`, `Ethernet2`）

### Normal State (正常状态)

#### 情况 2A: 真正的 ECMP (`is_ecmp_after_filtering = True`)

**生成的 Control-Forwarding Variables:**
```python
{
    '|0_CONTROL-FORWARDING_r1_Ethernet1|': '(or (= |0_CONTROL-FORWARDING_r1_Ethernet1| true) (= |0_CONTROL-FORWARDING_r1_Ethernet1| false))',
    '|0_CONTROL-FORWARDING_r1_Ethernet2|': '(or (= |0_CONTROL-FORWARDING_r1_Ethernet2| true) (= |0_CONTROL-FORWARDING_r1_Ethernet2| false))',
    '_overall_or_constraint': '(or (= |0_CONTROL-FORWARDING_r1_Ethernet1| true) (= |0_CONTROL-FORWARDING_r1_Ethernet2| true))',
    '|0_CONTROL-FORWARDING_r1_Ethernet3|': 'false',  # 非活动接口
    ...
}
```

**SMT 约束:**
```smt2
(assert (or (= |0_CONTROL-FORWARDING_r1_Ethernet1| true) (= |0_CONTROL-FORWARDING_r1_Ethernet1| false)))
(assert (or (= |0_CONTROL-FORWARDING_r1_Ethernet2| true) (= |0_CONTROL-FORWARDING_r1_Ethernet2| false)))
(assert (or (= |0_CONTROL-FORWARDING_r1_Ethernet1| true) (= |0_CONTROL-FORWARDING_r1_Ethernet2| true)))
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet3| false))
...
```

**含义**: 
- 每个活动接口可以是 `true` 或 `false`（取决于哪个路由被选中）
- **关键约束**: `_overall_or_constraint` 要求**至少有一个**活动接口必须是 `true`（因为至少有一个路由会被选中）
  - 格式: `(or (= interface1 true) (= interface2 true) ...)` - 更显式、直接、好检查
  - 优势: 可以直接看到每个接口的条件，不需要额外的 `(= ... true)` 包装
- 所有非活动接口 = `false`

#### 情况 2B: 过滤后只剩一个接口 (`is_ecmp_after_filtering = False`)

**生成的 Control-Forwarding Variables:**
```python
{
    '|0_CONTROL-FORWARDING_r1_Ethernet1|': 'true',   # 唯一的活动接口
    '|0_CONTROL-FORWARDING_r1_Ethernet2|': 'false', # 非活动接口
    '|0_CONTROL-FORWARDING_r1_Ethernet3|': 'false',
    ...
}
```

**SMT 约束:**
```smt2
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet1| true))
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet2| false))
(assert (= |0_CONTROL-FORWARDING_r1_Ethernet3| false))
...
```

**含义**: 
- 唯一的活动接口 = `true`
- 所有非活动接口 = `false`
- **注意**: 没有 `_overall_or_constraint`，因为只有一个活动接口

**代码位置**: `_handle_control_forwarding_case_2`, lines 1208-1230

### Negated State (否定状态)

**生成的 Negated Constraint:**

**情况 A: 多个活动接口 (len(active_interface_not_true_conditions) > 1)**
```smt2
(assert (or (and (not (= |0_CONTROL-FORWARDING_r1_Ethernet1| true))
                 (not (= |0_CONTROL-FORWARDING_r1_Ethernet2| true)))
            (not (= |0_CONTROL-FORWARDING_r1_Ethernet3| false))
            (not (= |0_CONTROL-FORWARDING_r1_Ethernet4| false))
            ...))
```

**情况 B: 单个活动接口 (len(active_interface_not_true_conditions) == 1)**
```smt2
(assert (or (not (= |0_CONTROL-FORWARDING_r1_Ethernet1| true))
            (not (= |0_CONTROL-FORWARDING_r1_Ethernet2| false))
            (not (= |0_CONTROL-FORWARDING_r1_Ethernet3| false))
            ...))
```

**含义**: 如果以下任一条件成立，就违反了正常状态：
1. **所有**活动接口都不是 `true`（即所有都是 `false`，使用 `AND`）
2. 任何一个非活动接口不是 `false`（即 `true`）

**逻辑**: 
- 正常状态要求：
  - 至少有一个活动接口 = `true`（通过 `_overall_or_constraint`）
  - 所有非活动接口 = `false`
- 否定状态要求：
  - 所有活动接口都不是 `true`（即所有都是 `false`，使用 `AND` 否定所有活动接口），或者
  - 至少有一个非活动接口不是 `false`（即 `true`，使用 `OR` 否定所有非活动接口）

**为什么使用 AND 否定活动接口？**
- 如果只是部分活动接口不是 `true`，其他活动接口可能是 `true`，仍然满足正常状态
- 只有当**所有**活动接口都不是 `true`（即所有都是 `false`）时，才违反了"至少有一个必须是 true"的要求

**格式说明**: 
- 使用 `(not (= var true))` 和 `(not (= var false))` 格式
- 这样更便于与 normal state 对比查看：
  - Normal: `(assert (or (= |0_CONTROL-FORWARDING_r1_Ethernet1| true) (= |0_CONTROL-FORWARDING_r1_Ethernet2| true)))`
  - Negated: `(assert (or (and (not (= |0_CONTROL-FORWARDING_r1_Ethernet1| true)) (not (= |0_CONTROL-FORWARDING_r1_Ethernet2| true))) ...))`

**代码位置**: `_handle_control_forwarding_case_2`, lines 1173-1207

---

## 总结对比表

| Case | 场景描述 | Normal Control-Forwarding | Negated Constraint | 关键区别 |
|------|---------|--------------------------|-------------------|---------|
| **0** | 无路由 | 所有接口 = false | `(or (not (= intf1 false)) (not (= intf2 false)) ...)` | 至少一个接口不是 false |
| **1** | 单路由 | 一个接口 = true，其他 = false | `(or (not (= active true)) (not (= non_active1 false)) ...)` | 活动接口不是 true 或非活动接口不是 false |
| **2A** | ECMP，多个接口 | 多个接口可以是 true/false，**至少一个 true** | `(or (and (not (= active1 true)) (not (= active2 true)) ...) (not (= non_active1 false)) ...)` | 使用 **AND** 否定所有活动接口 |
| **2B** | ECMP，单个接口 | 一个接口 = true，其他 = false | `(or (not (= active true)) (not (= non_active1 false)) ...)` | 与 Case 1 相同 |

---

## 关键设计要点

### 1. `_overall_or_constraint` 的使用
- **Case 0 (Negated)**: 使用 OR 约束，表示至少有一个接口 = true
- **Case 1 (Negated)**: 使用 OR 约束，表示违反条件
- **Case 2A (Normal)**: 使用 OR 约束，表示至少有一个活动接口 = true
- **Case 2A (Negated)**: 使用 AND + OR 组合，AND 否定所有活动接口，OR 否定所有非活动接口

### 2. Case 1 vs Case 2B 的相似性
- 两者都是：一个活动接口 = true，其他 = false
- Negated 约束也相同：`(or (active=false) (non_active1=true) ...)`

### 3. Case 2A 的特殊性
- Normal mode: 使用 `_overall_or_constraint` 确保至少有一个活动接口是 true
- Negated mode: 使用 `AND` 否定所有活动接口（所有活动接口都是 false）

### 4. 边界情况处理
- **Case 0**: 如果只有一个有效接口，直接设置为 `true`，不使用 OR 约束
- **Case 1**: 如果只有一个违反条件，直接使用该条件，不使用 OR 约束
- **Case 2**: 如果只有一个活动接口，不生成 `_overall_or_constraint`

---

## 代码实现位置

所有实现都在 `2_route_analyzer.py` 中：

- `generate_control_plane_variables_for_ecmp()`: 主函数，根据场景调用相应的 case 处理函数
- `_handle_control_forwarding_case_0()`: Case 0 处理
- `_handle_control_forwarding_case_1()`: Case 1 处理
- `_handle_control_forwarding_case_2()`: Case 2 处理
- `_get_all_device_interfaces()`: 获取设备的所有接口
- `_filter_valid_interfaces()`: 过滤掉 unused 接口

---

## 验证方法

对于每种场景，可以通过以下方式验证 normal/negated 是否正确：

1. **Normal State**: 检查生成的 control-forwarding variables 是否符合场景描述
2. **Negated State**: 检查生成的 negated constraint 是否与 normal state 形成矛盾
3. **Z3 验证**: 将 normal state 和 negated constraint 一起输入 Z3，应该返回 SAT（可满足），证明两者矛盾

---

## 与 Route Attributes 的对比

| 特性 | Route Attributes | Stable States |
|------|-----------------|---------------|
| **场景数量** | 7 种场景 | 3 种场景 |
| **变量类型** | Communities | Control-Forwarding |
| **Case 0** | 所有 communities = false | 所有接口 = false |
| **Case 1** | 一个 community = true | 一个接口 = true |
| **Case 2** | 多个 communities 可以是 true/false | 多个接口可以是 true/false |
| **Negated 逻辑** | 根据场景使用 AND/OR | 根据场景使用 AND/OR |

---

*文档生成时间: 2025.11.28*
*基于代码版本: 重构后的 `2_route_analyzer.py`*

