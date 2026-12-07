# -*- coding: utf-8 -*-
"""诊断规则参与故障分类的端到端回归测试。

覆盖任务场景：
- 只有已确认且条件可解析的规则参加诊断；草稿/撤回/坏条件被排除并记录原因；
- 两条等权相反规则同时命中时，预测置信度恰为 0.5 并派发人工研判；
- 规则在诊断后被撤回，已冻结预测仍可用同一批规则复算出相同故障/分数/命中；
- 待领取预测可按当前规则重新计算，得到只命中轴承规则的高置信结果并直接办理；
- 撤回之后新发起的同症状诊断，规则依据只列轴承规则；
- 已发出预测的得分与命中规则不会被撤回悄悄替换。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture
def isolated_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """把全局内存仓库切换到临时 sqlite，保证测试可重复、不污染默认运行库。"""
    db_path = tmp_path / "diagnosis-test.sqlite3"
    monkeypatch.setenv("WORKBENCH_DB", str(db_path))

    from app.store import Store
    import app.store as store_module
    from app.services import base as base_module
    from app.services import prediction as prediction_module

    fresh = Store()
    monkeypatch.setattr(store_module, "store", fresh)
    monkeypatch.setattr(base_module, "store", fresh)
    monkeypatch.setattr(prediction_module, "store", fresh)
    return fresh


@pytest.fixture
def services(isolated_store):
    from app.services import SERVICES

    return SERVICES


def _make_confirmed_rule(rule_service, no: str, condition: str, fault: str, weight: str | int) -> dict:
    entry, missing = rule_service.create_entry(
        {
            "规则编号": no,
            "规则条件": condition,
            "故障类型": fault,
            "规则权重": str(weight),
            "负责人": "测试算法员",
        }
    )
    assert entry is not None and not missing, (entry, missing)
    updated, message = rule_service.run_action(entry["id"], "规则确认")
    assert updated is not None, message
    assert updated["status"] == "已确认"
    return rule_service.get_entry(entry["id"])


SYMPTOM = "设备运行中出现振动异常，同时绝缘现象明显"


class TestConditionParser:
    def test_plain_keyword_and_forms(self):
        from app.diagnosis import parse_condition, evaluate_condition

        for text in ["振动异常", "出现振动异常", "包含(振动异常)", "包含：绝缘", "contains(绝缘)"]:
            ast = parse_condition(text)
            assert evaluate_condition(ast, SYMPTOM)[0] is True, text

    def test_and_or_not(self):
        from app.diagnosis import parse_condition, evaluate_condition

        ast = parse_condition("振动异常 且 绝缘")
        assert evaluate_condition(ast, SYMPTOM)[0] is True
        assert evaluate_condition(ast, "只有振动异常")[0] is False

        ast = parse_condition("不存在的词 或 绝缘")
        assert evaluate_condition(ast, SYMPTOM)[0] is True

        ast = parse_condition("不包含(绝缘)")
        assert evaluate_condition(ast, SYMPTOM)[0] is False
        assert evaluate_condition(ast, "只有振动异常")[0] is True

    @pytest.mark.parametrize(
        "bad",
        [
            "",
            "   ",
            "包含(振动异常",
            "包含()",
            "振动异常且",
            "且 绝缘",
            "(振动异常 绝缘",
            "包含( )",
        ],
    )
    def test_unparseable_conditions_raise(self, bad):
        from app.diagnosis import ConditionParseError, parse_condition

        with pytest.raises(ConditionParseError):
            parse_condition(bad)

    def test_inspect_never_raises(self):
        from app.diagnosis import inspect_condition

        ok = inspect_condition("振动异常")
        assert ok["valid"] is True and ok["keywords"] == ["振动异常"]
        bad = inspect_condition("包含(")
        assert bad["valid"] is False and bad["error"]


class TestDiagnosisScenario:
    def test_equal_opposing_rules_tie_at_half_and_review(self, services):
        rule = services["rule"]
        prediction = services["prediction"]
        review = services["review"]

        bearing = _make_confirmed_rule(rule, "RULE-TEST-BEAR", "振动异常", "轴承故障", 1)
        electrical = _make_confirmed_rule(rule, "RULE-TEST-ELEC", "绝缘", "电气故障", 1)
        broken = _make_confirmed_rule(rule, "RULE-TEST-BROKEN", "包含(振动异常", "轴承故障", 1)
        draft, _ = rule.create_entry(
            {"规则编号": "RULE-TEST-DRAFT", "规则条件": "振动异常", "故障类型": "轴承故障", "规则权重": "9"}
        )

        # 两笔相同症状的诊断都在撤回前发起，冻结同一批规则。
        p1, missing = prediction.create_diagnosis({"设备编号": "DEV-TEST-1", "故障描述": SYMPTOM})
        assert not missing
        p2, missing = prediction.create_diagnosis({"设备编号": "DEV-TEST-1", "故障描述": SYMPTOM})
        assert not missing

        d1 = p1["diagnosis"]
        assert d1["confidence"] == pytest.approx(0.5, abs=1e-9)
        assert d1["needs_review"] is True
        assert d1["top_fault"] == "轴承故障"  # 同分时按批次/词表顺序稳定取轴承
        hit_nos = {h["规则编号"] for h in d1["hit_rules"]}
        assert hit_nos == {"RULE-TEST-BEAR", "RULE-TEST-ELEC"}
        weights = {h["规则编号"]: h["weight"] for h in d1["rule_evidence"]}
        assert weights["RULE-TEST-BEAR"] == 1.0 and weights["RULE-TEST-ELEC"] == 1.0

        # 坏条件、草稿规则不进计算批次，只在排除清单里说明原因。
        batch_ids = {b["rule_id"] for b in d1["batch"]}
        assert broken["id"] not in batch_ids
        assert draft["id"] not in batch_ids
        excluded_nos = {x["规则编号"]: x["reason"] for x in d1["excluded_rules"]}
        assert "RULE-TEST-BROKEN" in excluded_nos and "无法解析" in excluded_nos["RULE-TEST-BROKEN"]
        assert "RULE-TEST-DRAFT" in excluded_nos and "草稿" in excluded_nos["RULE-TEST-DRAFT"]

        # 恰在领取前撤回电气规则。
        withdrawn, msg = rule.run_action(electrical["id"], "撤回记录")
        assert withdrawn["status"] == "已撤回"
        assert "撤回" in msg

        # 分支一：直接领取尚未发出的结果 -> 仍按冻结的同一批规则得到 0.5 -> 人工研判。
        claimed, message = prediction.claim(p1["id"])
        assert claimed["issued"] is True
        assert claimed["status"] == "待确认"
        assert claimed["review_no"]
        assert claimed["diagnosis"]["confidence"] == pytest.approx(0.5, abs=1e-9)
        assert {h["规则编号"] for h in claimed["diagnosis"]["hit_rules"]} == {
            "RULE-TEST-BEAR",
            "RULE-TEST-ELEC",
        }
        # 快照里电气规则保留的是发起时的已确认状态与权重。
        snap_elec = next(b for b in claimed["diagnosis"]["batch"] if b["rule_id"] == electrical["id"])
        assert snap_elec["captured_status"] == "已确认"
        assert snap_elec["weight"] == 1.0

        review_rows, _ = review.list_entries(size=200)
        dispatched = [r for r in review_rows if r.get("原预测项") == p1["预测编号"]]
        assert len(dispatched) == 1
        assert dispatched[0]["status"] == "待确认"
        assert "RULE-TEST-BEAR" in dispatched[0]["研判意见"]
        assert "RULE-TEST-ELEC" in dispatched[0]["研判意见"]

        # 已发出预测可用同一批规则复算，结论逐字段一致。
        _entry, replay_msg, extra = prediction.recompute(p1["id"], "snapshot")
        assert extra["matches"] is True
        assert "一致" in replay_msg
        # 撤回后再次复算，存储的分数与命中规则没有被换掉。
        assert prediction.get_entry(p1["id"])["diagnosis"]["confidence"] == pytest.approx(0.5)

        # 分支二：对另一笔待领取预测按当前规则重新计算 -> 只剩轴承命中 -> 高置信直接办理。
        _rec, recompute_msg, extra2 = prediction.recompute(p2["id"], "current")
        rec_diag = _rec["diagnosis"]
        assert {h["规则编号"] for h in rec_diag["hit_rules"]} == {"RULE-TEST-BEAR"}
        assert rec_diag["confidence"] >= 0.6
        assert rec_diag["needs_review"] is False
        assert "RULE-TEST-ELEC" not in {h["规则编号"] for h in rec_diag["rule_evidence"] if h["matched"]}

        claimed2, msg2 = prediction.claim(p2["id"])
        assert claimed2["status"] == "已确认"
        assert claimed2["review_no"] is None
        assert "直接办理" in msg2
        # 已发出后再用快照复算仍与领取时一致，且 current 重算被拒绝改写。
        _e3, _m3, extra3 = prediction.recompute(p2["id"], "snapshot")
        assert extra3["matches"] is True
        _e4, _m4, extra4 = prediction.recompute(p2["id"], "current")
        assert extra4["mutated"] is False
        assert prediction.get_entry(p2["id"])["diagnosis"]["confidence"] == rec_diag["confidence"]

        # 另提一笔相同症状的新诊断：规则依据只列轴承规则。
        p3, missing3 = prediction.create_diagnosis({"设备编号": "DEV-TEST-1", "故障描述": SYMPTOM})
        assert not missing3
        d3 = p3["diagnosis"]
        assert [h["规则编号"] for h in d3["hit_rules"]] == ["RULE-TEST-BEAR"]
        current_batch = {b["rule_id"] for b in d3["batch"]}
        assert electrical["id"] not in current_batch
        assert bearing["id"] in current_batch

    def test_claim_is_idempotent(self, services):
        prediction = services["prediction"]
        rule = services["rule"]
        rule_svc = rule
        bear = _make_confirmed_rule(rule_svc, "RULE-IDEM-BEAR", "振动异常", "轴承故障", 1)
        p, _ = prediction.create_diagnosis({"设备编号": "DEV-IDEM", "故障描述": "振动异常"})
        first, msg1 = prediction.claim(p["id"])
        second, msg2 = prediction.claim(p["id"])
        assert first["review_no"] is not None or first["status"] == "已确认"
        assert second["id"] == first["id"]
        assert "已发出" in msg2
        # 两次领取只生成一条研判单（若进入研判）。
        review = services["review"]
        rows, _ = review.list_entries(size=200)
        assert sum(1 for r in rows if r.get("原预测项") == p["预测编号"]) <= 1

    def test_missing_symptom_rejected(self, services):
        prediction = services["prediction"]
        entry, missing = prediction.create_diagnosis({"设备编号": "DEV-X"})
        assert entry is None and "故障描述" in missing

    def test_custom_action_aliases(self, services):
        rule = services["rule"]
        prediction = services["prediction"]
        bear = _make_confirmed_rule(rule, "RULE-ACT-BEAR", "振动异常", "轴承故障", "0.5")
        registered, missing = prediction.create_entry(
            {
                "预测编号": "PRED-ACTION-1",
                "设备编号": "DEV-ACT",
                "预测故障": "待诊断",
                "故障描述": "振动异常",
                "置信度值": "",
            }
        )
        assert registered is not None and not missing
        started, msg = prediction.run_action(registered["id"], "发起诊断")
        assert started["status"] == "待领取" and started["diagnosis"]["hit_rules"]
        claimed, msg = prediction.run_action(registered["id"], "领取结果")
        assert claimed["issued"] is True
        assert bear["id"] in {b["rule_id"] for b in claimed["diagnosis"]["batch"]}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
