"""批次准入清单领域测试：覆盖选中登记、终审投递中断、L2 撤回、恢复交接与语料追溯。"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


@pytest.fixture(autouse=True)
def isolated_store():
    with tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False) as tf:
        db_path = tf.name
    os.environ["WORKBENCH_DB"] = db_path
    for mod in [k for k in list(sys.modules) if k.startswith("app")]:
        del sys.modules[mod]
    yield
    try:
        os.unlink(db_path)
    except OSError:
        pass


def _seed_row(module: str, **fields):
    from app.store import store
    with store.edit(module):
        rows = store.rows(module)
        nid = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        entry = {"id": nid, "pending": False, "abnormal": False}
        entry.update(fields)
        rows.append(entry)
    return nid


def _confirmed_label(text, label, person, **extra):
    fields = dict(
        原始文本=text, 标注类别=label, 标注人员=person, 标注日期="2026-12-01",
        登记编号=f"LABE-{person}", 负责人=person, 生效版本="v1", 备注说明="",
        status="已确认", pending=False, abnormal=False,
    )
    fields.update(extra)
    return _seed_row("label_tool", **fields)


def _enable_predict_setup():
    """启用相关意图类别并放宽阈值，保证本地 TF-IDF 能给出确定命中。"""
    for idx, name in enumerate(("账户登录", "账户安全"), start=1):
        _seed_row(
            "category", 类别名称=name, 关键词集="登录,验证码,账号,密码,安全",
            优先级=str(idx), 启用状态="已启用", 登记编号=f"CATE-P{idx}",
            负责人="t", 生效版本="v1", 备注说明="",
            status="已确认", pending=False, abnormal=False,
        )
    _seed_row(
        "threshold", 参数名称="min_confidence", 当前阈值="0.02",
        生效时间="2026-12-01", 调整原因="test", 登记编号="TH-P1",
        负责人="t", 生效版本="v1", 备注说明="",
        status="已确认", pending=False, abnormal=False,
    )
    _seed_row(
        "threshold", 参数名称="confidence_margin", 当前阈值="0.001",
        生效时间="2026-12-01", 调整原因="test", 登记编号="TH-P2",
        负责人="t", 生效版本="v1", 备注说明="",
        status="已确认", pending=False, abnormal=False,
    )


@pytest.fixture()
def context():
    """准备两个来源对同文咨询给出不同类别、以及草稿/撤回来源的场景。"""
    same_text = "登录一直收不到验证码怎么办"
    id_a = _confirmed_label(same_text, "账户登录", "标注员L1")
    id_b = _confirmed_label(same_text, "账户安全", "标注员L2")
    id_draft = _confirmed_label("草稿来源的咨询文本", "内容检索", "标注员L3", status="草稿", pending=True)
    id_withdrawn = _confirmed_label("已撤回来源的咨询文本", "支付退款", "标注员L4",
                                    status="已撤回", abnormal=True, pending=False)
    return {
        "text": same_text,
        "l1": ("label_tool", id_a),
        "l2": ("label_tool", id_b),
        "draft": ("label_tool", id_draft),
        "withdrawn": ("label_tool", id_withdrawn),
    }


class TestRegistration:

    def test_only_explicitly_selected_rows_enter_checklist(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        svc = AdmissionBatchService()
        batch, msg = svc.register_selections(
            "12月首批", "管理员甲",
            [{"来源模块": context["l1"][0], "来源行id": context["l1"][1]}],
        )
        assert batch is not None and batch["准入子项数"] == 1
        # 未选中的 L2 同文标注不在清单内
        assert all(it["来源行id"] != context["l2"][1] for it in batch["items"])

    def test_same_text_different_sources_keep_separate_identity(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "同文双来源", "管理员甲",
            [
                {"来源模块": context["l1"][0], "来源行id": context["l1"][1]},
                {"来源模块": context["l2"][0], "来源行id": context["l2"][1]},
            ],
        )
        identities = {it["来源身份"] for it in batch["items"]}
        assert len(identities) == 2
        labels = {it["真实标签"] for it in batch["items"]}
        assert labels == {"账户登录", "账户安全"}

    def test_duplicate_same_source_received_twice_is_recorded(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        svc = AdmissionBatchService()
        sel = [{"来源模块": context["l1"][0], "来源行id": context["l1"][1]}]
        batch, _ = svc.register_selections("重复来源批次", "管理员甲", sel)
        batch2, msg = svc.register_selections(
            "重复来源批次", "管理员甲", sel, batch_id=batch["id"],
        )
        assert batch2 is not None
        assert batch2["准入子项数"] == 1  # 首次登记保留，重复不新增
        kinds = [e["类型"] for e in batch2["events"]]
        assert "重复来源拒收" in kinds

    def test_later_added_rows_need_their_own_confirmation(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "补行确认", "管理员甲",
            [{"来源模块": context["l1"][0], "来源行id": context["l1"][1]}],
        )
        # 终审受理后，文件/工作台补的行不能直接混进同一批次
        svc.submit_final_review(batch["id"])
        again, msg = svc.register_selections(
            "补行确认", "管理员甲",
            [{"来源模块": context["l2"][0], "来源行id": context["l2"][1]}],
            batch_id=batch["id"],
        )
        assert again is None
        assert "草稿批次" in msg

    def test_empty_selection_rejected(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        batch, msg = AdmissionBatchService().register_selections("空批次", "管理员甲", [])
        assert batch is None and "至少选择" in msg


class TestFinalReviewAndDelivery:

    def test_draft_and_withdrawn_sources_never_counted_as_training(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "资格核验", "管理员甲",
            [
                {"来源模块": context["draft"][0], "来源行id": context["draft"][1]},
                {"来源模块": context["withdrawn"][0], "来源行id": context["withdrawn"][1]},
                {"来源模块": context["l1"][0], "来源行id": context["l1"][1]},
            ],
        )
        batch, msg = svc.submit_final_review(batch["id"])
        statuses = {it["子项编号"]: it["子项状态"] for it in batch["items"]}
        invalid = [it for it in batch["items"] if it["子项状态"] == "已失效"]
        assert len(invalid) == 2
        assert {it["失效原因"] for it in invalid}
        corpus = svc.effective_corpus()
        assert len(corpus) == 1
        assert corpus[0]["真实标签"] == "账户登录"

    def test_interrupted_receipt_keeps_completed_receipts_and_resumable(self, isolated_store, context):
        from app.services.admission_batch import (
            AdmissionBatchService, ITEM_DELIVERED, ITEM_INTERRUPTED,
            BATCH_INTERRUPTED, BATCH_DELIVERED,
        )
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "回执中断", "管理员甲",
            [
                {"来源模块": context["l1"][0], "来源行id": context["l1"][1]},
                {"来源模块": context["l2"][0], "来源行id": context["l2"][1]},
            ],
        )
        item_ids = [it["子项id"] for it in batch["items"]]
        # 第一个子项交付成功，第二个回执中断
        batch, msg = svc.submit_final_review(batch["id"], delivered_item_ids=[item_ids[0]])
        assert batch["status"] == BATCH_INTERRUPTED
        first = next(it for it in batch["items"] if it["子项id"] == item_ids[0])
        second = next(it for it in batch["items"] if it["子项id"] == item_ids[1])
        assert first["子项状态"] == ITEM_DELIVERED and first["回执"]["交付状态"] == "成功"
        assert second["子项状态"] == ITEM_INTERRUPTED
        assert len(batch["receipts"]) == 1

        # 恢复交接：完成项回执保留，中断项补交付
        resumed, rmsg = svc.resume_delivery(batch["id"])
        assert resumed["status"] == BATCH_DELIVERED
        assert resumed["已交付数"] == 2
        assert len(resumed["receipts"]) == 2  # 原回执不丢，新回执追加
        first_again = next(it for it in resumed["items"] if it["子项id"] == item_ids[0])
        assert first_again["回执"]["时间"] == first["回执"]["时间"]
        assert "恢复交接" in [e["类型"] for e in resumed["events"]]

    def test_l2_withdraw_after_acceptance_routes_to_manual_on_resume(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        from app.store import store
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "L2撤回", "管理员甲",
            [
                {"来源模块": context["l1"][0], "来源行id": context["l1"][1]},
                {"来源模块": context["l2"][0], "来源行id": context["l2"][1]},
            ],
        )
        item_ids = [it["子项id"] for it in batch["items"]]
        # L1 终审受理，L2 那条的投递回执中断
        batch, _ = svc.submit_final_review(batch["id"], delivered_item_ids=[item_ids[0]])
        # L2 在单条办理入口撤回
        with store.edit("label_tool"):
            source = store.find("label_tool", context["l2"][1])
            source["status"] = "已撤回"
            source["abnormal"] = True
        resumed, msg = svc.resume_delivery(batch["id"])
        l2_item = next(it for it in resumed["items"] if it["来源行id"] == context["l2"][1])
        assert l2_item["子项状态"] == "已失效"
        assert l2_item.get("需转人工") is True
        assert "撤回" in l2_item["转人工原因"]
        # 本轮只能消费实际交付成功的 L1 标注
        corpus = svc.effective_corpus()
        assert {c["来源行id"] for c in corpus} == {context["l1"][1]}

    def test_rejudged_source_keeps_traceable_history(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        from app.store import store
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "改判留痕", "管理员甲",
            [{"来源模块": context["l1"][0], "来源行id": context["l1"][1]}],
        )
        item_id = batch["items"][0]["子项id"]
        # 终审受理但回执先中断，随后来源被改判
        batch, _ = svc.submit_final_review(batch["id"], delivered_item_ids=[])
        with store.edit("label_tool"):
            store.find("label_tool", context["l1"][1])["标注类别"] = "账户安全"
        resumed, _ = svc.resume_delivery(batch["id"])
        item = next(it for it in resumed["items"] if it["子项id"] == item_id)
        stages = [h["环节"] for h in item["来历"]]
        assert "恢复时改判核验" in stages
        # 交付快照保留终审当时选中的标签，改判来历可查
        assert item["准入快照"]["真实标签"] == "账户登录"
        assert any("改判" in h["说明"] for h in item["来历"])

    def test_completion_and_withdraw_together_old_round_keeps_provenance(self, isolated_store, context):
        """终审完成与撤回同时发生：旧预测可查样本出处，本轮只消费实际交付成功项。"""
        from app.services.admission_batch import AdmissionBatchService
        from app.services.intent_predict import IntentPredictService
        from app.store import store
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "完成与撤回并发", "管理员甲",
            [
                {"来源模块": context["l1"][0], "来源行id": context["l1"][1]},
                {"来源模块": context["l2"][0], "来源行id": context["l2"][1]},
            ],
        )
        item_ids = [it["子项id"] for it in batch["items"]]
        batch, _ = svc.submit_final_review(batch["id"], delivered_item_ids=[item_ids[0]])
        # 恢复前 L2 撤回；恢复后批次收口，L1 已交付
        with store.edit("label_tool"):
            store.find("label_tool", context["l2"][1])["status"] = "已撤回"
        resumed, _ = svc.resume_delivery(batch["id"])

        # 上一轮基于 L1 已交付样本产生的预测仍能查到样本出处
        _enable_predict_setup()
        predictor = IntentPredictService()
        reference = svc.explain_reference(context["text"])
        assert reference is not None
        assert reference["批次编号"] == resumed["批次编号"]
        assert reference["来源登记编号"] == "LABE-标注员L1"

        # 本轮语料只有实际交付成功的 L1，L2 撤回项不在其中
        corpus_ids = {c["来源行id"] for c in svc.effective_corpus()}
        assert corpus_ids == {context["l1"][1]}
        result = predictor.predict_intent(context["text"])
        assert result["准入引用"] is not None
        assert result["准入引用"]["准入子项id"] == item_ids[0]


class TestTraceability:

    def test_predict_explains_what_admission_item_is_referenced(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        from app.services.intent_predict import IntentPredictService
        _enable_predict_setup()
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "引用说明", "管理员甲",
            [{"来源模块": context["l1"][0], "来源行id": context["l1"][1]}],
        )
        svc.submit_final_review(batch["id"])
        result = IntentPredictService().predict_intent(context["text"])
        ref = result["准入引用"]
        assert ref is not None
        assert ref["原文"] == context["text"]
        assert ref["真实标签"] == "账户登录"
        assert ref["批次编号"] == batch["批次编号"]
        assert ref["来源身份"].startswith("标注员L1/")

    def test_hit_detail_links_to_public_admission_item(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "子项追溯", "管理员甲",
            [{"来源模块": context["l1"][0], "来源行id": context["l1"][1]}],
        )
        item_id = batch["items"][0]["子项id"]
        # 未交付时关联不到实质公开子项
        assert svc.trace_item(batch["id"], item_id) is None
        svc.submit_final_review(batch["id"])
        detail = svc.trace_item(batch["id"], item_id)
        assert detail is not None
        assert detail["准入快照"]["批次编号"] == batch["批次编号"]
        assert detail["回执"]["交付状态"] == "成功"
        assert len(detail["来历"]) >= 2

    def test_unpublished_text_has_no_reference(self, isolated_store, context):
        from app.services.admission_batch import AdmissionBatchService
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "未公开", "管理员甲",
            [{"来源模块": context["l1"][0], "来源行id": context["l1"][1]}],
        )
        # 只登记不终审：语料为空，解释不到引用
        assert svc.effective_corpus() == []
        assert svc.explain_reference(context["text"]) is None
        assert batch["已交付数"] == 0

    def test_human_review_source_supported(self, isolated_store):
        from app.services.admission_batch import AdmissionBatchService
        rid = _seed_row(
            "human_review", 原预测分类="播放体验", 人工判定="内容检索",
            修正原因="搜索结果与关键词不匹配", 复核人="复核员Z",
            登记编号="HUMA-Z1", 负责人="复核员Z", 生效版本="v1", 备注说明="",
            status="已确认", pending=False, abnormal=False,
        )
        svc = AdmissionBatchService()
        batch, _ = svc.register_selections(
            "复核来源", "管理员甲",
            [{"来源模块": "human_review", "来源行id": rid}],
        )
        batch, _ = svc.submit_final_review(batch["id"])
        corpus = svc.effective_corpus()
        assert len(corpus) == 1
        assert corpus[0]["原文"] == "搜索结果与关键词不匹配"
        assert corpus[0]["真实标签"] == "内容检索"
