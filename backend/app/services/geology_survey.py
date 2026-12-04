"""地质调查领域服务：接收调查形变依据单，分记北梁待对齐与南坡单轨，保存采信界线与影像版本。

上报后的详情按上报时快照回读（原出处为各依据单与影像分析），
不随后续依据单撤核或补交而变化。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.survey_evidence import sheet_is_acceptable, sheet_is_blocked
from app.services.base import BaseModuleService
from app.store import store

NORTH_KEY = "北梁"
SOUTH_KEY = "南坡"
DEFAULT_BOUNDARY = "北梁与南坡分界 N31.410/E103.868"
SINGLE_TRACK_LIMIT = "单轨结果，未经跨轨校核，不能外推到相邻坡面或遮挡区"
NORTH_LIMIT = "北梁重叠区升/降轨方向相反，未换算前不得平均，也不能作为稳定结论"
MASKED_LIMIT = "仅覆盖已核准影像范围；遮挡区无可靠值，标待补，不得推类为邻区稳定结论"
NO_EVIDENCE_MESSAGE = "缺少调查形变依据单，不能提交调查结论"
UNLIMITED_SINGLE_MESSAGE = "南坡单轨结果必须注明局限，不能按双轨结论提交"


def _classify(sheet: dict[str, Any]) -> str:
    region = str(sheet.get("调查区域") or "")
    if NORTH_KEY in region:
        return NORTH_KEY
    if SOUTH_KEY in region:
        return SOUTH_KEY
    return "其他"


def _record(sheet: dict[str, Any]) -> dict[str, Any]:
    return {
        "依据单编号": sheet.get("依据单编号"),
        "原出处": [
            sheet.get("依据单编号"),
            *(img.get("来源分析") for img in sheet.get("影像清单", [])),
        ],
        "轨道方向": sheet.get("轨道方向"),
        "影像编号": sheet.get("影像编号"),
        "影像版本": sheet.get("影像版本"),
        "形变速率": sheet.get("形变速率"),
        "形变范围": sheet.get("形变范围"),
        "精度评估": sheet.get("精度评估"),
        "交叠坐标": sheet.get("交叠坐标"),
        "采信状态": sheet.get("采信状态"),
        "采信界线": sheet.get("采信界线"),
        "局限说明": sheet.get("局限说明"),
        "待撤核范围": sheet.get("待撤核范围"),
        "凭据编号": sheet.get("凭据编号"),
        "资格状态": sheet.get("资格状态"),
    }


class GeologySurveyService(BaseModuleService):
    MODULE = "geology_survey"
    ENTITY = "调查报告"
    OPERATION_TERM = "开始调查"
    EXTRA_FIELDS = [
        "关联隐患点", "依据单关联", "影像版本归档", "采用区域", "采信界线",
        "北梁待对齐", "南坡单轨", "局限说明", "待撤核范围", "资格核对",
        "提交拦截", "已上报快照", "上报时间", "回开报告",
    ]
    LIST_FIELDS = ["调查区域", "地层岩性", "构造特征", "水文条件", "稳定性评价", "调查人", "调查日期", "备注说明"]
    REQUIRED_FIELDS = ["调查区域", "地层岩性", "构造特征"]
    STATUS_ORDER = ["待调查", "调查中", "已报告", "需补充"]
    ACTION_RULES = {"开始调查": "调查中", "提交报告": "已报告", "复核通过": "需补充", "退回补充": "待调查"}
    NEGATIVE_ACTIONS = []

    def apply_action(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action in ("接收依据单", "接收调查形变依据单", "关联依据单"):
            return self._attach(entry_id, values)
        if action in ("提交报告", "提交结论"):
            return self._submit(entry_id, values)
        if action in ("回开报告", "回开上一张报告", "回读报告"):
            return self._reopen(entry_id, values)
        if action == "撤核采信范围":
            return self._withdraw_range(entry_id, values)
        return self.run_action(entry_id, action, values)

    # ── 接收依据单 ─────────────────────────────────────────
    def _attach(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            survey = store.find(self.MODULE, entry_id)
            if survey is None:
                return None, f"调查报告 {entry_id} 不存在或已归档"
            if survey.get("status") == "已报告":
                return None, "调查报告已上报，如需补正请先退回补充"

            refs = values.get("依据单") or values.get("依据单编号") or values.get("来源依据")
            if isinstance(refs, (str, int)):
                refs = [refs]
            sheets: list[dict[str, Any]] = []
            for ref in refs or []:
                sheet = self._find_sheet(str(ref))
                if sheet is None:
                    return None, f"调查形变依据单 {ref} 不存在或已撤核"
                if sheet.get("status") == "已撤核":
                    return None, f"调查形变依据单 {ref} 已撤核，不能接收"
                sheets.append(sheet)
            if not sheets:
                return None, NO_EVIDENCE_MESSAGE

            north = [s for s in sheets if _classify(s) == NORTH_KEY]
            south = [s for s in sheets if _classify(s) == SOUTH_KEY]
            other = [s for s in sheets if _classify(s) == "其他"]

            north_blocked = [s for s in north if sheet_is_blocked(s)]
            north_ok = [s for s in north if not sheet_is_blocked(s)]
            south_ok = [s for s in south if not sheet_is_blocked(s)]

            survey["依据单关联"] = [
                {
                    "依据单编号": s.get("依据单编号"),
                    "调查区域": s.get("调查区域"),
                    "采信状态": s.get("采信状态"),
                    "状态": s.get("status"),
                    "原出处": _record(s)["原出处"],
                }
                for s in sheets
            ]
            survey["北梁待对齐"] = [_record(s) for s in north_blocked]
            survey["南坡单轨"] = [_record(s) for s in south_ok]
            survey["采用区域"] = sorted({str(s.get("调查区域")) for s in north_ok + south_ok})
            survey["影像版本归档"] = [
                {
                    "依据单编号": s.get("依据单编号"),
                    "影像编号": s.get("影像编号"),
                    "影像版本": s.get("影像版本"),
                    "轨道方向": s.get("轨道方向"),
                }
                for s in north_ok + south_ok
            ]

            if north_blocked:
                survey["采信界线"] = (
                    f"本次采信止于{DEFAULT_BOUNDARY}；"
                    "北梁重叠区待对齐，不纳入采信"
                )
                survey["待撤核范围"] = "；".join(
                    str(s.get("待撤核范围") or f"{s.get('依据单编号')} 采信范围待撤核")
                    for s in north_blocked
                )
                survey["提交拦截"] = "提交时北梁重叠区将被拦下，仅南坡单轨可采信"
            else:
                survey["采信界线"] = values.get("采信界线") or (
                    north[0].get("采信界线") if north else south[0].get("采信界线") if south else ""
                ) or DEFAULT_BOUNDARY
                survey["待撤核范围"] = ""
                survey["提交拦截"] = ""

            limit_notes = []
            if south_ok:
                limit_notes.append(SINGLE_TRACK_LIMIT)
            if north_blocked:
                limit_notes.append(NORTH_LIMIT)
            survey["局限说明"] = "；".join(limit_notes)

            survey["资格核对"] = self._credential_check(sheets)
            survey["备注说明"] = (
                f"已接收调查形变依据单 {len(sheets)} 张：北梁待对齐 {len(north_blocked)} 张，"
                f"南坡单轨 {len(south_ok)} 张"
            )
            if survey.get("status") == "待调查":
                survey["status"] = "调查中"
            survey["pending"] = True
            survey["abnormal"] = bool(north_blocked)

            message = f"{survey.get('调查区域')} 已接收依据单 {len(sheets)} 张"
            if north_blocked:
                message += "；北梁重叠区待对齐，提交时将被拦下"
            if south_ok:
                message += f"；南坡单轨可核，已注明局限"
            if other:
                message += f"；另有 {len(other)} 张区域不明依据单未计入采信"
            return survey, message

    @staticmethod
    def _find_sheet(ref: str) -> dict[str, Any] | None:
        if ref.isdigit():
            return store.find("survey_evidence", int(ref))
        if "-" in ref and ref.split("-")[0] in ("survey_evidence", "evidence"):
            return store.find("survey_evidence", int(ref.rsplit("-", 1)[-1]))
        return next(
            (r for r in store.rows("survey_evidence") if r.get("依据单编号") == ref),
            None,
        )

    @staticmethod
    def _credential_check(sheets: list[dict[str, Any]]) -> str:
        lines = []
        for sheet in sheets:
            hint = str(sheet.get("资格提示") or "").strip()
            if hint:
                lines.append(
                    f"{sheet.get('依据单编号')} 凭据 {sheet.get('凭据编号') or '未领用'}：{hint}"
                )
            else:
                lines.append(
                    f"{sheet.get('依据单编号')} 凭据 {sheet.get('凭据编号') or '未领用'}："
                    f"资格 {sheet.get('资格状态') or '有效'}，旧凭据未提示资格变化，"
                    "补交影像后需换发或复核"
                )
        return "；".join(lines)

    # ── 提交报告 ───────────────────────────────────────────
    def _submit(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            survey = store.find(self.MODULE, entry_id)
            if survey is None:
                return None, f"调查报告 {entry_id} 不存在或已归档"
            if not survey.get("依据单关联"):
                return None, NO_EVIDENCE_MESSAGE
            # 提交前按依据单当前状态复核：补交或撤核后资格可能已变化
            linked = survey.get("依据单关联") or []
            live: list[dict[str, Any]] = []
            for link in linked:
                sheet = self._find_sheet(str(link.get("依据单编号")))
                if sheet is None or sheet.get("status") == "已撤核":
                    continue
                live.append(sheet)
            if not live:
                return None, "关联依据单均已撤核或不存在，不能提交"

            north = [_record(s) for s in live if _classify(s) == NORTH_KEY and sheet_is_blocked(s)]
            north_ok = [s for s in live if _classify(s) == NORTH_KEY and not sheet_is_blocked(s)]
            south = [_record(s) for s in live if _classify(s) == SOUTH_KEY and not sheet_is_blocked(s)]
            survey["北梁待对齐"] = north
            survey["南坡单轨"] = south
            survey["采用区域"] = sorted({
                str(s.get("调查区域")) for s in north_ok + [
                    s for s in live if _classify(s) == SOUTH_KEY and not sheet_is_blocked(s)
                ]
            })
            survey["影像版本归档"] = [
                {
                    "依据单编号": s.get("依据单编号"),
                    "影像编号": s.get("影像编号"),
                    "影像版本": s.get("影像版本"),
                    "轨道方向": s.get("轨道方向"),
                }
                for s in live if not sheet_is_blocked(s)
            ]
            limit_notes = [str(survey.get("局限说明"))] if survey.get("局限说明") else []
            if south and SINGLE_TRACK_LIMIT not in limit_notes:
                limit_notes.append(SINGLE_TRACK_LIMIT)
            if north:
                limit_notes.append(NORTH_LIMIT)
            if not limit_notes:
                limit_notes.append(MASKED_LIMIT)
            survey["局限说明"] = "；".join(limit_notes)
            if north:
                survey["待撤核范围"] = "；".join(
                    str(s.get("待撤核范围") or f"{s.get('依据单编号')} 采信范围待撤核")
                    for s in north
                )
                survey["采信界线"] = f"本次采信止于{DEFAULT_BOUNDARY}；北梁重叠区待对齐，不纳入采信"
                survey["提交拦截"] = "提交时北梁重叠区将被拦下，仅南坡单轨可采信"
                if MASKED_LIMIT not in survey["局限说明"]:
                    survey["局限说明"] += f"；{MASKED_LIMIT}"
            else:
                survey["待撤核范围"] = ""
                survey["提交拦截"] = ""
                if not survey.get("采信界线"):
                    sheet_boundary = next(
                        (str(s.get("采信界线")) for s in live if s.get("采信界线")
                         and "待对齐" not in str(s.get("采信界线"))),
                        "",
                    )
                    survey["采信界线"] = sheet_boundary or DEFAULT_BOUNDARY
            if not survey.get("影像版本归档"):
                return None, "缺少实际采用的影像版本，不能出结论"
            survey["资格核对"] = self._credential_check(live)

            accepted_south = south
            if not accepted_south and not (survey.get("采用区域")):
                return None, "没有可核的采信范围（北梁待对齐且无南坡单轨），不能提交"

            # 上报快照：按原出处固化，后续依据单变化不回写
            snapshot = {
                "上报时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "调查区域": survey.get("调查区域"),
                "关联隐患点": survey.get("关联隐患点"),
                "采用区域": survey.get("采用区域"),
                "影像版本": survey.get("影像版本归档"),
                "采信界线": survey.get("采信界线"),
                "局限说明": survey.get("局限说明"),
                "北梁待对齐": north,
                "南坡单轨": accepted_south,
                "待撤核范围": survey.get("待撤核范围"),
                "资格核对": survey.get("资格核对"),
                "原出处": [
                    *(s.get("原出处") for s in north),
                    *(s.get("原出处") for s in accepted_south),
                ],
            }
            survey["已上报快照"] = snapshot
            survey["上报时间"] = snapshot["上报时间"]
            survey["status"] = "已报告"
            survey["pending"] = False
            survey["abnormal"] = bool(north)

            if north:
                message = (
                    f"调查报告 {entry_id} 已提交；北梁重叠区 {len(north)} 张依据单待对齐被拦下，"
                    f"本次可采信至：{survey.get('采信界线')}"
                )
            else:
                message = f"调查报告 {entry_id} 已提交；采信界线：{survey.get('采信界线')}"
            if south:
                message += "；南坡单轨已注明局限"
            return survey, message

    # ── 回开已上报报告 ─────────────────────────────────────
    def _reopen(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        survey = store.find(self.MODULE, entry_id)
        if survey is None:
            return None, f"调查报告 {entry_id} 不存在或已归档"
        snapshot = survey.get("已上报快照")
        if not snapshot:
            return None, f"调查报告 {entry_id} 尚未上报，没有可回读的上报详情"
        survey["回开报告"] = snapshot
        return survey, f"已按原出处回开调查报告 {entry_id}（上报于 {snapshot.get('上报时间')}）"

    # ── 撤核采信范围 ───────────────────────────────────────
    def _withdraw_range(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            survey = store.find(self.MODULE, entry_id)
            if survey is None:
                return None, f"调查报告 {entry_id} 不存在或已归档"
            if survey.get("status") == "已报告":
                return None, "已上报详情按原出处固化，正编辑结论请先退回补充再撤核采信范围"
            scope = str(values.get("采信范围") or values.get("范围") or survey.get("待撤核范围") or "")
            if not scope:
                return None, "缺少待撤核的采信范围"
            survey["待撤核范围"] = scope
            survey["采信界线"] = (
                f"{scope}待撤核；本次采信止于{DEFAULT_BOUNDARY}"
            )
            survey["提交拦截"] = "提交时该采信范围将被拦下"
            survey["pending"] = True
            return survey, f"已标记待撤核范围：{scope}"
