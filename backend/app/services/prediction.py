"""诊断预测领域服务：在通用登记/状态流转之上实现“规则参与分类”闭环。

生命周期：

1. ``create_diagnosis`` / ``start_from_record``：运维员发起诊断，引擎用
   当时「已确认且条件可解析」的规则批次计算，生成一笔 ``待领取`` 的预测，
   完整冻结故障、分数、模型词表依据、规则命中依据与规则批次快照；
2. ``claim``：运维员领取还没发出的结果。领取时用冻结批次复算一遍，再按
   这笔实际置信度决定派给人工研判（生成研判记录）或直接办理；
3. ``recompute``：待领取预测可按“当前规则”重新计算（例如撤回了某条规则后）；
   已发出的预测只允许用冻结的同一批规则复算，绝不改写已发出的分数与命中规则。
"""
from __future__ import annotations

from datetime import datetime, date
from typing import Any

from app.diagnosis import (
    REVIEW_CONFIDENCE_THRESHOLD,
    diagnose,
    dispatch_decision,
    replay_result,
)
from app.services.base import BaseModuleService
from app.store import store

STATUS_PENDING_CLAIM = "待领取"

SYMPTOM_ALIASES = ["故障描述", "症状", "诊断描述", "描述", "symptom", "description"]
DEVICE_ALIASES = ["设备编号", "设备", "device_id", "device"]
OWNER_ALIASES = ["负责人", "owner", "operator"]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _pick(values: dict[str, Any], aliases: list[str]) -> str:
    for key in aliases:
        value = values.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _next_code(rows: list[dict[str, Any]], field: str, prefix: str, width: int = 4) -> str:
    max_suffix = 0
    for row in rows:
        raw = str(row.get(field) or "")
        digits = "".join(ch for ch in raw if ch.isdigit())
        if digits:
            max_suffix = max(max_suffix, int(digits[-width:] if len(digits) >= width else digits))
    return f"{prefix}-{max_suffix + 1:0{width}d}"


def hit_summary(result: dict[str, Any]) -> list[dict[str, Any]]:
    """把命中规则压缩成顶层便捷字段，便于各种调用方直接读取。"""
    return [
        {
            "rule_id": item.get("rule_id"),
            "规则编号": item.get("规则编号", ""),
            "规则条件": item.get("规则条件", ""),
            "故障类型": item.get("故障类型", ""),
            "权重": item.get("weight", 0.0),
            "贡献分": item.get("contribution", 0.0),
            "命中词": item.get("matched_terms", []),
        }
        for item in result.get("hit_rules", [])
    ]


