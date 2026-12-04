# Seven Scenarios: Normal / Negated Route Attributes (Communities) 详细分析

根据重构后的代码 (`2_route_analyzer.py`)，整理 7 种场景下的 normal/negated route attributes (communities) 情况。

---

## 场景分类说明

### 变量命名格式
- Community 变量: `|0_{device}_OVERALL_BEST_None_community_{community}|`

### 判断条件
- **有社区定义**: `self.exact_communities` 不为空（`0_regex_communities.txt` 有内容）
- **无社区定义**: `self.exact_communities` 为空（`0_regex_communities.txt` 为空或不存在）

---

## Case 0: No routes (无路由)

### 场景描述
- 设备没有到达目标 IP 的路由

### Normal State (正常状态)

**生成的 Community Variables:**
```python
{
    '|0_r1_OVERALL_BEST_None_community_100:200|': 'false',
    '|0_r1_OVERALL_BEST_None_community_300:400|': 'false',
    ...
}
```

**SMT 约束:**
```smt2
(assert (= |0_r1_OVERALL_BEST_None_community_100:200| false))
(assert (= |0_r1_OVERALL_BEST_None_community_300:400| false))
...
```

**含义**: 所有定义的 communities 都必须是 `false`（因为没有路由，所以没有社区）

### Negated State (否定状态)

#### Case 0A: 有社区定义 (`self.exact_communities` 不为空)

**生成的 Negated Constraint:**
```smt2
(assert (or (not (= |0_r1_OVERALL_BEST_None_community_100:200| false))
            (not (= |0_r1_OVERALL_BEST_None_community_300:400| false))
            ...))
```

**含义**: 如果任何一个 community 不是 `false`（即变成 `true`），就违反了正常状态

**逻辑**: 正常状态要求所有 communities = false，否定状态要求至少有一个 community = true

#### Case 0B: 无社区定义 (`self.exact_communities` 为空)

**生成的 Negated Constraint:**
```smt2
# 无 negated constraint（因为没有定义 communities）
```

**含义**: 因为没有定义 communities，无法生成 negated constraint

**逻辑**: 无社区定义时，无法对 communities 进行否定

---

## Case 1: One route with community (单路由，有社区)

### 场景描述
- 设备有一条到达目标 IP 的路由
- 该路由携带一个 community（例如: `100:200`）

### Normal State (正常状态)

**生成的 Community Variables:**
```python
{
    '|0_r1_OVERALL_BEST_None_community_100:200|': 'true',   # 路由携带的社区
    '|0_r1_OVERALL_BEST_None_community_300:400|': 'false',  # 其他社区
    '|0_r1_OVERALL_BEST_None_community_500:600|': 'false',
    ...
}
```

**SMT 约束:**
```smt2
(assert (= |0_r1_OVERALL_BEST_None_community_100:200| true))
(assert (= |0_r1_OVERALL_BEST_None_community_300:400| false))
(assert (= |0_r1_OVERALL_BEST_None_community_500:600| false))
...
```

**含义**: 
- 路由携带的 community (`100:200`) = `true`
- 所有其他 communities = `false`

### Negated State (否定状态)

**生成的 Negated Constraint:**
```smt2
(assert (or (not (= |0_r1_OVERALL_BEST_None_community_100:200| true))
            (not (= |0_r1_OVERALL_BEST_None_community_300:400| false))
            (not (= |0_r1_OVERALL_BEST_None_community_500:600| false))
            ...))
```

**含义**: 如果以下任一条件成立，就违反了正常状态：
1. 路由携带的 community (`100:200`) 不是 `true`
2. 任何一个其他 community 不是 `false`（即变成 `true`）

**逻辑**: 
- 否定唯一的 true community
- 否定所有 false communities

**代码位置**: `_handle_community_case_1`, lines 768-782

---

## Case 2: One route without community (单路由，无社区)

