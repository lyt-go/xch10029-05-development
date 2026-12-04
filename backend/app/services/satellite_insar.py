"""卫星InSAR领域服务：形变分析可按原观测方向核发调查采信，补交影像进已有依据单。

LOS 读数、范围与误差只做照录，不做升降轨换算，也不对两轨速率求平均。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.survey_evidence import SurveyEvidenceService, find_sheet

EVIDENCE = SurveyEvidenceService()


class SatelliteInsarService(BaseModuleService):
    MODULE = "satellite_insar"
    ENTITY = "形变分析"
    OPERATION_TERM = "下载数据"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "分析区域", "数据源", "形变速率", "形变范围", "精度评估", "轨道方向",
        "影像编号", "影像版本", "交叠坐标", "分析人", "分析日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["分析区域", "数据源", "形变速率"]
    STATUS_ORDER = ["待分析", "分析中", "已完成", "需复核"]
    ACTION_RULES = {
        "下载数据": "分析中",
        "开始分析": "已完成",
        "完成分析": "需复核",
        "复核确认": "待分析",
        "核发调查采信": "已完成",
        "补交影像": "需复核",
    }
    NEGATIVE_ACTIONS = []

    def apply_action(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action == "核发调查采信":
            return self._issue(entry_id, values)
        if action == "补交影像":
            return self._supplement(entry_id, values)
        return self.run_action(entry_id, action, values)

    def _issue(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        payload = {
            "来源分析": values.get("来源分析") or f"satellite_insar-{entry_id}",
            "调查区域": values.get("调查区域"),
        }
        sheet, message = EVIDENCE.issue_evidence(payload)
        if sheet is None:
            return None, message
        return sheet, message

    def _supplement(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        sheet_ref = values.get("依据单编号") or values.get("依据单")
        if not sheet_ref:
            return None, "缺少接收依据单编号，不能补交影像"
        sheet = find_sheet(str(sheet_ref))
        if sheet is None:
            return None, f"调查形变依据单 {sheet_ref} 不存在"
        entry, message = EVIDENCE._supplement(
            int(sheet["id"]), {"来源分析": f"satellite_insar-{entry_id}"}
        )
        return entry, message
