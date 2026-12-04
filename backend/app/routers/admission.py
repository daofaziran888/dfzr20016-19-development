"""批次准入清单专用接口。

通用查询/动作仍走 /api/admission_batch 资源路由，
本路由只承载清单特有的批量登记、终审投递、恢复交接和语料追溯逻辑。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services.admission_batch import AdmissionBatchService

router = APIRouter(prefix="/api/admission", tags=["批次准入清单"])


class Selection(BaseModel):
    来源模块: str
    来源行id: int


class RegisterPayload(BaseModel):
    批次名称: str
    负责人: str
    selections: list[Selection] = Field(min_length=1)
    来源说明: str = ""
    备注说明: str = ""
    batch_id: int | None = None


class FinalReviewPayload(BaseModel):
    # 模拟投给模型的回执：留空表示全部交付成功；给出时只有这些子项拿到回执
    delivered_item_ids: list[int] | None = None


class ExplainPayload(BaseModel):
    text: str


def _service() -> AdmissionBatchService:
    return AdmissionBatchService()


@router.post("/batches", response_model=ActionResult)
def register_batch(payload: RegisterPayload) -> ActionResult:
    """登记管理员本次明确选中的来源行，生成或追加草稿批次。"""
    svc = _service()
    selections = [sel.model_dump() for sel in payload.selections]
    batch, message = svc.register_selections(
        payload.批次名称,
        payload.负责人,
        selections,
        source_note=payload.来源说明,
        remark=payload.备注说明,
        batch_id=payload.batch_id,
    )
    return ActionResult(ok=batch is not None, message=message, entry=batch)


@router.post("/batches/{batch_id}/final-review", response_model=ActionResult)
def final_review(batch_id: int, payload: FinalReviewPayload) -> ActionResult:
    """L1 终审受理并向模型投递，回执中断的子项保留可恢复状态。"""
    batch, message = _service().submit_final_review(
        batch_id, delivered_item_ids=payload.delivered_item_ids,
    )
    return ActionResult(ok=batch is not None, message=message, entry=batch)


@router.post("/batches/{batch_id}/resume", response_model=ActionResult)
def resume_delivery(batch_id: int) -> ActionResult:
    """恢复交接：保留完成项回执，复核未交付项；L2 撤回的问题转人工。"""
    batch, message = _service().resume_delivery(batch_id)
    return ActionResult(ok=batch is not None, message=message, entry=batch)


@router.get("/corpus")
def effective_corpus() -> dict[str, Any]:
    """意图预测实际可消费的语料：只含实际交付成功的准入快照。"""
    svc = _service()
    items = svc.effective_corpus()
    return {"total": len(items), "items": items}


@router.post("/explain-reference")
def explain_reference(payload: ExplainPayload) -> dict[str, Any]:
    """向当前咨询说明预测引用到了准入清单的哪个实质公开子项。"""
    reference = _service().explain_reference(payload.text)
    if reference is None:
        raise HTTPException(status_code=404, detail="当前咨询未命中已交付的准入语料")
    return reference


@router.get("/batches/{batch_id}/items/{item_id}")
def trace_item(batch_id: int, item_id: int) -> dict[str, Any]:
    """从意图预测命中的原话详情关联回准入清单实质公开的子项。"""
    detail = _service().trace_item(batch_id, item_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="子项不存在或尚未实质公开（未交付）")
    return detail
