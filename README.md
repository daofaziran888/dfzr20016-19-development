# 客服意图自动分拣台

客服人员将用户咨询文本输入分拣台，系统基于本地规则匹配和文本相似度计算自动预测意图分类，低置信度转人工复核，复核结果回流参与下一次匹配优化。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py     通用查询/导出/登记/动作接口
│   ├── app/routers/admission.py    批次准入清单专用接口
│   ├── app/services/<key>.py       每个模块独立领域逻辑
│   ├── app/services/admission_batch.py  批次准入、终审投递、恢复交接、语料追溯
│   ├── app/services/base.py        共享服务骨架
│   └── app/store.py            内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 咨询登记 | `inquiry` | 咨询记录 | 用户编号、咨询内容、咨询渠道 |
| 意图预测 | `intent_predict` | 预测结果 | 原始咨询、预测分类、置信度分数 |
| 人工复核 | `human_review` | 复核记录 | 原预测分类、人工判定、修正原因 |
| 意图分类 | `category` | 意图类别 | 类别名称、关键词集、优先级 |
| 关键词库 | `keyword_lib` | 关键词 | 关键词、所属类别、匹配权重 |
| 相似案例 | `similar_case` | 历史案例 | 参考咨询、参考分类、相似度分值 |
| 用户反馈 | `feedback` | 反馈记录 | 关联咨询、反馈类型、反馈日期 |
| 转接路由 | `routing` | 路由规则 | 意图类别、目标坐席、转接条件 |
| 模型统计 | `model_stats` | 统计指标 | 统计日期、总预测量、准确率 |
| 批量导入 | `batch_load` | 导入批次 | 数据来源、导入数量、导入日期 |
| 坐席管理 | `agent` | 坐席信息 | 坐席姓名、技能组、在线状态 |
| 升级报送 | `escalation` | 升级记录 | 咨询编号、升级原因、当前处理 |
| 应答模板 | `template_reply` | 话术模板 | 模板名称、适用类别、话术内容 |
| 响应时效 | `sla` | 时效记录 | 咨询编号、首次响应、解决时长 |
| 质检抽样 | `quality` | 质检记录 | 被检咨询、质检标准、抽检评分 |
| 知识条目 | `knowledge` | 知识库 | 条目标题、所属分类、内容摘要 |
| 标注工具 | `label_tool` | 标注数据 | 原始文本、标注类别、标注人员 |
| 批次准入清单 | `admission_batch` | 准入批次/准入子项 | 批次编号、来源身份、原文、真实标签、子项状态、交付回执 |
| 阈值配置 | `threshold` | 配置参数 | 参数名称、当前阈值、生效时间 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 工作台使用

分类器在本机用带标签的反馈样本构建 TF-IDF 向量，按余弦相似度寻找邻近样本。样本不足或类别分数接近时转人工复核，复核记录会进入后续预测。无需模型密钥。

## 批次准入清单

标注工具缺少把同批草稿标注批量转成训练材料的操作，新增「批次准入清单」模块（`admission_batch`），让管理员多选核对过的原文和真实标签，登记哪些材料可以提供给意图预测。

准入规则：

- 只有管理员本次明确选中的行会进入批次；文件或工作台随后补的行必须在自己的批次里另行确认，终审后的批次拒绝补登。
- 同一条咨询若两个来源给出不同类别，两条来源以「标注人/登记编号」身份分别保留，不做合并。
- 终审前的草稿、已撤回来源在终审或恢复复核时判为「已失效」，不能计入训练；终审已受理但尚未交付时 L2 在单条入口撤回，恢复交接会把该问题标记为转人工。
- 投给模型的回执中断时批次停在「投递中断」，已完成项回执原样保留；恢复交接只复核未交付子项，来源改判与同一来源重复接收都在子项「来历」和批次事件中分别留痕可查。
- 意图预测只消费实际「已交付」的准入快照（`GET /api/admission/corpus`），预测结果带 `准入引用` 字段说明命中的批次、子项和来源身份；从预测行可关联到准入清单实质公开的子项（`GET /api/admission/batches/{id}/items/{item_id}`）。
- 上一轮已交付的样本出处随预测记录落库；终审完成与撤回同时发生时，旧预测仍可查到样本出处，本轮只能消费实际交付成功的标注。

专用接口：

| 接口 | 说明 |
| --- | --- |
| `POST /api/admission/batches` | 登记管理员选中的来源行，生成或追加草稿批次 |
| `POST /api/admission/batches/{id}/final-review` | L1 终审受理并投递，`delivered_item_ids` 模拟回执中断 |
| `POST /api/admission/batches/{id}/resume` | 恢复交接，保留完成项回执、复核未交付项 |
| `GET /api/admission/corpus` | 意图预测实际生效的已交付语料快照 |
| `POST /api/admission/explain-reference` | 按当前咨询原文说明引用到的准入子项 |
| `GET /api/admission/batches/{id}/items/{item_id}` | 从预测命中详情关联回准入子项及来历 |
