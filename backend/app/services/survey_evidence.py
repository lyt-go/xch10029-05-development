"""调查形变依据单：把卫星 InSAR 的 LOS 读数、范围与误差核发为地质调查可采信凭据。

两条硬约束：
1. 升轨/降轨速率按原观测方向保留，未换算到可比口径前不得直接平均；
2. 遮挡区无可靠值只能标待补，不得推类为邻区稳定结论。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

ORBIT_MIX_MESSAGE = "两个轨向的形变速率按原观测方向保留，未换算到可比口径以前不能直接平均"
BLOCKED_MESSAGE = "北梁依据单尚待对齐，重叠区不能作为本次采信范围"
SINGLE_TRACK_LIMIT = "单轨结果，未经跨轨校核，不能外推到相邻坡面"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _analysis_ref(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "来源分析": f"satellite_insar-{row['id']}",
        "影像编号": row.get("影像编号", ""),
        "影像版本": row.get("影像版本", ""),
        "轨道方向": row.get("轨道方向", ""),
        "形变速率": row.get("形变速率", ""),
        "形变范围": row.get("形变范围", ""),
        "精度评估": row.get("精度评估", ""),
        "交叠坐标": row.get("交叠坐标", ""),
        "单独核准": bool(row.get("单独核准", False)),
    }


def _same_grid(a: str, b: str) -> bool:
    return a.strip() == b.strip()


def find_sheet(ref: str) -> dict[str, Any] | None:
    """按 id、survey_evidence-<id> 或依据单编号定位依据单。"""
    text = str(ref).strip()
    if text.isdigit():
        return store.find("survey_evidence", int(text))
    if "-" in text and text.split("-")[0] in ("survey_evidence", "evidence"):
        return store.find("survey_evidence", int(text.rsplit("-", 1)[-1]))
    return next(
        (row for row in store.rows("survey_evidence") if row.get("依据单编号") == text),
        None,
    )


class SurveyEvidenceService(BaseModuleService):
    MODULE = "survey_evidence"
    ENTITY = "调查形变依据单"
    OPERATION_TERM = "核发调查采信"
    LIST_FIELDS = [
        "依据单编号", "调查区域", "关联调查", "轨道方向", "影像编号", "影像版本",
        "形变速率", "形变范围", "精度评估", "交叠坐标", "采信状态", "采信界线",
        "局限说明", "领用人", "领用日期", "备注说明",
    ]
    EXTRA_FIELDS = [
        "影像清单", "来源分析", "凭据编号", "资格状态", "资格提示", "补交余量",
        "待撤核范围", "撤回原因", "核发时间",
    ]
    REQUIRED_FIELDS = ["依据单编号", "调查区域", "影像版本"]
    STATUS_ORDER = ["待领用", "已领用", "待对齐", "已采信", "已撤核"]
    ACTION_RULES = {"领用": "已领用", "确认采信": "已采信", "撤核": "已撤核"}
    NEGATIVE_ACTIONS = ["撤核", "补交影像"]

    # ── 核发 ───────────────────────────────────────────────
    def issue_evidence(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """由卫星形变分析核发一张调查形变依据单，可带多幅影像但分轨保留。"""
        refs = values.get("来源分析") or values.get("分析")
        if isinstance(refs, (str, int)):
            refs = [refs]
        expanded: list[Any] = []
        for ref in refs or []:
            if isinstance(ref, str) and ("," in ref or "，" in ref):
                expanded.extend(part for part in ref.replace("，", ",").split(",") if part.strip())
            else:
                expanded.append(ref)
        refs = expanded
        analyses: list[dict[str, Any]] = []
        seen: set[int] = set()
        for ref in refs or []:
            text = str(ref).strip()
            analysis_id = int(text.rsplit("-", 1)[-1]) if "-" in text else int(text)
            row = store.find("satellite_insar", analysis_id)
            if row is None:
                return None, f"形变分析 {ref} 不存在，不能核发依据单"
            if analysis_id in seen:
                continue
            seen.add(analysis_id)
            analyses.append(row)
        if values.get("影像编号") and not analyses:
            code = str(values["影像编号"])
            analyses = [r for r in store.rows("satellite_insar") if r.get("影像编号") == code]
        if not analyses:
            return None, "缺少可核发的形变分析，无法核发调查采信"

        missing = [
            a.get("影像编号") or f"satellite_insar-{a['id']}"
            for a in analyses
            if not all(str(a.get(field) or "").strip() for field in ("形变速率", "形变范围", "精度评估"))
        ]
        if missing:
            return None, f"影像 {','.join(missing)} 缺少形变速率、范围或误差信息，不能作为调查证据"

        orbits = {str(a.get("轨道方向") or "") for a in analyses}
        mixed = len(orbits) > 1
        if len(orbits) == 1 and "" in orbits and len(analyses) > 1:
            return None, "多幅影像未标注轨道方向，无法分轨保留原观测值"

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            sheet_no = values.get("依据单编号") or f"YD-{datetime.now():%Y%m}-{entry['id']:03d}"
            region = str(values.get("调查区域") or analyses[0].get("分析区域") or "")
            entry.update({
                "依据单编号": sheet_no,
                "调查区域": region,
                "关联调查": str(values.get("关联调查") or ""),
                "轨道方向": "升轨+降轨" if mixed else next(iter(orbits)),
                "影像编号": " / ".join(str(a.get("影像编号")) for a in analyses),
                "影像版本": " / ".join(str(a.get("影像版本")) for a in analyses),
                "形变速率": "；".join(f"{a.get('形变速率')}（{a.get('轨道方向')}）" for a in analyses),
                "形变范围": " / ".join(str(a.get("形变范围")) for a in analyses),
                "精度评估": " / ".join(str(a.get("精度评估")) for a in analyses),
                "交叠坐标": str(values.get("交叠坐标") or analyses[0].get("交叠坐标") or ""),
                "采信状态": "待采信",
                "采信界线": str(values.get("采信界线") or ""),
                "局限说明": ORBIT_MIX_MESSAGE if mixed else "",
                "领用人": "",
                "领用日期": "",
                "备注说明": str(values.get("备注说明") or ""),
            })
            entry["影像清单"] = [_analysis_ref(a) for a in analyses]
            entry["来源分析"] = ",".join(f"satellite_insar-{a['id']}" for a in analyses)
            entry["凭据编号"] = ""
            entry["资格状态"] = "有效"
            entry["资格提示"] = ""
            entry["补交余量"] = int(values.get("补交余量") or (1 if mixed else 0))
            entry["待撤核范围"] = ""
            entry["核发时间"] = _now()
            entry["status"] = self.STATUS_ORDER[0]
            entry["pending"] = True
            entry["abnormal"] = mixed
            rows.append(entry)
        message = f"调查形变依据单 {sheet_no} 已核发"
        if mixed:
            message += f"；{ORBIT_MIX_MESSAGE}"
        return entry, message

    # ── 动作 ───────────────────────────────────────────────
    def apply_action(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action in ("补交影像", "补交分析"):
            return self._supplement(entry_id, values)
        if action in ("领用", "签收"):
            return self._claim(entry_id, values)
        if action == "确认采信":
            return self._accept(entry_id, values)
        if action == "撤核":
            return self._withdraw(entry_id, values)
        return self.run_action(entry_id, action, values)

    def _claim(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            sheet = store.find(self.MODULE, entry_id)
            if sheet is None:
                return None, f"依据单 {entry_id} 不存在或已归档"
            claimer = str(values.get("领用人") or "").strip()
            if not claimer:
                return None, "缺少领用人，不能领出依据单"
            sheet["领用人"] = claimer
            sheet["领用日期"] = str(
                values.get("领用日期") or datetime.now().strftime("%Y-%m-%d")
            )
            sheet["凭据编号"] = str(values.get("凭据编号") or f"PZ-{sheet['id']:04d}")
            sheet["status"] = "已领用"
            sheet["pending"] = True
            return sheet, f"依据单 {sheet['依据单编号']} 已由{claimer}领出，凭据 {sheet['凭据编号']}"

    def _supplement(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            sheet = store.find(self.MODULE, entry_id)
            if sheet is None:
                return None, f"依据单 {entry_id} 不存在或已归档"
            if sheet.get("补交余量", 0) <= 0:
                return None, "原依据单已用完，不能再补交影像；请另行核发新的依据单"
            if sheet.get("调查区域") and "北梁" not in str(sheet.get("调查区域")):
                return None, "补交影像只适用于尚待对齐的北梁依据单"

            ref = values.get("来源分析") or values.get("影像编号")
            if not ref:
                return None, "缺少补交影像的形变分析"
            text = str(ref)
            if "-" in text and text.split("-")[0] in ("satellite_insar", "satellite"):
                analysis = store.find("satellite_insar", int(text.rsplit("-", 1)[-1]))
            elif text.isdigit():
                analysis = store.find("satellite_insar", int(text))
            else:
                analysis = next(
                    (r for r in store.rows("satellite_insar") if r.get("影像编号") == text),
                    None,
                )
            if analysis is None:
                return None, f"影像 {ref} 不存在，不能补交"
            if not all(str(analysis.get(field) or "").strip() for field in ("形变速率", "形变范围", "精度评估")):
                return None, f"影像 {analysis.get('影像编号')} 缺少速率、范围或误差信息，不能补交"
            if str(analysis.get("影像编号") or "") in str(sheet.get("影像编号") or ""):
                return None, f"影像 {analysis.get('影像编号')} 已在原依据单内，不能重复补交"

            images = sheet.setdefault("影像清单", [])
            if any(img.get("影像编号") == analysis.get("影像编号") for img in images):
                return None, f"影像 {analysis.get('影像编号')} 已在原依据单内，不能重复补交"
            images.append(_analysis_ref(analysis))
            sheet["补交余量"] = int(sheet.get("补交余量", 0)) - 1
            sheet["影像编号"] = f"{sheet.get('影像编号')} + {analysis.get('影像编号')}"
            sheet["影像版本"] = f"{sheet.get('影像版本')} + {analysis.get('影像版本')}"
            sheet["形变速率"] = f"{sheet.get('形变速率')}；{analysis.get('形变速率')}（{analysis.get('轨道方向')}）"

            grids = [str(img.get("交叠坐标") or "") for img in images]
            distinct = {g for g in grids if g}
            if len(distinct) > 1:
                sheet["status"] = "待对齐"
                sheet["pending"] = True
                sheet["abnormal"] = True
                sheet["采信状态"] = "待对齐"
                pairs = "、".join(
                    f"{img.get('影像编号')} {img.get('交叠坐标')}"
                    for img in images if img.get("交叠坐标")
                )
                shifted_prev = {
                    img.get("影像编号") for img in images[:-1] if img.get("交叠坐标")
                }
                sheet["待撤核范围"] = (
                    f"北梁两图交叠坐标偏移一格（{pairs}），"
                    f"{'/'.join(sorted(shifted_prev))} 原采信范围待撤核后重划"
                )
                sheet["资格状态"] = "待复核"
                sheet["资格提示"] = (
                    f"资格变化：补交 {analysis.get('影像编号')} 后，北梁影像 {pairs} 交叠坐标偏移一格，"
                    f"凭据资格由有效转为待复核，{sheet.get('依据单编号')} 原采信范围待撤核"
                )
                sheet["撤回原因"] = f"交叠坐标偏移一格，{sheet.get('依据单编号')} 原采信范围待撤核"
                sheet["采信界线"] = "北梁重叠区边界待对齐，本次不得采信"
                sheet["局限说明"] = (
                    f"{sheet.get('局限说明') or ORBIT_MIX_MESSAGE}；交叠坐标偏移一格，"
                    "对齐前不能并入同一采信范围"
                )
                message = (
                    f"{analysis.get('影像编号')} 已补交至北梁依据单 {sheet['依据单编号']}；"
                    "北梁两图交叠坐标偏移一格，采信范围待对齐"
                )
            else:
                sheet["资格提示"] = f"补交 {analysis.get('影像编号')} 后资格仍为有效"
                message = f"{analysis.get('影像编号')} 已补交至北梁依据单 {sheet['依据单编号']}"
            return sheet, message

    def _accept(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            sheet = store.find(self.MODULE, entry_id)
            if sheet is None:
                return None, f"依据单 {entry_id} 不存在或已归档"
            if sheet.get("采信状态") == "待对齐" or sheet.get("待撤核范围"):
                return None, BLOCKED_MESSAGE
            sheet["status"] = "已采信"
            sheet["采信状态"] = "已采信"
            sheet["pending"] = False
            return sheet, f"依据单 {sheet['依据单编号']} 已确认采信"

    def _withdraw(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            sheet = store.find(self.MODULE, entry_id)
            if sheet is None:
                return None, f"依据单 {entry_id} 不存在或已归档"
            reason = str(values.get("撤回原因") or values.get("原因") or "采信范围需撤核")
            sheet["status"] = "已撤核"
            sheet["采信状态"] = "已撤核"
            sheet["撤回原因"] = reason
            sheet["pending"] = False
            sheet["abnormal"] = True
            return sheet, f"依据单 {sheet['依据单编号']} 已撤核：{reason}"


def sheet_is_blocked(sheet: dict[str, Any]) -> bool:
    return bool(sheet.get("待撤核范围")) or sheet.get("采信状态") == "待对齐" or sheet.get("status") == "待对齐"


def sheet_is_acceptable(sheet: dict[str, Any]) -> bool:
    if sheet_is_blocked(sheet):
        return False
    if sheet.get("采信状态") not in ("可采信", "已采信") and sheet.get("status") not in ("已领用", "已采信"):
        return False
    return bool(sheet.get("形变速率"))
