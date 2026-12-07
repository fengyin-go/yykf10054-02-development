"""诊断预测闭环接口：发起诊断、领取结果、复算/重新计算、依据详情。

这些路径与通用资源路由共存：``/api/prediction/diagnose`` 是两段路径，
不会与 ``/api/{module}`` 的登记接口冲突；``/api/prediction/{id}/...``
是三段路径，也不会被 ``/api/{module}/{entry_id}`` 抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from app.schemas import ActionResult
from app.services import SERVICES

router = APIRouter(prefix="/api", tags=["诊断闭环"])


class DiagnoseRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    # 同时接受中文字段、英文字段和通用 {values: {...}} 包装。
    values: dict[str, Any] | None = None
    设备编号: str | None = None
    故障描述: str | None = None
    症状: str | None = None
    诊断描述: str | None = None
    描述: str | None = None
    预测编号: str | None = None
    负责人: str | None = None
    附注: str | None = None
    device: str | None = None
    device_id: str | None = None
    symptom: str | None = None
    description: str | None = None
    owner: str | None = None
    remark: str | None = None

    def to_values(self) -> dict[str, Any]:
        data = self.model_dump(exclude={"values"}, exclude_none=True)
        values = dict(self.values or {})
        # 显式字段优先于 values 包装，方便两种调用方式。
        values.update({key: value for key, value in data.items() if value not in (None, "")})
        return values


class RecomputeRequest(BaseModel):
    mode: str = "auto"


@router.post("/prediction/diagnose", response_model=ActionResult)
@router.post("/prediction/diagnosis", response_model=ActionResult)
@router.post("/diagnose", response_model=ActionResult)
def diagnose_prediction(payload: DiagnoseRequest) -> ActionResult:
    service = SERVICES["prediction"]
    entry, missing = service.create_diagnosis(payload.to_values())
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(
        ok=True,
        message="诊断计算完成，预测结果已冻结规则批次，可领取结果",
        entry=entry,
    )


@router.get("/prediction/{entry_id}/diagnosis")
def get_diagnosis(entry_id: int) -> dict[str, Any]:
    service = SERVICES["prediction"]
    entry = service.get_entry(entry_id)
    if entry is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail=f"预测 {entry_id} 不存在或已归档")
    return {
        "ok": True,
        "entry_id": entry_id,
        "预测编号": entry.get("预测编号"),
        "status": entry.get("status"),
        "issued": entry.get("issued", False),
        "diagnosis": entry.get("diagnosis"),
    }


@router.post("/prediction/{entry_id}/claim", response_model=ActionResult)
def claim_prediction(entry_id: int) -> ActionResult:
    service = SERVICES["prediction"]
    entry, message = service.claim(entry_id)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/prediction/{entry_id}/recompute")
def recompute_prediction(entry_id: int, payload: RecomputeRequest | None = None) -> dict[str, Any]:
    mode = (payload.mode if payload is not None else "auto").strip() or "auto"
    service = SERVICES["prediction"]
    entry, message, extra = service.recompute(entry_id, mode)
    return {
        "ok": entry is not None,
        "message": message,
        "entry": entry,
        "recompute": extra,
    }


@router.get("/prediction/{entry_id}/recompute")
def replay_prediction(entry_id: int) -> dict[str, Any]:
    """只读复算：始终用冻结批次重算，不写任何数据。"""
    service = SERVICES["prediction"]
    entry, message, extra = service.recompute(entry_id, "snapshot")
    return {
        "ok": entry is not None,
        "message": message,
        "entry": entry,
        "recompute": extra,
    }
