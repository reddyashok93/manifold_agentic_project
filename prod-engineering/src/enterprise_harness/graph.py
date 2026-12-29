import time
import os
from dataclasses import dataclass
from typing import Callable

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import ValidationError

from .adapters import TaskLedger, UnknownWriteOutcome, make_case_tool
from .config import Settings
from .contracts import Approval, CaseRequest, Principal, Proposal, State, digest, failed
from .models import Planner


@dataclass(frozen=True)
class Context:
    settings: Settings
    principal: Principal
    planner: Planner
    ledger: TaskLedger
    # Fresh per active invocation. Human waiting time uses a separate persisted TTL.
    active_deadline: float
    clock: Callable[[], float] = time.time


def allowed(state: State, ctx: Context, permission: str) -> bool:
    return state["tenant_id"] == ctx.principal.tenant_id and permission in ctx.principal.permissions


def expired(ctx: Context) -> bool:
    return ctx.clock() >= ctx.active_deadline


def action_key(state: State) -> str:
    return f'{state["tenant_id"]}:{state["request_id"]}:{state["proposal_hash"]}'


def read_case(state: State, runtime: Runtime[Context]) -> dict:
    ctx = runtime.context
    if not allowed(state, ctx, "case:read"):
        return failed("ACCESS_DENIED", "Current identity cannot read this case")
    if expired(ctx):
        return failed("ACTIVE_DEADLINE", "Active processing deadline exceeded")
    try:
        request = CaseRequest(case_id=state["case_id"])
        evidence = make_case_tool(ctx.principal).invoke(input=request.model_dump())
    except (ValidationError, LookupError, PermissionError):
        return failed("INVALID_CASE", "Case could not be read")
    return {"evidence": evidence, "status": "ready", "audit": ["Salesforce case and SAP evidence loaded"]}


def reserve_call(state: State, runtime: Runtime[Context]) -> dict:
    ctx, settings = runtime.context, runtime.context.settings
    if expired(ctx):
        return failed("ACTIVE_DEADLINE", "Active processing deadline exceeded")
    if state["model_calls"] >= settings.max_model_calls:
        return failed("ITERATION_LIMIT", "Model proposal attempts exhausted")
    if state["reserved_tokens"] + settings.reservation_per_call > settings.total_token_budget:
        return failed("TOKEN_BUDGET", "Insufficient token reservation for another call")
    try:
        estimate = ctx.planner.estimate_input(state["evidence"])
    except (ValueError, NotImplementedError, ImportError):
        return failed("TOKEN_ESTIMATE_UNAVAILABLE", "Input token estimate unavailable")
    if estimate > settings.input_token_ceiling:
        return failed("INPUT_TOO_LARGE", "Evidence exceeds configured input ceiling")
    # A separate node commits the reservation before the model node executes.
    return {"model_calls": state["model_calls"] + 1,
            "reserved_tokens": state["reserved_tokens"] + settings.reservation_per_call,
            "input_estimate": estimate, "status": "planning", "failure": None,
            "audit": ["Reserved model call and token allowance"]}


def propose(state: State, runtime: Runtime[Context]) -> dict:
    ctx = runtime.context
    if expired(ctx):
        return failed("ACTIVE_DEADLINE", "Active processing deadline exceeded")
    try:
        result = ctx.planner.propose(state["evidence"], state["model_calls"], state["scenario"])
    except TimeoutError:
        return failed("MODEL_TIMEOUT", "Provider call timed out; no action executed", retryable=True)
    # Other SDK exceptions propagate and preserve the last checkpoint. Do not hide bugs.
    usage = state["reported_tokens"] + (result.reported_tokens or 0)
    if expired(ctx):
        return {**failed("ACTIVE_DEADLINE", "Model returned after the active deadline"), "reported_tokens": usage}
    if result.parsing_failed or result.proposal is None:
        return {"status": "planning", "reported_tokens": usage,
                "failure": {"code": "INVALID_PROPOSAL", "retryable": True,
                            "safe_message": "Structured output failed validation"},
                "audit": ["Invalid model proposal; bounded repair"]}
    if result.proposal.action == "investigate":
        return {"status": "planning", "reported_tokens": usage, "audit": ["Model requested more investigation"]}
    proposal = result.proposal.model_dump()
    return {"proposal": proposal, "proposal_hash": digest(proposal), "reported_tokens": usage,
            "status": "review", "failure": None, "audit": ["Model proposed review task"]}


def validate_proposal(state: State, runtime: Runtime[Context]) -> dict:
    ctx = runtime.context
    p = Proposal.model_validate(state["proposal"])
    case = state["evidence"]["salesforce"]
    invoice = state["evidence"]["sap"]
    if (p.case_id != case["case_id"] or p.invoice_id != invoice["invoice_id"]
            or set(p.evidence_refs) != {case["case_id"], invoice["invoice_id"]}
            or case["account_id"] != invoice["account_id"]
            or case["tenant_id"] != state["tenant_id"]):
        return failed("EVIDENCE_MISMATCH", "Proposal does not match authoritative records")
    return {"approval_expires_at": ctx.clock() + ctx.settings.approval_ttl_seconds,
            "audit": ["Deterministic evidence checks passed"]}


