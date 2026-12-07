"""诊断规则领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

除通用登记/确认/撤回外，列表与详情会附带条件解析体检结果
（``condition_valid`` / ``condition_error`` / ``condition_keywords``），
写错而无法解析的条件在诊断时会被引擎排除并写明原因。
"""
from __future__ import annotations

from typing import Any

from app.diagnosis import inspect_condition, parse_weight
from app.services.base import BaseModuleService


class RuleService(BaseModuleService):
    MODULE = "rule"
    ENTITY = "规则"
    OPERATION_TERM = "规则确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["规则编号", "规则条件", "故障类型", "规则权重", "负责人", "附注"]
    REQUIRED_FIELDS = ["规则编号", "规则条件", "故障类型"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"规则确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    @staticmethod
    def decorate(row: dict[str, Any]) -> dict[str, Any]:
        """给规则行附加条件解析与权重解析的只读派生信息。"""
        info = inspect_condition(row.get("规则条件"))
        decorated = dict(row)
        decorated["condition_valid"] = info["valid"]
        decorated["condition_error"] = info["error"]
        decorated["condition_keywords"] = info["keywords"]
        decorated["weight_value"] = parse_weight(row.get("规则权重"))
        return decorated

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(**kwargs)
        return [self.decorate(item) for item in items], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = super().get_entry(entry_id)
        return self.decorate(row) if row is not None else None