### 场景描述
- 设备有一条到达目标 IP 的路由
- 该路由**不携带**任何 community

### Normal State (正常状态)

**生成的 Community Variables:**
```python
{
    '|0_r1_OVERALL_BEST_None_community_100:200|': 'false',
    '|0_r1_OVERALL_BEST_None_community_300:400|': 'false',
    ...
}
```

**SMT 约束:**
```smt2
(assert (= |0_r1_OVERALL_BEST_None_community_100:200| false))
(assert (= |0_r1_OVERALL_BEST_None_community_300:400| false))
...
```

**含义**: 所有定义的 communities 都必须是 `false`（因为路由不携带社区）

### Negated State (否定状态)

#### Case 2A: 有社区定义 (`self.exact_communities` 不为空)

**生成的 Negated Constraint:**
```smt2
(assert (or (not (= |0_r1_OVERALL_BEST_None_community_100:200| false))
            (not (= |0_r1_OVERALL_BEST_None_community_300:400| false))
            ...))
```

**含义**: 如果任何一个 community 不是 `false`（即变成 `true`），就违反了正常状态

**逻辑**: 正常状态要求所有 communities = false，否定状态要求至少有一个 community = true

#### Case 2B: 无社区定义 (`self.exact_communities` 为空)

**生成的 Negated Constraint:**
```smt2
# 无 negated constraint（因为没有定义 communities）
```

**含义**: 因为没有定义 communities，无法生成 negated constraint

**逻辑**: 无社区定义时，无法对 communities 进行否定

**代码位置**: `_handle_community_case_2`, lines 801-823

---

## Case 3: ECMP routes with different communities (ECMP，不同社区)

### 场景描述
- 设备有多条 ECMP 路由到达目标 IP
- **所有路由都携带社区**，但每个路由携带的社区**不同**
- 例如: 路由1携带 `100:200`，路由2携带 `300:400`，路由3携带 `500:600`

### Normal State (正常状态)

**生成的 Community Variables:**
```python
{
    '|0_r1_OVERALL_BEST_None_community_100:200|': '(or (= |0_r1_OVERALL_BEST_None_community_100:200| true) (= |0_r1_OVERALL_BEST_None_community_100:200| false))',
    '|0_r1_OVERALL_BEST_None_community_300:400|': '(or (= |0_r1_OVERALL_BEST_None_community_300:400| true) (= |0_r1_OVERALL_BEST_None_community_300:400| false))',
    '|0_r1_OVERALL_BEST_None_community_500:600|': '(or (= |0_r1_OVERALL_BEST_None_community_500:600| true) (= |0_r1_OVERALL_BEST_None_community_500:600| false))',
    '_overall_or_constraint': '(or (= |0_r1_OVERALL_BEST_None_community_100:200| true) (= |0_r1_OVERALL_BEST_None_community_300:400| true) (= |0_r1_OVERALL_BEST_None_community_500:600| true))',
    '|0_r1_OVERALL_BEST_None_community_700:800|': 'false',  # 其他社区
    ...
}
```

**SMT 约束:**
```smt2
(assert (or (= |0_r1_OVERALL_BEST_None_community_100:200| true) (= |0_r1_OVERALL_BEST_None_community_100:200| false)))
(assert (or (= |0_r1_OVERALL_BEST_None_community_300:400| true) (= |0_r1_OVERALL_BEST_None_community_300:400| false)))
(assert (or (= |0_r1_OVERALL_BEST_None_community_500:600| true) (= |0_r1_OVERALL_BEST_None_community_500:600| false)))
(assert (or (= |0_r1_OVERALL_BEST_None_community_100:200| true) (= |0_r1_OVERALL_BEST_None_community_300:400| true) (= |0_r1_OVERALL_BEST_None_community_500:600| true)))
(assert (= |0_r1_OVERALL_BEST_None_community_700:800| false))
...
```

