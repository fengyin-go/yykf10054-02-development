"""诊断推断引擎：本地模型词表打分 + 已确认诊断规则加权。

核心不变量：每笔预测在发起诊断时冻结当时可用的规则批次（规则全文与权重
复制进预测记录），之后规则被撤回或修改都不会改变这笔预测；复算只使用
冻结批次，因此故障、分数与命中说明可以原样重现。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from app.diagnosis.conditions import (
    ConditionParseError,
    collect_keywords,
    evaluate_condition,
    parse_condition,
)

__all__ = [
    "MODEL_VERSION",
    "REVIEW_CONFIDENCE_THRESHOLD",
    "DEFAULT_RULE_WEIGHT",
    "MODEL_VOCABULARY",
    "parse_weight",
    "build_rule_batch",
    "run_inference",
    "diagnose",
    "replay_result",
    "dispatch_decision",
]

#: 置信度低于该阈值的预测派给人工研判工程师；达到则可直接办理。
REVIEW_CONFIDENCE_THRESHOLD = 0.6
DEFAULT_RULE_WEIGHT = 1.0
MODEL_KEYWORD_WEIGHT = 1.0
MODEL_VERSION = "本地词表分类模型 v1.0"

#: 本地分类模型的词表：故障类型 -> 特征词。每个故障族只要命中任一特征词，
#: 就获得一份固定的模型基础分（展示时仍列出全部命中词）；规则在词表分数
#: 之外按权重追加。顺序即同分情况下的稳定优先级（与规则批次顺序共同决定平局归属）。
MODEL_VOCABULARY: list[dict[str, Any]] = [
    {
        "fault": "轴承故障",
        "keywords": ["振动异常", "轴承磨损", "轴承异响", "轴承", "滚子故障", "保持架"],
    },
    {
        "fault": "电气故障",
        "keywords": ["绝缘下降", "绝缘", "漏电", "绕组", "放电", "电气故障", "电流异常", "短路", "接地不良"],
    },
    {
        "fault": "润滑不良",
        "keywords": ["粘度异常", "润滑油变质", "油样", "铁谱", "油温过高", "润滑不足"],
    },
    {
        "fault": "不对中",
        "keywords": ["不对中", "对中不良", "联轴器", "偏心", "平行偏差"],
    },
    {
        "fault": "温度异常",
        "keywords": ["过热", "温升异常", "热像异常", "温度异常", "超温"],
    },
]


def parse_weight(raw: Any) -> float | None:
    """把规则权重解析为非空数值；无法解析时返回 ``None``。"""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return float(raw)
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _model_scan(symptom: str) -> tuple[dict[str, float], list[dict[str, Any]], dict[str, int]]:
    """词表命中打分：每个命中的故障族记一份固定基础分。

    展示用的命中词会去掉被更长命中词包含的短词（如同时命中「绝缘」与
    「绝缘下降」时只展示后者），但分数不随同义词数量膨胀，保证两个对称
    故障族在相同现象下基础分一致。
    """
    scores: dict[str, float] = defaultdict(float)
    evidence: list[dict[str, Any]] = []
    order: dict[str, int] = {}
    for index, entry in enumerate(MODEL_VOCABULARY):
        fault = entry["fault"]
        matched = [kw for kw in entry["keywords"] if kw in symptom]
        if not matched:
            continue
        kept = [
            kw
            for kw in matched
            if not any(kw != other and kw in other for other in matched)
        ]
        score = MODEL_KEYWORD_WEIGHT
        scores[fault] = round(scores.get(fault, 0.0) + score, 4)
        evidence.append(
            {
                "fault": fault,
                "matched_keywords": kept,
                "score": score,
            }
        )
        order[fault] = index
    return dict(scores), evidence, order


def build_rule_batch(rule_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """从规则表构造“发起诊断时的规则批次”。

    只有 ``已确认`` 且条件可解析的规则进入计算批次；草稿、待确认、已撤回
    以及条件写错无法解析的规则进入 ``excluded`` 并写明原因。
    """
    batch: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for row in rule_rows:
        rule_id = row.get("id")
        condition_text = str(row.get("规则条件") or "")
        fault_type = str(row.get("故障类型") or "").strip()
        status = str(row.get("status") or "")
        base = {
            "rule_id": rule_id,
            "规则编号": row.get("规则编号", ""),
            "规则条件": condition_text,
            "故障类型": fault_type,
            "规则权重_raw": row.get("规则权重"),
            "captured_status": status,
        }
        if status != "已确认":
            excluded.append(
                {
                    **base,
                    "reason": f"规则当前状态为「{status or '未知'}」，只有已确认规则能参加诊断",
                }
            )
            continue
        try:
            ast = parse_condition(condition_text)
            keywords = collect_keywords(ast)
        except ConditionParseError as exc:
            excluded.append({**base, "reason": f"条件无法解析，不能用于分类：{exc}", "condition_error": str(exc)})
            continue
        weight = parse_weight(row.get("规则权重"))
        weight_defaulted = weight is None
        if weight_defaulted:
            weight = DEFAULT_RULE_WEIGHT
        batch.append(
            {
                **base,
                "weight": round(float(weight), 6),
                "weight_defaulted": weight_defaulted,
                "condition_keywords": keywords,
            }
        )
    return batch, excluded


def dispatch_decision(confidence: float, threshold: float = REVIEW_CONFIDENCE_THRESHOLD) -> dict[str, Any]:
    """按实际置信度决定派单还是直接办理。"""
    needs_review = confidence < threshold
    if needs_review:
        return {
            "needs_review": True,
            "dispatch": "人工研判",
            "threshold": threshold,
            "reason": f"实际置信度 {confidence:.2f} 低于人工研判阈值 {threshold:.2f}，派发研判工程师",
        }
    return {
        "needs_review": False,
        "dispatch": "直接办理",
        "threshold": threshold,
        "reason": f"实际置信度 {confidence:.2f} 达到阈值 {threshold:.2f}，可直接办理",
    }


def run_inference(
    symptom: str,
    batch: list[dict[str, Any]],
    *,
    model_version: str = MODEL_VERSION,
    threshold: float = REVIEW_CONFIDENCE_THRESHOLD,
) -> dict[str, Any]:
    """用给定规则批次执行一次推断，返回完整、可序列化的命中依据。"""
    symptom = str(symptom or "").strip()
    model_scores, model_evidence, fault_order = _model_scan(symptom)

    rule_scores: dict[str, float] = defaultdict(float)
    rule_evidence: list[dict[str, Any]] = []
    order = dict(fault_order)
    next_order = len(order)

    for snapshot in batch:
        condition_text = str(snapshot.get("规则条件") or "")
        fault = str(snapshot.get("故障类型") or "").strip() or "未命名故障"
        weight = float(snapshot.get("weight", DEFAULT_RULE_WEIGHT))
        try:
            ast = parse_condition(condition_text)
            matched, terms = evaluate_condition(ast, symptom)
            parse_error: str | None = None
        except ConditionParseError as exc:  # 冻结批次理论上都可解析，防御性处理
            matched, terms, parse_error = False, [], str(exc)
        contribution = round(weight, 6) if matched else 0.0
        if matched:
            rule_scores[fault] = round(rule_scores.get(fault, 0.0) + contribution, 4)
            if fault not in order:
                order[fault] = next_order
                next_order += 1
        rule_evidence.append(
            {
                "rule_id": snapshot.get("rule_id"),
                "规则编号": snapshot.get("规则编号", ""),
                "规则条件": condition_text,
                "故障类型": fault,
                "weight": round(weight, 6),
                "weight_defaulted": bool(snapshot.get("weight_defaulted")),
                "matched": matched,
                "matched_terms": terms,
                "contribution": contribution,
                "parse_error": parse_error,
            }
        )

    candidate_faults = set(model_scores) | set(rule_scores)
    candidates: list[dict[str, Any]] = []
    for fault in candidate_faults:
        model_score = round(float(model_scores.get(fault, 0.0)), 4)
        rule_score = round(float(rule_scores.get(fault, 0.0)), 4)
        total_score = round(model_score + rule_score, 4)
        candidates.append(
            {
                "fault": fault,
                "model_score": model_score,
                "rule_score": rule_score,
                "score": total_score,
                "order": order.get(fault, 10_000 + len(candidates)),
            }
        )
    total_mass = round(sum(item["score"] for item in candidates), 4)
    for item in candidates:
        item["confidence"] = round(item["score"] / total_mass, 4) if total_mass > 0 else 0.0
    candidates.sort(key=lambda item: (-item["score"], item["order"], item["fault"]))

    if candidates and total_mass > 0:
        top = candidates[0]
        top_fault = top["fault"]
        confidence = top["confidence"]
    else:
        top_fault = "未识别故障"
        confidence = 0.0
        candidates.insert(
            0,
            {
                "fault": top_fault,
                "model_score": 0.0,
                "rule_score": 0.0,
                "score": 0.0,
                "confidence": 0.0,
                "order": 10_000,
            },
        )

    decision = dispatch_decision(confidence, threshold)
    hit_rules = [item for item in rule_evidence if item["matched"]]
    return {
        "schema": "diagnosis-result/v1",
        "symptom": symptom,
        "model_version": model_version,
        "review_threshold": threshold,
        "generated_at": _now_text(),
        "top_fault": top_fault,
        "confidence": confidence,
        **decision,
        "candidates": candidates,
        "model_evidence": model_evidence,
        "rule_evidence": rule_evidence,
        "hit_rules": hit_rules,
        "batch": list(batch),
        "excluded_rules": [],
    }


def diagnose(symptom: str, rule_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """从规则表构建批次并完成一次诊断（发起诊断时调用）。"""
    batch, excluded = build_rule_batch(rule_rows)
    result = run_inference(symptom, batch)
    result["excluded_rules"] = excluded
    result["batch_captured_at"] = _now_text()
    return result


def canonical_outcome(result: dict[str, Any]) -> dict[str, Any]:
    """提取用于复算比对的关键结论：故障、分数、命中规则与权重。"""
    return {
        "top_fault": result.get("top_fault"),
        "confidence": result.get("confidence"),
        "candidates": [
            {
                "fault": item.get("fault"),
                "model_score": item.get("model_score"),
                "rule_score": item.get("rule_score"),
                "score": item.get("score"),
                "confidence": item.get("confidence"),
            }
            for item in result.get("candidates", [])
        ],
        "hit_rules": [
            {
                "rule_id": item.get("rule_id"),
                "规则编号": item.get("规则编号"),
                "故障类型": item.get("故障类型"),
                "weight": item.get("weight"),
                "contribution": item.get("contribution"),
                "matched_terms": item.get("matched_terms"),
            }
            for item in result.get("hit_rules", [])
        ],
    }


def replay_result(stored: dict[str, Any]) -> tuple[dict[str, Any], bool, dict[str, Any]]:
    """用预测中冻结的同一批规则重算，返回 ``(新结果, 是否一致, 差异)``。"""
    replayed = run_inference(
        stored.get("symptom", ""),
        stored.get("batch", []),
        model_version=stored.get("model_version", MODEL_VERSION),
        threshold=float(stored.get("review_threshold", REVIEW_CONFIDENCE_THRESHOLD)),
    )
    expected = canonical_outcome(stored)
    actual = canonical_outcome(replayed)
    matches = expected == actual
    diff: dict[str, Any] = {}
    if not matches:
        diff = {"stored": expected, "recomputed": actual}
    return replayed, matches, diff
