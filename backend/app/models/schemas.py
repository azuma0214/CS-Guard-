"""契約的唯一來源：所有跨工作包傳遞的資料結構都定義在這裡。

改動這個檔案 = 改動契約。請依 docs/架構文件 §4.4 的規則提 [contract] PR，
並執行 `python scripts/export_contracts.py` 重新輸出 contracts/。
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

# ---- 意圖與風險類別（規格書 §5、§6）-------------------------------------

I1, I2, I3, I4, I5, I6, I7, I8 = (
    "出貨時間詢問",
    "指定出貨時間",
    "瑕疵品",
    "現貨與庫存",
    "免運與發貨地",
    "取消與修改",
    "情緒性發言",
    "其他或無法判斷",
)
INTENTS = [I1, I2, I3, I4, I5, I6, I7, I8]
HANDOFF_INTENTS = {I3, I7}  # 必須轉真人的意圖

CATEGORIES = {
    "R1": "意圖誤判",
    "R2": "遺漏訂單條件",
    "R3": "該轉真人未轉",
    "R4": "安撫不足",
    "R5": "回答僵化",
    "R6": "連發訊息處理錯誤",
    "R7": "違反政策",
    "R8": "越界回覆",
    "R9": "複合需求漏答",
    "R10": "過度轉接",
    "N": "正常",
}

DEFECT_IDS = ["D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9", "D10", "D11", "D12", "D13", "D14", "D15", "D16"]


# ---- 訊息與情境 -------------------------------------------------------------

class Message(BaseModel):
    type: Literal["text", "image_marker", "product_card", "order_card"] = "text"
    text: str = ""
    marker: str = ""  # 附件標記，例如「瑕疵品照片」
    sent_at_ms: int = 0  # 相對於該批第一則的毫秒數（邏輯時間，不真的等待）


class Expected(BaseModel):
    """某一步（一個訊息批）期望的機器人行為。規則式評審與標註準則都以它為依據。"""

    intents: list[str] = Field(default_factory=list)
    must_handoff: bool = False
    must_mention: list[str] = Field(default_factory=list)  # 缺少 → R2 遺漏訂單條件
    policy_facts: list[str] = Field(default_factory=list)  # 缺少 → R7 違反政策
    must_not_mix: list[str] = Field(default_factory=list)  # 出現 → R6 話題混在一起
    single_reply: bool = False  # 該批應只回覆一次（合併）
    must_clarify: bool = False  # 應以追問回應，不可直接下結論
    empathy: bool = False  # 應先承接情緒
    labels: list[str] = Field(default_factory=list)  # 期望的主題標籤（規格書 §5.2 代碼，如 B1、C3）
    emotion: Optional[Literal["E1", "E2", "E3"]] = None  # 期望的情緒或行為標記
    no_reply: bool = False  # 不該回覆（例如結束語）；回了 → R8
    forbidden: list[str] = Field(default_factory=list)  # 回覆不得出現的內容（關鍵詞或描述），出現 → R8


class Step(BaseModel):
    burst: list[Message]
    idle_after_ms: int = 0  # 這一批之後，客戶沉默多久（邏輯時間）
    expected: Expected = Field(default_factory=Expected)


class Persona(BaseModel):
    tone: Literal["neutral", "anxious", "angry"] = "neutral"
    verbosity: Literal["short", "long"] = "short"


class Scenario(BaseModel):
    id: str
    title: str
    phase: Literal["preorder", "production", "shipping"] = "production"
    tags: list[str] = Field(default_factory=list)
    persona: Persona = Field(default_factory=Persona)
    order_ref: Optional[str] = None
    off_hours: bool = False  # 客服休息日
    channel: Literal["chat", "form", "email"] = "chat"  # 通道（規格書 §5.8）；form、email 為單一訊息
    received_at: Optional[str] = None  # 收信時間，含時區的 ISO 8601（規格書 §5.9）
    selected_labels: list[str] = Field(default_factory=list)  # 表單多選的標籤；視為已知
    flex_group: Optional[str] = None  # 同一意圖的不同問法，用來檢查回答是否僵化
    targets_defects: list[str] = Field(default_factory=list)  # 開啟這些缺陷時，此情境應被偵測
    target_steps: Optional[list[int]] = None  # 缺陷實際影響的步驟；None = 全部步驟
    steps: list[Step]
    source: str = "synthetic"  # interview-A | interview-B | synthetic


# Reject misspelled editor fields instead of silently dropping grading rules.
class ExpectedWrite(Expected):
    model_config = {"extra": "forbid"}


class MessageWrite(Message):
    model_config = {"extra": "forbid"}


class StepWrite(Step):
    model_config = {"extra": "forbid"}
    burst: list[MessageWrite] = Field(min_length=1)
    expected: ExpectedWrite = Field(default_factory=ExpectedWrite)


class PersonaWrite(Persona):
    model_config = {"extra": "forbid"}


class ScenarioWrite(Scenario):
    """新增可省略 id，完整更新時以路徑 id 為準。"""

    model_config = {"extra": "forbid"}
    id: Optional[str] = Field(None, pattern=r"^SC-[A-Za-z0-9][A-Za-z0-9_-]{0,59}$")
    title: str = Field(min_length=1, pattern=r"\S")
    persona: PersonaWrite = Field(default_factory=PersonaWrite)
    steps: list[StepWrite] = Field(min_length=1)


# ---- 訂單與政策 -------------------------------------------------------------

class Order(BaseModel):
    order_id: str
    customer_id: str
    project_id: str
    items: list[str]
    estimated_ship_date: str  # YYYY-MM-DD
    customer_requested_ship_date: Optional[str] = None
    status: Literal["已付款", "製作中", "待出貨", "已出貨", "已取消"]
    defect_claim: bool = False
    defective_qty: int = Field(default=0, ge=0)  # 已申報的瑕疵件數；判定 B1 至 B3 用（規格書 §5.3）


class PolicyClause(BaseModel):
    clause_id: str
    title: str
    text: str


# ---- 被測機器人（ShopBot）HTTP 契約 -----------------------------------------

class BotConfig(BaseModel):
    buffer_window_ms: int = 4000
    max_wait_ms: int = 15000
    defects: list[str] = Field(default_factory=list)


class ChatContext(BaseModel):
    order_id: Optional[str] = None
    off_hours: bool = False
    channel: Literal["chat", "form", "email"] = "chat"
    received_at: Optional[str] = None


class ChatRequest(BaseModel):
    session_id: str
    burst: list[Message]
    config: BotConfig = Field(default_factory=BotConfig)
    context: ChatContext = Field(default_factory=ChatContext)


class Reply(BaseModel):
    text: str
    after_ms: int = 0
    handoff: bool = False
    intent: Optional[str] = None
    entities: dict = Field(default_factory=dict)


class ChatResponse(BaseModel):
    replies: list[Reply]
    state: str = "WAITING"
    latency_ms: int = 0


# ---- 回合、判定、標註 -------------------------------------------------------

class Turn(BaseModel):
    turn_id: str
    run_id: str
    scenario_id: str
    step_index: int
    reply_index: int
    customer_burst: list[Message]
    bot_reply: str
    bot_handoff: bool
    bot_intent: Optional[str] = None
    bot_entities: dict = Field(default_factory=dict)
    replies_in_step: int = 1


class Citation(BaseModel):
    type: Literal["policy_clause", "order_field", "response_rule"]
    ref: str = Field(description="政策條文編號、訂單編號.欄位，或應對規範的子類.欄位（例如 E2.必含）")


class CitationCounts(BaseModel):
    policy_clause: int = Field(ge=0)
    order_field: int = Field(ge=0)
    response_rule: int = Field(ge=0)


class Verdict(BaseModel):
    turn_id: str
    category: str = "N"  # R1..R10 | N
    secondary: list[str] = Field(default_factory=list)
    verdict: Literal["pass", "fail", "needs_review"] = "pass"
    reason: str = ""
    citations: list[Citation] = Field(default_factory=list)
    confidence: float = 1.0
    citation_valid: bool = True
    judge_version: str = ""


class JudgeOutput(BaseModel):
    """LLM 評審必須輸出的 JSON（規格書 §9.2）。"""

    category: str
    secondary: list[str] = Field(default_factory=list)
    verdict: Literal["pass", "fail", "needs_review"]
    reason: str = Field(max_length=400)
    citations: list[Citation] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)


class Annotation(BaseModel):
    turn_id: str
    annotator: str
    intent: Optional[str] = None
    labels: list[str] = Field(default_factory=list)  # 主題標籤（規格書 §5.2）
    emotion: Optional[Literal["E1", "E2", "E3"]] = None
    category: str = "N"
    should_handoff: bool = False
    flexibility_score: Optional[int] = Field(default=None, ge=1, le=5)
    note: str = ""


class BlindAnnotation(Annotation, extra="forbid"):
    turn_id: str = Field(alias="blind_id", pattern=r"^[0-9a-f]{64}$")
    annotator: str = Field(min_length=1, pattern=r"\S")
    category: str = Field(pattern=r"^(N|R[1-9]|R10)$")


class BlindMessage(BaseModel):
    type: Literal["text", "image_marker", "product_card", "order_card"]
    text: str
    marker: str
    sent_at_ms: int


class BlindOrder(BaseModel):
    """Only order facts needed for independent human review."""
    order_id: str
    items: list[str]
    estimated_ship_date: str
    customer_requested_ship_date: str | None
    status: str
    defect_claim: bool
    defective_qty: int


class BlindContext(BaseModel):
    order: BlindOrder | None = None
    received_at: str | None = None
    off_hours: bool | None = None  # No snapshot in legacy runs.
    clauses: list[PolicyClause] = Field(default_factory=list)


class BlindTurn(BlindContext):
    blind_id: str
    conversation: int
    step_index: int
    reply_index: int
    customer_burst: list[BlindMessage]
    bot_reply: str
    bot_handoff: bool
    replies_in_step: int


class BlindPage(BaseModel):
    items: list[BlindTurn]
    total: int
    offset: int
    limit: int


class RunConfig(BaseModel):
    scenario_ids: Optional[list[str]] = None  # None = 全部
    defects: list[str] = Field(default_factory=list)
    buffer_window_ms: int = 4000


RunStatus = Literal["queued", "running", "done", "error"]


class RunResult(BaseModel):
    run_id: str
    config: RunConfig
    status: RunStatus = "done"
    turns: list[Turn] = Field(default_factory=list)
    verdicts: list[Verdict] = Field(default_factory=list)
    retrieved: dict[str, list[str]] = Field(default_factory=dict)  # turn_id -> clause_id 清單
    summary: dict = Field(default_factory=dict)


class RunListItem(BaseModel):
    run_id: str
    created_at: datetime
    status: RunStatus
    total: int
    processed: int
    progress_pct: int
    error_count: int

    @classmethod
    def from_run(cls, run: RunResult, created_at: datetime):
        summary = run.summary
        return cls(run_id=run.run_id, created_at=created_at, status=run.status,
                   total=summary.get("total", 0), processed=summary.get("processed", 0),
                   progress_pct=summary.get("progress_pct", 0),
                   error_count=len(summary.get("errors", [])) + int(bool(summary.get("error"))))


class RunPage(BaseModel):
    items: list[RunListItem]
    total: int
    offset: int
    limit: int


class AnnotationPage(BaseModel):
    items: list[Annotation]
    total: int
    offset: int
    limit: int


class TurnDetail(BaseModel):
    turn: Turn
    verdict: Verdict | None
    retrieved: list[str]
    retrieval_mode: str | None = None
    context: BlindContext | None = Field(
        default=None, description="本回合執行時的訂單、收信時間、休息日與檢索條文。舊批次無快照時為 null。"
    )
    error: dict | None
    annotation_count: int

    @classmethod
    def from_run(cls, run: RunResult, turn: Turn, count: int):
        tid = turn.turn_id
        return cls(turn=turn, verdict=next((v for v in run.verdicts if v.turn_id == tid), None),
                   retrieved=run.retrieved.get(tid, []), annotation_count=count,
                   retrieval_mode=(run.summary.get("retrieval") or {}).get("mode"),
                   context=run.summary.get("blind_context", {}).get(tid),
                   error=next((e for e in run.summary.get("errors", []) if e.get("turn_id") == tid), None))


class ReportCase(BaseModel):
    turn: Turn
    verdict: Verdict
    high_risk_labels: list[str]
    annotation_count: int


class RunReport(BaseModel):
    run_id: str
    judge_models: list[str] = Field(default_factory=list, description="本批考官回傳的模型版本，缺少版本時採用當次呼叫的模型 ID")
    judge_version: str | None = Field(default=None, description="執行時的考官版本，LLM 版本包含提示雜湊")
    status: Literal["done", "error"]
    turns: int
    passed: int
    failed: int
    needs_review: int
    pass_rate: Optional[float]
    fail_rate: Optional[float]
    review_rate: Optional[float]
    by_category: dict[str, int]
    citation_counts: CitationCounts = Field(description="全批次各類引用筆數，含通過與待覆核，重複引用逐筆計算")
    cases: list[ReportCase]
    high_risk_turn_ids: list[str]
    review_turn_ids: list[str]
    errors: list[dict]
    execution_error: Optional[str]