**含义**: 
- 每个 ECMP 路由携带的 community 可以是 `true` 或 `false`（取决于哪个路由被选中）
- **关键约束**: `_overall_or_constraint` 要求**至少有一个** community 必须是 `true`（因为所有路由都有社区，至少有一个路由会被选中）
- 其他未涉及的 communities = `false`

### Negated State (否定状态)

**生成的 Negated Constraint:**
```smt2
(assert (or (and (not (= |0_r1_OVERALL_BEST_None_community_100:200| true))
                 (not (= |0_r1_OVERALL_BEST_None_community_300:400| true))
                 (not (= |0_r1_OVERALL_BEST_None_community_500:600| true)))
            (not (= |0_r1_OVERALL_BEST_None_community_700:800| false))
            (not (= |0_r1_OVERALL_BEST_None_community_900:1000| false))
            ...))
```

**含义**: 如果以下任一条件成立，就违反了正常状态：
1. **所有**涉及的 communities 都不是 `true`（即所有都是 `false`）- 使用 `AND`
2. 任何一个其他 community 不是 `false`（即变成 `true`）- 使用 `OR`

**逻辑**: 
- 正常状态要求：
  - 至少有一个涉及的 community 是 `true`（通过 `_overall_or_constraint`）
  - 所有其他 communities 必须是 `false`
- 否定状态要求：
  - 所有涉及的 communities 都是 `false`（使用 `AND` 否定所有 true communities）
  - 至少有一个其他 community 不是 `false`（使用 `OR` 否定所有 false communities）

**为什么使用 AND + OR？**
- `AND` 部分：只有当**所有**涉及的 communities 都是 `false` 时，才违反"至少有一个必须是 true"的要求
- `OR` 部分：如果任何一个应该是 `false` 的 community 变成 `true`，就违反了正常状态
- 这样确保了完整的约束覆盖，类似于 Case 1 和 Case 6 的逻辑

**代码位置**: `_handle_community_case_3`, lines 831-858

---

## Case 4: ECMP routes with some having communities (ECMP，部分路由有社区)

### 场景描述
- 设备有多条 ECMP 路由到达目标 IP
- **部分路由携带社区**，**部分路由不携带社区**
- 例如: 路由1携带 `100:200`，路由2携带 `300:400`，路由3不携带社区

### Normal State (正常状态)

**生成的 Community Variables:**
```python
{
    '|0_r1_OVERALL_BEST_None_community_100:200|': '(or (= |0_r1_OVERALL_BEST_None_community_100:200| true) (= |0_r1_OVERALL_BEST_None_community_100:200| false))',
    '|0_r1_OVERALL_BEST_None_community_300:400|': '(or (= |0_r1_OVERALL_BEST_None_community_300:400| true) (= |0_r1_OVERALL_BEST_None_community_300:400| false))',
    # 注意：没有 _overall_or_constraint，因为部分路由没有社区
    '|0_r1_OVERALL_BEST_None_community_500:600|': 'false',  # 其他社区
    ...
}
```

**SMT 约束:**
```smt2
(assert (or (= |0_r1_OVERALL_BEST_None_community_100:200| true) (= |0_r1_OVERALL_BEST_None_community_100:200| false)))
(assert (or (= |0_r1_OVERALL_BEST_None_community_300:400| true) (= |0_r1_OVERALL_BEST_None_community_300:400| false)))
(assert (= |0_r1_OVERALL_BEST_None_community_500:600| false))
...
```

**含义**: 
- 有社区的路由，其 community 可以是 `true` 或 `false`（取决于哪个路由被选中）
- **注意**: 没有 `_overall_or_constraint`，因为部分路由没有社区，所以不能保证至少有一个 community 是 `true`
- 其他未涉及的 communities = `false`

### Negated State (否定状态)

**生成的 Negated Constraint:**
```smt2
(assert (or (not (= |0_r1_OVERALL_BEST_None_community_500:600| false))
            (not (= |0_r1_OVERALL_BEST_None_community_700:800| false))
            ...))
```