def approval(state: State, runtime: Runtime[Context]) -> dict:
    # Keep side effects outside this node. On resume, it runs again from the beginning.
    response = interrupt({"question": "Approve this ServiceNow review task?",
                          "proposal": state["proposal"], "proposal_hash": state["proposal_hash"],
                          "expires_at": state["approval_expires_at"]})
    ctx = runtime.context
    if not allowed(state, ctx, "task:approve"):
        return failed("APPROVAL_FORBIDDEN", "Current identity cannot approve this task")
    try:
        answer = Approval.model_validate(response)
    except ValidationError:
        return failed("INVALID_APPROVAL", "Approval response must contain a boolean and exact proposal hash")
    if ctx.clock() >= state["approval_expires_at"]:
        return failed("APPROVAL_EXPIRED", "Proposal requires a fresh review")
    if answer.proposal_hash != state["proposal_hash"]:
        return failed("STALE_APPROVAL", "Approval refers to a different proposal")
    return {"status": "approved" if answer.approved else "rejected",
            "approved_hash": answer.proposal_hash if answer.approved else "",
            "approved_by": ctx.principal.subject,
            "audit": ["Manager approved exact proposal" if answer.approved else "Manager rejected proposal"]}


def execute(state: State, runtime: Runtime[Context]) -> dict:
    ctx = runtime.context
    if expired(ctx):
        return failed("ACTIVE_DEADLINE", "Active processing deadline exceeded")
    if not allowed(state, ctx, "task:write"):
        return failed("WRITE_FORBIDDEN", "Current identity cannot create tasks")
    if (state.get("approved_hash") != digest(state["proposal"])
            or state["approved_hash"] != state["proposal_hash"]
            or ctx.clock() >= state["approval_expires_at"]):
        return failed("APPROVAL_INVALID", "An unexpired approval for this proposal is required")
    try:
        existed = ctx.ledger.lookup(action_key(state)) is not None
        receipt = ctx.ledger.create(action_key(state), state["proposal"],
                                    lose_response=state["scenario"] == "unknown_write")
        if state["scenario"] == "crash_after_commit" and not existed:
            # The task is committed. Exit before the graph saves the receipt.
            # A later recovery uses the same action key.
            os._exit(86)
    except UnknownWriteOutcome:
        return {"status": "needs_reconciliation", "failure": {
            "code": "WRITE_OUTCOME_UNKNOWN", "retryable": False,
            "safe_message": "Check remote task by action key before any new write"},
            "audit": ["Task response lost; reconciliation required"]}
    return {"status": "completed", "receipt": receipt, "failure": None,
            "audit": ["ServiceNow simulator task recorded"]}


def reconcile(state: State, runtime: Runtime[Context]) -> dict:
    ctx = runtime.context
    if not allowed(state, ctx, "task:write"):
        return failed("RECONCILE_FORBIDDEN", "Current identity cannot reconcile this task")
    receipt = ctx.ledger.lookup(action_key(state))
    if receipt is None:
        # Real APIs may have eventually consistent reads. Absence is not proof of non-commit.
        return {"audit": ["Receipt not visible; keep reconciliation status"]}
    return {"status": "completed", "receipt": receipt, "failure": None,
            "audit": ["Reconciled existing task by stable action key"]}


def choose_entry(state: State):
    # Reconciliation re-enters here. A new request starts at the case read.
    if state.get("status") == "needs_reconciliation":
        return "reconcile"
    return "read_case"


def route_after_read(state: State):
    if state["status"] == "failed":
        return "stop"
    return "reserve"


def route_after_reserve(state: State):
    if state["status"] == "failed":
        return "stop"
    return "propose"


def decide_after_propose(state: State):
    # Stop on failure, continue when the proposal is ready, otherwise reserve another call.
    if state["status"] == "failed":
        return "stop"
    if state["status"] == "review":
        return "validate"
    return "reserve"


def route_after_validate(state: State):
    if state["status"] == "failed":
        return "stop"
    return "approval"


def route_after_approval(state: State):
    if state["status"] == "approved":
        return "execute"
    return "stop"


def build_graph(checkpointer):
    builder = StateGraph(State, context_schema=Context)

    builder.add_node("read_case", read_case)
    builder.add_node("reserve", reserve_call)
    builder.add_node("propose", propose)
    builder.add_node("validate", validate_proposal)
    builder.add_node("approval", approval)
    builder.add_node("execute", execute)
    builder.add_node("reconcile", reconcile)

    builder.add_conditional_edges(START, choose_entry, {
        "reconcile": "reconcile",
        "read_case": "read_case",
    })
    builder.add_conditional_edges("read_case", route_after_read, {
        "stop": END,
        "reserve": "reserve",
    })
    builder.add_conditional_edges("reserve", route_after_reserve, {
        "stop": END,
        "propose": "propose",
    })
    builder.add_conditional_edges("propose", decide_after_propose, {
        "stop": END,
        "validate": "validate",
        "reserve": "reserve",
    })
    builder.add_conditional_edges("validate", route_after_validate, {
        "stop": END,
        "approval": "approval",
    })
    builder.add_conditional_edges("approval", route_after_approval, {
        "execute": "execute",
        "stop": END,
    })
    builder.add_edge("execute", END)
    builder.add_edge("reconcile", END)

    return builder.compile(checkpointer=checkpointer)
