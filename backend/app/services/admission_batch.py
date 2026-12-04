"""批次准入清单领域服务。

管理员把核对过的标注数据（原文 + 真实标签）按批次登记后投递给意图预测，
只有批次内明确选中且实际交付成功的子项才会进入训练语料。

设计要点：
- 每条准入子项保留来源身份（来源模块、来源行 id、来源标注人），同文不同来源分别登记；
- 终审前的草稿、已撤回来源在准入校验时直接判失效，不能计入训练；
- 投递回执可能中断，恢复交接时保留已完成项回执，只复核未交付项；
- 来源在此期间被改判或同一来源重复接收时，分别留下可查的来历记录；
- 意图预测只消费本模块"已交付"的子项，并能据此向当前咨询说明引用出处。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 准入子项的办理状态
ITEM_PENDING = "待终审"
ITEM_INTERRUPTED = "投递中断"
ITEM_DELIVERED = "已交付"
ITEM_INVALID = "已失效"

# 批次整体状态
BATCH_DRAFT = "草稿"
BATCH_REVIEWING = "终审中"
BATCH_INTERRUPTED = "投递中断"
BATCH_DELIVERED = "已交付"
BATCH_CLOSED = "已关闭"

VALID_ITEM_STATUSES = {ITEM_PENDING, ITEM_INTERRUPTED, ITEM_DELIVERED, ITEM_INVALID}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class AdmissionBatchService(BaseModuleService):
    MODULE = "admission_batch"
    ENTITY = "准入批次"
    OPERATION_TERM = "提交终审"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "批次编号", "批次名称", "来源说明", "准入子项数", "已交付数",
        "失效子项数", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["批次名称", "负责人"]
    # 批次走自己的状态机，通用动作只保留关闭；终审/恢复走专用接口
    STATUS_ORDER = [BATCH_DRAFT, BATCH_REVIEWING, BATCH_INTERRUPTED, BATCH_DELIVERED, BATCH_CLOSED]
    ACTION_RULES = {"关闭批次": BATCH_CLOSED}
    NEGATIVE_ACTIONS: list[str] = []

    # ------------------------------------------------------------------
    # 通用列表/登记骨架适配：批次行展示用的是汇总字段
    # ------------------------------------------------------------------
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f) or "").strip()]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        batch_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        entry = {
            "id": batch_id,
            "批次编号": values.get("批次编号") or f"ADMI-{batch_id:04d}",
            "批次名称": values.get("批次名称"),
            "来源说明": values.get("来源说明", ""),
            "登记编号": values.get("登记编号") or f"ADMI-{batch_id:04d}",
            "负责人": values.get("负责人"),
            "生效版本": values.get("生效版本", "v1.0"),
            "备注说明": values.get("备注说明", ""),
            "准入子项数": 0,
            "已交付数": 0,
            "失效子项数": 0,
            "items": [],
            "receipts": [],
            "events": [],
            "status": BATCH_DRAFT,
            "pending": True,
            "abnormal": False,
            "创建时间": _now(),
            "更新时间": _now(),
        }
        rows.append(entry)
        return entry, []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            if action == "关闭批次":
                if entry["status"] in (BATCH_DELIVERED, BATCH_CLOSED):
                    return None, "已交付或已关闭的批次不能重复关闭"
                entry["status"] = BATCH_CLOSED
                entry["pending"] = False
                self._append_event(entry, "关闭批次", "管理员关闭批次，未交付子项不再投递")
                entry["更新时间"] = _now()
                return entry, "批次已关闭"
            return None, f"动作「{action}」不在可执行范围内"

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------
    @staticmethod
    def _append_event(batch: dict[str, Any], kind: str, detail: str) -> None:
        batch.setdefault("events", []).append({
            "seq": len(batch.get("events", [])) + 1,
            "时间": _now(),
            "类型": kind,
            "说明": detail,
        })

    @staticmethod
    def _source_label(item: dict[str, Any]) -> str:
        return f"{item.get('来源模块', '')}#{item.get('来源行id')}"

    def _snapshot_source(self, item: dict[str, Any]) -> dict[str, Any] | None:
        """读取来源行当前内容；来源被删除时返回 None。"""
        module = item.get("来源模块")
        source_id = item.get("来源行id")
        if module not in ("label_tool", "human_review"):
            return None
        return store.find(module, int(source_id))

    @staticmethod
    def _source_identity(source: dict[str, Any]) -> str:
        """来源身份：标注人/复核人 + 登记编号，同文不同来源据此区分。"""
        person = source.get("标注人员") or source.get("复核人") or "未知来源"
        code = source.get("登记编号", "")
        return f"{person}/{code}"

    def _eligible(self, source: dict[str, Any] | None) -> tuple[bool, str]:
        """终审前的草稿与已撤回来源都不能计入训练。"""
        if source is None:
            return False, "来源记录已不存在"
        status = source.get("status", "")
        if status == "已撤回":
            return False, "来源已撤回，不得进入训练"
        if status != "已确认":
            return False, f"来源状态为{status}，终审前不得进入训练"
        text = source.get("原始文本") or source.get("修正原因") or ""
        label = source.get("标注类别") or source.get("人工判定") or ""
        if not str(text).strip() or not str(label).strip():
            return False, "来源缺少原文或真实标签"
        return True, ""

    def _refresh_summary(self, batch: dict[str, Any]) -> None:
        items = batch.get("items", [])
        batch["准入子项数"] = len(items)
        batch["已交付数"] = sum(1 for it in items if it.get("子项状态") == ITEM_DELIVERED)
        batch["失效子项数"] = sum(1 for it in items if it.get("子项状态") == ITEM_INVALID)

    def _next_item_id(self, batch: dict[str, Any]) -> int:
        return max((int(it.get("子项id", 0)) for it in batch.get("items", [])), default=0) + 1

    # ------------------------------------------------------------------
    # 1) 登记：管理员多选核对过的原文和真实标签，明确选中才入清单
    # ------------------------------------------------------------------
    def register_selections(
        self,
        name: str,
        owner: str,
        selections: list[dict[str, Any]],
        *,
        source_note: str = "",
        remark: str = "",
        batch_id: int | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """登记一批明确选中的来源行；batch_id 给定时向草稿批次追加。"""
        if not selections:
            return None, "至少选择一条核对过的原文和真实标签"
        normalized: list[tuple[str, int]] = []
        for sel in selections:
            module = str(sel.get("来源模块", "")).strip()
            source_id = sel.get("来源行id")
            if module not in ("label_tool", "human_review"):
                return None, f"不支持的来源模块：{module}"
            try:
                source_id = int(source_id)
            except (TypeError, ValueError):
                return None, "来源行id必须是整数"
            normalized.append((module, source_id))

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            if batch_id is None:
                new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
                batch = {
                    "id": new_id,
                    "批次编号": f"ADMI-{new_id:04d}",
                    "批次名称": name,
                    "来源说明": source_note,
                    "登记编号": f"ADMI-{new_id:04d}",
                    "负责人": owner,
                    "生效版本": "v1.0",
                    "备注说明": remark,
                    "准入子项数": 0,
                    "已交付数": 0,
                    "失效子项数": 0,
                    "items": [],
                    "receipts": [],
                    "events": [],
                    "status": BATCH_DRAFT,
                    "pending": True,
                    "abnormal": False,
                    "创建时间": _now(),
                    "更新时间": _now(),
                }
                rows.append(batch)
            else:
                batch = next((r for r in rows if int(r.get("id", 0)) == batch_id), None)
                if batch is None:
                    return None, f"准入批次 {batch_id} 不存在"
                if batch["status"] != BATCH_DRAFT:
                    return None, "只有草稿批次允许补登子项，文件或工作台随后补的行必须另行确认"

            existing = {
                (it.get("来源模块"), int(it.get("来源行id")))
                for it in batch["items"]
            }
            # 同一批次内同一来源重复接收：保留首次登记，重复项单独登记为可查记录
            repeated: list[str] = []
            for module, source_id in normalized:
                key = (module, source_id)
                if key in existing:
                    repeated.append(f"{module}#{source_id}")
                    self._append_event(
                        batch, "重复来源拒收",
                        f"同一来源 {module}#{source_id} 被重复接收，保留首次登记的子项",
                    )
                    continue
                source = store.find(module, source_id)
                if source is None:
                    return None, f"来源行 {module}#{source_id} 不存在，无法登记"
                text = source.get("原始文本") or source.get("修正原因") or ""
                label = source.get("标注类别") or source.get("人工判定") or ""
                person = source.get("标注人员") or source.get("复核人") or owner
                item_id = self._next_item_id(batch)
                batch["items"].append({
                    "子项id": item_id,
                    "子项编号": f"{batch['批次编号']}-I{item_id:02d}",
                    "来源模块": module,
                    "来源行id": source_id,
                    "来源登记编号": source.get("登记编号", ""),
                    "来源身份": self._source_identity(source),
                    "原文": text,
                    "真实标签": label,
                    "选中时间": _now(),
                    "确认人": owner,
                    "子项状态": ITEM_PENDING,
                    "失效原因": "",
                    "准入快照": None,
                    "回执": None,
                    "来历": [{
                        "时间": _now(),
                        "环节": "管理员选中登记",
                        "来源状态": source.get("status", ""),
                        "标签": label,
                        "说明": "管理员本次明确选中，允许进入终审",
                    }],
                })
                existing.add(key)

            self._refresh_summary(batch)
            self._append_event(
                batch, "登记选中项",
                f"管理员 {owner} 明确选中 {len(normalized) - len(repeated)} 条来源"
                + (f"，重复拒收 {len(repeated)} 条" if repeated else ""),
            )
            batch["更新时间"] = _now()
            return batch, ("登记成功" if not repeated else f"登记成功，重复来源 {len(repeated)} 条已拒收并记录")

    # ------------------------------------------------------------------
    # 2) 终审受理 + 投递给模型（回执可能中断）
    # ------------------------------------------------------------------
    def submit_final_review(
        self, batch_id: int, *, delivered_item_ids: list[int] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """L1 终审受理并向模型投递。

        delivered_item_ids 模拟投给模型的回执：在这个集合内的子项拿到交付回执，
        其余子项回执中断。不给定时默认全部尝试投递、全部成功。
        """
        with store.edit(self.MODULE):
            batch = store.find(self.MODULE, batch_id)
            if batch is None:
                return None, f"准入批次 {batch_id} 不存在"
            if batch["status"] not in (BATCH_DRAFT, BATCH_INTERRUPTED):
                return None, f"批次当前为{batch['status']}，不能受理终审"
            if not batch.get("items"):
                return None, "批次内没有已确认选中的子项"

            batch["status"] = BATCH_REVIEWING
            self._append_event(batch, "终审受理", f"L1 终审受理批次 {batch['批次编号']}")

            delivered_set = {int(x) for x in delivered_item_ids} if delivered_item_ids is not None else None
            ok_count = 0
            interrupted: list[dict[str, Any]] = []
            for item in batch["items"]:
                if item["子项状态"] == ITEM_DELIVERED:
                    # 恢复交接时保留完成项回执，不重复投递
                    ok_count += 1
                    continue
                if item["子项状态"] == ITEM_INVALID:
                    continue
                source = self._snapshot_source(item)
                eligible, reason = self._eligible(source)
                if not eligible:
                    item["子项状态"] = ITEM_INVALID
                    item["失效原因"] = reason
                    item["来历"].append({
                        "时间": _now(), "环节": "终审核验",
                        "来源状态": source.get("status", "") if source else "已删除",
                        "标签": item.get("真实标签", ""),
                        "说明": reason,
                    })
                    self._append_event(batch, "子项失效", f"{item['子项编号']}：{reason}")
                    continue

                # 来源在此期间被改判：记录改判来历，以终审当时的真实标签为准
                if source is not None:
                    current_label = source.get("标注类别") or source.get("人工判定") or ""
                    if current_label != item.get("真实标签"):
                        item["来历"].append({
                            "时间": _now(), "环节": "来源改判核验",
                            "来源状态": source.get("status", ""),
                            "标签": current_label,
                            "说明": f"来源标签由「{item.get('真实标签')}」改判为「{current_label}」，按终审快照保留原选中标签",
                        })
                        self._append_event(
                            batch, "来源改判",
                            f"{item['子项编号']} 来源标签改判：{item.get('真实标签')} → {current_label}",
                        )

                will_deliver = delivered_set is None or int(item["子项id"]) in delivered_set
                if will_deliver:
                    self._mark_delivered(batch, item, source)
                    ok_count += 1
                else:
                    item["子项状态"] = ITEM_INTERRUPTED
                    item["回执"] = {
                        "交付状态": "中断", "时间": _now(),
                        "说明": "投给模型的回执中断，等待恢复交接",
                    }
                    item["来历"].append({
                        "时间": _now(), "环节": "投递回执中断",
                        "来源状态": source.get("status", ""),
                        "标签": item["真实标签"],
                        "说明": "模型交付回执缺失",
                    })
                    interrupted.append(item)

            self._refresh_summary(batch)
            if interrupted:
                batch["status"] = BATCH_INTERRUPTED
                batch["abnormal"] = True
                self._append_event(
                    batch, "投递中断",
                    f"已交付 {ok_count} 条，{len(interrupted)} 条回执中断，可恢复交接",
                )
                message = f"终审受理完成：已交付 {ok_count} 条，{len(interrupted)} 条回执中断待恢复"
            else:
                batch["status"] = BATCH_DELIVERED
                batch["abnormal"] = False
                batch["pending"] = False
                self._append_event(batch, "批次交付", f"全部 {ok_count} 条子项交付成功")
                message = f"终审完成，{ok_count} 条准入子项已交付意图预测"
            batch["更新时间"] = _now()
            return batch, message

    def _mark_delivered(
        self, batch: dict[str, Any], item: dict[str, Any], source: dict[str, Any] | None,
    ) -> None:
        snapshot = {
            "批次编号": batch["批次编号"],
            "批次id": batch["id"],
            "子项编号": item["子项编号"],
            "子项id": item["子项id"],
            "原文": item["原文"],
            "真实标签": item["真实标签"],
            "来源模块": item["来源模块"],
            "来源行id": item["来源行id"],
            "来源身份": item["来源身份"],
            "来源登记编号": item["来源登记编号"],
            "交付时间": _now(),
        }
        item["准入快照"] = snapshot
        item["子项状态"] = ITEM_DELIVERED
        item["失效原因"] = ""
        item["回执"] = {
            "交付状态": "成功", "时间": snapshot["交付时间"],
            "说明": "已交付意图预测训练语料",
        }
        item["来历"].append({
            "时间": snapshot["交付时间"], "环节": "交付成功",
            "来源状态": source.get("status", "") if source else "",
            "标签": item["真实标签"],
            "说明": f"随批次 {batch['批次编号']} 实质公开给意图预测",
        })
        batch.setdefault("receipts", []).append({
            "子项id": item["子项id"],
            "子项编号": item["子项编号"],
            "交付状态": "成功",
            "时间": snapshot["交付时间"],
        })

    # ------------------------------------------------------------------
    # 3) 恢复交接：保留完成项回执，复核未交付项（含 L2 撤回后的人工复核判断）
    # ------------------------------------------------------------------
    def resume_delivery(self, batch_id: int) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            batch = store.find(self.MODULE, batch_id)
            if batch is None:
                return None, f"准入批次 {batch_id} 不存在"
            if batch["status"] != BATCH_INTERRUPTED:
                return None, f"批次当前为{batch['status']}，没有可恢复的交接"

            self._append_event(batch, "恢复交接", "恢复批次交接，已完成项保留原回执，只复核未交付子项")
            resumed = 0
            blocked: list[str] = []
            for item in batch["items"]:
                if item["子项状态"] != ITEM_INTERRUPTED:
                    continue
                source = self._snapshot_source(item)
                eligible, reason = self._eligible(source)
                if not eligible:
                    item["子项状态"] = ITEM_INVALID
                    item["失效原因"] = reason
                    item["来历"].append({
                        "时间": _now(), "环节": "恢复复核",
                        "来源状态": source.get("status", "") if source else "已删除",
                        "标签": item.get("真实标签", ""),
                        "说明": reason,
                    })
                    # 终审已受理但尚未交付时 L2 在单条办理入口撤回：原问题仍需转人工
                    item["需转人工"] = True
                    item["转人工原因"] = f"L2 撤回来源（{reason}），该咨询不能自动消费此标注，转人工复核"
                    blocked.append(item["子项编号"])
                    self._append_event(batch, "撤回转人工", f"{item['子项编号']}：{reason}，转人工")
                    continue

                current_label = source.get("标注类别") or source.get("人工判定") or ""
                if current_label != item.get("真实标签"):
                    item["来历"].append({
                        "时间": _now(), "环节": "恢复时改判核验",
                        "来源状态": source.get("status", ""),
                        "标签": current_label,
                        "说明": f"来源标签已改判为「{current_label}」，按原终审选中标签交付并留痕",
                    })
                    self._append_event(
                        batch, "来源改判",
                        f"{item['子项编号']} 恢复时发现来源改判：{item.get('真实标签')} → {current_label}",
                    )
                self._mark_delivered(batch, item, source)
                resumed += 1

            self._refresh_summary(batch)
            still_pending = [
                it["子项编号"] for it in batch["items"]
                if it["子项状态"] == ITEM_INTERRUPTED
            ]
            if still_pending:
                message = f"恢复交接：补交付 {resumed} 条，仍有 {len(still_pending)} 条中断"
            elif any(it["子项状态"] == ITEM_INVALID for it in batch["items"]):
                batch["status"] = BATCH_DELIVERED
                batch["abnormal"] = False
                batch["pending"] = False
                message = (
                    f"恢复交接完成：补交付 {resumed} 条，{len(blocked)} 条因撤回/草稿失效已转人工，"
                    "批次按实际交付收口"
                )
                self._append_event(batch, "批次交付", "恢复后按实际交付成功的子项收口")
            else:
                batch["status"] = BATCH_DELIVERED
                batch["abnormal"] = False
                batch["pending"] = False
                message = f"恢复交接完成：补交付 {resumed} 条，批次全部交付"
            batch["更新时间"] = _now()
            return batch, message

    # ------------------------------------------------------------------
    # 4) 意图预测侧消费：只取实际交付成功的准入快照
    # ------------------------------------------------------------------
    def effective_corpus(self) -> list[dict[str, Any]]:
        """返回当前实际生效（已交付）的训练语料快照。"""
        corpus: list[dict[str, Any]] = []
        for batch in store.rows(self.MODULE):
            for item in batch.get("items", []):
                if item.get("子项状态") != ITEM_DELIVERED:
                    continue
                snapshot = item.get("准入快照")
                if snapshot:
                    corpus.append(snapshot)
        return corpus

    def explain_reference(self, text: str) -> dict[str, Any] | None:
        """向当前咨询说明预测引用到了哪条准入清单实质公开的子项。"""
        text = (text or "").strip()
        if not text:
            return None
        for snapshot in self.effective_corpus():
            if str(snapshot.get("原文", "")).strip() == text:
                return {
                    "命中原文": snapshot["原文"],
                    "真实标签": snapshot["真实标签"],
                    "来源身份": snapshot["来源身份"],
                    "来源登记编号": snapshot["来源登记编号"],
                    "批次编号": snapshot["批次编号"],
                    "子项编号": snapshot["子项编号"],
                    "交付时间": snapshot["交付时间"],
                    "准入子项id": snapshot["子项id"],
                }
        return None

    def trace_item(self, batch_id: int, item_id: int) -> dict[str, Any] | None:
        """从意图预测命中的原话详情关联回准入清单实质公开的子项。"""
        batch = store.find(self.MODULE, batch_id)
        if batch is None:
            return None
        item = next(
            (it for it in batch.get("items", []) if int(it.get("子项id", 0)) == int(item_id)),
            None,
        )
        if item is None or item.get("子项状态") != ITEM_DELIVERED:
            return None
        return {
            "批次编号": batch["批次编号"],
            "批次状态": batch["status"],
            "子项编号": item["子项编号"],
            "原文": item["原文"],
            "真实标签": item["真实标签"],
            "来源身份": item["来源身份"],
            "来源模块": item["来源模块"],
            "来源行id": item["来源行id"],
            "准入快照": item.get("准入快照"),
            "回执": item.get("回执"),
            "来历": item.get("来历", []),
        }

    def domain_snapshot(self) -> dict[str, Any]:
        rows = store.rows(self.MODULE)
        items = [it for batch in rows for it in batch.get("items", [])]
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": "批次准入清单状态记录",
            "count": len(rows),
            "by_status": {
                status: sum(1 for row in rows if row.get("status") == status)
                for status in self.STATUS_ORDER
            },
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
            "delivered_items": sum(1 for it in items if it.get("子项状态") == ITEM_DELIVERED),
        }