**含义**: 如果任何一个**应该是 `false` 的 community** 不是 `false`（即变成 `true`），就违反了正常状态

**逻辑**: 
- 正常状态要求：部分 communities 可以是 `true` 或 `false`，其他 communities 必须是 `false`
- 否定状态要求：否定那些**必须是 `false` 的 communities**
- 使用 `OR` 表示：如果任何一个应该是 `false` 的 community 变成 `true`，就违反正常状态

**为什么只否定 false 的 communities？**
- 因为正常状态中，有社区的路由的 communities 可以变化（`true` 或 `false`）
- 但那些没有社区的路由对应的 communities 必须是 `false`
- 如果任何一个应该是 `false` 的 community 变成 `true`，就违反了正常状态

**代码位置**: `_handle_community_case_4`, lines 866-894

---

## Case 5: ECMP routes with no communities (ECMP，无社区)

### 场景描述
- 设备有多条 ECMP 路由到达目标 IP
- **所有路由都不携带社区**

### Normal State (正常状态)

**生成的 Community Variables:**
```python
{
    '|0_r1_OVERALL_BEST_None_community_100:200|': 'false',
    '|0_r1_OVERALL_BEST_None_community_300:400|': 'false',
    ...
}
```

**SMT 约束:**
```smt2
(assert (= |0_r1_OVERALL_BEST_None_community_100:200| false))
(assert (= |0_r1_OVERALL_BEST_None_community_300:400| false))
...
```

**含义**: 所有定义的 communities 都必须是 `false`（因为所有路由都不携带社区）

### Negated State (否定状态)

#### Case 5A: 有社区定义 (`self.exact_communities` 不为空)

**生成的 Negated Constraint:**
```smt2
(assert (or (not (= |0_r1_OVERALL_BEST_None_community_100:200| false))
            (not (= |0_r1_OVERALL_BEST_None_community_300:400| false))
            ...))
```

**含义**: 如果任何一个 community 不是 `false`（即变成 `true`），就违反了正常状态

**逻辑**: 正常状态要求所有 communities = false，否定状态要求至少有一个 community = true

#### Case 5B: 无社区定义 (`self.exact_communities` 为空)

**生成的 Negated Constraint:**
```smt2
# 无 negated constraint（因为没有定义 communities）
```

**含义**: 因为没有定义 communities，无法生成 negated constraint

**逻辑**: 无社区定义时，无法对 communities 进行否定

**代码位置**: `_handle_community_case_5`, lines 903-925

---

## Case 6: ECMP routes with identical communities (ECMP，相同社区)

### 场景描述
- 设备有多条 ECMP 路由到达目标 IP
- **所有路由都携带相同的社区**（例如: 所有路由都携带 `100:200`）

### Normal State (正常状态)

**生成的 Community Variables:**
```python
{
    '|0_r1_OVERALL_BEST_None_community_100:200|': 'true',   # 所有路由都携带的社区
    '|0_r1_OVERALL_BEST_None_community_300:400|': 'false', # 其他社区
    '|0_r1_OVERALL_BEST_None_community_500:600|': 'false',
    ...
}
```

**SMT 约束:**
```smt2
(assert (= |0_r1_OVERALL_BEST_None_community_100:200| true))
(assert (= |0_r1_OVERALL_BEST_None_community_300:400| false))
(assert (= |0_r1_OVERALL_BEST_None_community_500:600| false))
...
```

**含义**: 
- 所有路由都携带的 community (`100:200`) = `true`
- 所有其他 communities = `false`

### Negated State (否定状态)

**生成的 Negated Constraint:**
```smt2
(assert (or (not (= |0_r1_OVERALL_BEST_None_community_100:200| true))
            (not (= |0_r1_OVERALL_BEST_None_community_300:400| false))
            (not (= |0_r1_OVERALL_BEST_None_community_500:600| false))
            ...))
```