class PredictionService(BaseModuleService):
    MODULE = "prediction"
    ENTITY = "预测"
    OPERATION_TERM = "预测确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["预测编号", "设备编号", "预测故障", "置信度值", "故障描述", "负责人", "附注"]
    REQUIRED_FIELDS = ["预测编号", "设备编号", "预测故障"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"预测确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    #: 通用动作接口上的诊断闭环动作别名，方便前端/脚本沿用统一动作入口。
    CUSTOM_ACTIONS = {
        "发起诊断": "start",
        "开始诊断": "start",
        "执行诊断": "start",
        "诊断计算": "start",
        "领取结果": "claim",
        "领取": "claim",
        "确认领取": "claim",
        "提交结果": "claim",
        "重新计算": "recompute_current",
        "重算": "recompute_current",
        "按当前规则重算": "recompute_current",
        "复算": "recompute_snapshot",
        "重新复算": "recompute_snapshot",
        "用冻结批次复算": "recompute_snapshot",
    }

    # ------------------------------------------------------------------ 发起

    def create_diagnosis(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """发起一笔新诊断：创建待领取预测并完成首次推断（冻结规则批次）。"""
        symptom = _pick(values, SYMPTOM_ALIASES)
        device = _pick(values, DEVICE_ALIASES)
        missing = [name for name, value in (("设备编号", device), ("故障描述", symptom)) if not value]
        if missing:
            return None, missing

        owner = _pick(values, OWNER_ALIASES) or "运维员"
        remark = str(values.get("附注") or values.get("remark") or "").strip()
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            pred_no = str(values.get("预测编号") or "").strip() or _next_code(rows, "预测编号", "PRED")
            rule_rows = store.rows("rule")
            result = diagnose(symptom, rule_rows)
            entry: dict[str, Any] = {
                "id": entry_id,
                "status": STATUS_PENDING_CLAIM,
                "pending": True,
                "abnormal": True,
                "预测编号": pred_no,
                "设备编号": device,
                "故障描述": symptom,
                "预测故障": result["top_fault"],
                "置信度值": result["confidence"],
                "置信度": result["confidence"],
                "命中规则": hit_summary(result),
                "负责人": owner,
                "附注": remark or f"诊断已计算：{result['top_fault']}，置信度 {result['confidence']:.2f}，结果待领取",
                "diagnosis": result,
                "issued": False,
                "claim_status": STATUS_PENDING_CLAIM,
                "review_id": None,
                "review_no": None,
                "dispatch": None,
                "diagnosis_history": [],
                "created_at": _now(),
                "updated_at": _now(),
            }
            rows.append(entry)

        # 审计与派单都是跨模块写入，放在预测事务提交之后，避免嵌套写事务。
        self._write_audit(entry, result)
        return entry, []

    def start_from_record(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """对一条已登记的预测记录（带故障描述）执行诊断计算。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        symptom = str(entry.get("故障描述") or "").strip()
        if not symptom:
            return None, "该预测记录缺少「故障描述」，无法发起诊断"
        with store.edit(self.MODULE):
            rule_rows = store.rows("rule")
            result = diagnose(symptom, rule_rows)
            current = store.find(self.MODULE, entry_id)
            current["故障描述"] = symptom
            current["diagnosis"] = result
            current["status"] = STATUS_PENDING_CLAIM
            current["pending"] = True
            current["abnormal"] = True
            current["issued"] = False
            current["claim_status"] = STATUS_PENDING_CLAIM
            current["预测故障"] = result["top_fault"]
            current["置信度值"] = result["confidence"]
            current["置信度"] = result["confidence"]
            current["命中规则"] = hit_summary(result)
            current["updated_at"] = _now()
        refreshed = store.find(self.MODULE, entry_id)
        return refreshed, (
            f"诊断计算完成：{result['top_fault']}，置信度 {result['confidence']:.2f}，"
            f"命中 {len(result['hit_rules'])} 条规则，请领取结果"
        )

    # ------------------------------------------------------------------ 领取

    def claim(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """领取（发出）一笔待领取预测，并按实际置信度决定是否派给研判工程师。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("issued"):
            return entry, f"预测 {entry.get('预测编号')} 已发出，结果已冻结，可通过复算核对"
        diag = entry.get("diagnosis")
        if not isinstance(diag, dict):
            return None, "该预测还没有诊断结果，请先发起诊断"

        # 领取前用冻结批次重算一次：同一笔预测必须能用同一批规则重现。
        _replayed, matches, _diff = replay_result(diag)
        diag["replay_check"] = {
            "matches": matches,
            "checked_at": _now(),
            "replayed_confidence": _replayed["confidence"],
        }
        threshold = float(diag.get("review_threshold", REVIEW_CONFIDENCE_THRESHOLD))
        decision = dispatch_decision(float(diag.get("confidence", 0.0)), threshold)

        review = None
        if decision["needs_review"]:
            try:
                review = self._dispatch_review(entry, diag)
            except Exception as exc:  # 派单失败不应吞掉预测结果
                decision["dispatch_error"] = str(exc)

        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            current["diagnosis"] = diag
            current["预测故障"] = diag["top_fault"]
            current["置信度值"] = diag["confidence"]
            current["置信度"] = diag["confidence"]
            current["命中规则"] = hit_summary(diag)
            current["status"] = "待确认" if decision["needs_review"] else "已确认"
            current["pending"] = bool(decision["needs_review"])
            current["abnormal"] = True
            current["issued"] = True
            current["claim_status"] = "已领取"
            current["claimed_at"] = _now()
            current["updated_at"] = _now()
            if review is not None:
                current["review_id"] = review.get("id")
                current["review_no"] = review.get("研判编号")
                current["dispatch"] = {
                    "to": "review",
                    "review_id": review.get("id"),
                    "review_no": review.get("研判编号"),
                    "reason": decision["reason"],
                }
            else:
                current["review_id"] = None
                current["review_no"] = None
                current["dispatch"] = {"to": "direct", "reason": decision["reason"]}

        refreshed = store.find(self.MODULE, entry_id)
        confidence_text = f"{float(diag['confidence']):.2f}"
        if decision["needs_review"]:
            target = f"研判单 {review.get('研判编号')}" if review else "人工研判队列（派单失败）"
            message = (
                f"已领取 {refreshed['预测编号']}：{diag['top_fault']}，实际置信度 {confidence_text} "
                f"低于阈值 {threshold:.2f}，已派给研判工程师（{target}）"
            )
        else:
            message = (
                f"已领取 {refreshed['预测编号']}：{diag['top_fault']}，实际置信度 {confidence_text} "
                f"达到阈值 {threshold:.2f}，可直接办理"
            )
        return refreshed, message

    def _dispatch_review(self, entry: dict[str, Any], diag: dict[str, Any]) -> dict[str, Any] | None:
        """在人工研判模块生成一条派单记录并提交到待确认。"""
        from app.services import SERVICES

        review_service = SERVICES["review"]
        review_rows = store.rows("review")
        review_no = _next_code(review_rows, "研判编号", "REVI")
        model_parts = [
            f"{item['fault']} 命中词 {'/'.join(item['matched_keywords'])}（模型分 {item['score']}）"
            for item in diag.get("model_evidence", [])
        ] or ["模型词表未命中特征词"]
        rule_parts = [
            f"{item['规则编号']}→{item['故障类型']}（权重 {item['weight']}，命中词 {'/'.join(item['matched_terms']) or '—'}）"
            for item in diag.get("hit_rules", [])
        ] or ["无诊断规则命中"]
        opinion = (
            f"预测 {entry.get('预测编号')}｜设备 {entry.get('设备编号')}｜故障描述：{diag.get('symptom', entry.get('故障描述', ''))}\n"
            f"模型结论：{diag.get('top_fault')}，实际置信度 {float(diag.get('confidence', 0)):.4f}，"
            f"低于阈值 {diag.get('review_threshold', REVIEW_CONFIDENCE_THRESHOLD)}，需人工研判。\n"
            f"模型词表依据：{'；'.join(model_parts)}。\n"
            f"诊断规则依据：{'；'.join(rule_parts)}。"
        )
        review, missing = review_service.create_entry(
            {
                "研判编号": review_no,
                "原预测项": str(entry.get("预测编号", "")),
                "研判意见": opinion,
                "最终结论": "",
                "负责人": str(entry.get("负责人") or "研判工程师"),
                "附注": f"诊断预测自动派单 prediction_id={entry.get('id')}",
            }
        )
        if review is None or missing:
            return None
        submitted, _message = review_service.run_action(int(review["id"]), "提交确认")
        return submitted or review

    def _write_audit(self, entry: dict[str, Any], result: dict[str, Any]) -> None:
        """best-effort 写一条诊断审计，失败不影响诊断主流程。"""
        try:
            from app.services import SERVICES

            audit_service = SERVICES["audit"]
            audit_rows = store.rows("audit")
            audit_no = _next_code(audit_rows, "审计编号", "AUDI")
            hit_desc = "、".join(
                f"{item['规则编号']}({item['故障类型']},权重{item['weight']})"
                for item in result.get("hit_rules", [])
            ) or "无命中规则"
            audit_service.create_entry(
                {
                    "审计编号": audit_no,
                    "诊断时间": date.today().isoformat(),
                    "模型版本": result.get("model_version", ""),
                    "诊断摘要": (
                        f"预测 {entry['预测编号']}｜{result['top_fault']}｜置信度 {result['confidence']:.2f}"
                        f"｜命中规则：{hit_desc}"
                    ),
                    "负责人": str(entry.get("负责人") or ""),
                    "附注": f"prediction_id={entry['id']}；批次规则 {len(result.get('batch', []))} 条",
                }
            )
        except Exception:
            # 审计是旁路基线，任何异常都不能让运维员拿不到预测。
            pass

    # ------------------------------------------------------------------ 复算/重算

    def recompute(
        self, entry_id: int, mode: str = "auto"
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
        """复算一笔预测。

        - ``snapshot``：用预测冻结的同一批规则重算（已发出预测的唯一合法复算）；
        - ``current``：用当前已确认规则重算，仅允许作用于尚未领取的预测；
        - ``auto``：未领取走 current，已发出走 snapshot。
        """
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", None
        diag = entry.get("diagnosis")
        if not isinstance(diag, dict):
            return None, "该预测还没有诊断结果，请先发起诊断", None

        issued = bool(entry.get("issued"))
        if mode not in {"auto", "snapshot", "current"}:
            return entry, f"未知的重算方式：{mode}", None
        if mode == "auto":
            mode = "snapshot" if issued else "current"

        if mode == "snapshot":
            replayed, matches, diff = replay_result(diag)
            extra = {
                "mode": "snapshot",
                "mutated": False,
                "matches": matches,
                "recomputed": replayed,
                "diff": diff,
                "note": "使用发起诊断时冻结的同一批规则复算，已发出结果不会被撤回后的规则替换",
            }
            message = (
                "复算一致：故障、分数与命中规则和发出时完全相同"
                if matches
                else "复算结果与冻结结果不一致，请检查规则批次快照"
            )
            return entry, message, extra

        # mode == current
        if issued:
            replayed, matches, _diff = replay_result(diag)
            extra = {
                "mode": "snapshot",
                "mutated": False,
                "matches": matches,
                "recomputed": replayed,
                "note": "预测已发出，不能按撤回后的当前规则改写；已自动改用冻结批次复算",
            }
            return (
                entry,
                "预测已发出：得分和命中规则已冻结，只能用同一批规则复算，结果未改动",
                extra,
            )

        new_diag = diagnose(str(diag.get("symptom", "")), store.rows("rule"))
        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            # 完整保留上一批规则算出的结果，保证任何历史批次都能重算核对。
            versions = current.setdefault("diagnosis_versions", [])
            versions.append({"at": _now(), "reason": "current_rules_recompute", "diagnosis": diag})
            history = current.setdefault("diagnosis_history", [])
            history.append(
                {
                    "at": _now(),
                    "mode": "current",
                    "previous_top_fault": current.get("预测故障"),
                    "previous_confidence": current.get("置信度值"),
                    "previous_batch_rule_ids": [item.get("rule_id") for item in diag.get("batch", [])],
                    "new_batch_rule_ids": [item.get("rule_id") for item in new_diag.get("batch", [])],
                }
            )
            current["diagnosis"] = new_diag
            current["预测故障"] = new_diag["top_fault"]
            current["置信度值"] = new_diag["confidence"]
            current["置信度"] = new_diag["confidence"]
            current["命中规则"] = hit_summary(new_diag)
            current["updated_at"] = _now()
        refreshed = store.find(self.MODULE, entry_id)
        hit_desc = "、".join(
            f"{item['规则编号']}({item['故障类型']},权重{item['weight']})"
            for item in new_diag["hit_rules"]
        ) or "无"
        extra = {"mode": "current", "mutated": True, "matches": None, "recomputed": new_diag}
        message = (
            f"已按当前已确认规则重新计算：{new_diag['top_fault']}，"
            f"置信度 {new_diag['confidence']:.2f}，命中规则：{hit_desc}"
        )
        return refreshed, message, extra

    # ------------------------------------------------------------------ 动作分派

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """拦截诊断闭环自定义动作，其余动作沿用基类状态流转。

        除精确别名外，按动作中的关键词宽松识别（如「领取预测结果」
        「按规则重新计算」「用快照复算」），兼容不同调用方的措辞。
        """
        raw = (action or "").strip()
        kind = self.CUSTOM_ACTIONS.get(raw)
        if kind is None:
            if "领取" in raw:
                kind = "claim"
            elif "复算" in raw:
                kind = "recompute_snapshot"
            elif "重新计算" in raw or "重算" in raw:
                kind = "recompute_current"
            elif "诊断" in raw:
                kind = "start"
        if kind == "claim":
            entry, message = self.claim(entry_id)
            return entry, message
        if kind == "start":
            return self.start_from_record(entry_id)
        if kind == "recompute_current":
            entry, message, _extra = self.recompute(entry_id, "current")
            return entry, message
        if kind == "recompute_snapshot":
            entry, message, _extra = self.recompute(entry_id, "snapshot")
            return entry, message
        return super().run_action(entry_id, action)