**含义**: 如果以下任一条件成立，就违反了正常状态：
1. 所有路由都携带的 community (`100:200`) 不是 `true`
2. 任何一个其他 community 不是 `false`（即变成 `true`）

**逻辑**: 
- 否定唯一的 true community
- 否定所有 false communities

**代码位置**: `_handle_community_case_6`, lines 933-955

---

## 总结对比表

| Case | 场景描述 | Normal Communities | Negated Constraint | 关键区别 |
|------|---------|-------------------|-------------------|---------|
| **0** | 无路由 | 所有 = false | 0A: `(or (not (= comm false)) ...)`<br>0B: 无 negated constraint | 区分有无社区定义 |
| **1** | 单路由，有社区 | 一个 = true，其他 = false | `(or (not (= comm_i true)) (not (= comm_j false)) ...)` | 否定 true + 所有 false |
| **2** | 单路由，无社区 | 所有 = false | 2A: `(or (not (= comm false)) ...)`<br>2B: 无 negated constraint | 区分有无社区定义 |
| **3** | ECMP，不同社区 | 多个可以是 true/false，**至少一个 true** | `(or (and (not (= comm_i true)) ...) (not (= comm_k false)) ...)` | 使用 **AND** 否定所有 true + **OR** 否定所有 false |
| **4** | ECMP，部分有社区 | 部分可以是 true/false，其他 = false | `(or (not (= comm_k false)) ...)` | 只否定 **false** 的 communities |
| **5** | ECMP，无社区 | 所有 = false | 5A: `(or (not (= comm false)) ...)`<br>5B: 无 negated constraint | 区分有无社区定义 |
| **6** | ECMP，相同社区 | 一个 = true，其他 = false | `(or (not (= comm_i true)) (not (= comm_j false)) ...)` | 否定 true + 所有 false |

---

## 关键设计要点

### 1. Case 0/2/5 的 A/B 区分
- **A**: 有社区定义 → 否定所有 false communities
- **B**: 无社区定义 → 无 negated constraint（无法对 communities 进行否定）

### 2. Case 3 vs Case 4 的区别
- **Case 3**: 所有路由都有社区 → 使用 **AND** 否定所有 true communities + **OR** 否定所有 false communities
- **Case 4**: 部分路由有社区 → 使用 **OR** 否定所有 false communities（不否定 true communities，因为它们可以变化）

### 3. Case 1 vs Case 6 的相似性
- 两者都是：一个 community = true，其他 = false
- Negated 约束也相同：否定 true + 所有 false

### 4. `_overall_or_constraint` 的使用
- 只在 **Case 3** 中使用
- 确保至少有一个 community 是 `true`（因为所有路由都有社区）

---

## 代码实现位置

所有实现都在 `2_route_analyzer.py` 中：

- `generate_community_variables()`: 主函数，根据场景调用相应的 case 处理函数
- `_handle_community_case_0()`: Case 0 处理
- `_handle_community_case_1()`: Case 1 处理
- `_handle_community_case_2()`: Case 2 处理
- `_handle_community_case_3()`: Case 3 处理
- `_handle_community_case_4()`: Case 4 处理
- `_handle_community_case_5()`: Case 5 处理
- `_handle_community_case_6()`: Case 6 处理
- `generate_negated_route_attributes_constraint()`: 调用 `generate_community_variables(negated_mode=True)` 生成 negated 约束

---

## 验证方法

对于每种场景，可以通过以下方式验证 normal/negated 是否正确：

1. **Normal State**: 检查生成的 community variables 是否符合场景描述
2. **Negated State**: 检查生成的 negated constraint 是否与 normal state 形成矛盾
3. **Z3 验证**: 将 normal state 和 negated constraint 一起输入 Z3，应该返回 SAT（可满足），证明两者矛盾

---

*文档生成时间: 2025.11.28*
*基于代码版本: 重构后的 `2_route_analyzer.py`*

