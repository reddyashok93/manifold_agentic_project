import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from pydantic import ValidationError
from enterprise_harness.adapters import TaskLedger, make_case_tool
from enterprise_harness.config import Settings
from enterprise_harness.contracts import DIRECTORY
from enterprise_harness.graph import Context, build_graph
from enterprise_harness.models import FakePlanner, ModelResult

@pytest.fixture
def app(tmp_path):
    ctx = Context(Settings(_env_file=None, data_dir=tmp_path), DIRECTORY['analyst'],
                  FakePlanner(), TaskLedger(tmp_path / 'tasks.db'), 1060, clock=lambda: 1000)
    return build_graph(InMemorySaver()), ctx

def seed(scenario='happy'):
    return dict(schema_version=1, request_id='request-1', tenant_id='acme-in', case_id='SF-1042',
                scenario=scenario, status='new', model_calls=0, reserved_tokens=0, reported_tokens=0, audit=[])

def config():
    return {'configurable': {'thread_id': 'test'}, 'recursion_limit': 32}

def resume(graph, ctx, first, **override):
    reply = {'approved': True, 'proposal_hash': first['proposal_hash'], **override}
    return graph.invoke(Command(resume=reply), config(), context=replace(ctx, principal=DIRECTORY['manager']))

def test_pause_then_approve(app):
    graph, ctx = app
    first = graph.invoke(seed(), config(), context=ctx)
    assert '__interrupt__' in first and ctx.ledger.all() == []
    final = resume(graph, ctx, first)
    assert final['status'] == 'completed' and len(ctx.ledger.all()) == 1
    assert final['reported_tokens'] == 240

def test_reject_has_no_side_effect(app):
    graph, ctx = app
    first = graph.invoke(seed(), config(), context=ctx)
    assert resume(graph, ctx, first, approved=False)['status'] == 'rejected'
    assert ctx.ledger.all() == []

@pytest.mark.parametrize('actor', ['viewer', 'outsider'])
def test_access_denied_before_model(app, actor):
    graph, ctx = app
    result = graph.invoke(seed(), config(), context=replace(ctx, principal=DIRECTORY[actor]))
    assert result['failure']['code'] == 'ACCESS_DENIED' and result['model_calls'] == 0

def test_tool_args_cannot_choose_tenant():
    with pytest.raises(ValidationError):
        make_case_tool(DIRECTORY['analyst']).invoke({'case_id': 'SF-1042', 'tenant_id': 'other-co'})

def test_malformed_repairs_with_charged_attempt(app):
    graph, ctx = app
    first = graph.invoke(seed('malformed'), config(), context=ctx)
    assert (first['model_calls'], first['reserved_tokens'], first['reported_tokens']) == (2, 4000, 480)
    assert resume(graph, ctx, first)['status'] == 'completed'

def test_loop_limit(app):
    graph, ctx = app
    result = graph.invoke(seed('loop'), config(), context=ctx)
    assert result['failure']['code'] == 'ITERATION_LIMIT'
    assert result['model_calls'] == 3 and result['reserved_tokens'] == 6000
    assert not ctx.ledger.all()

def test_token_budget(app):
    graph, ctx = app
    ctx = replace(ctx, settings=ctx.settings.model_copy(update={'total_token_budget': 2000}))
    result = graph.invoke(seed('loop'), config(), context=ctx)
    assert result['failure']['code'] == 'TOKEN_BUDGET' and result['model_calls'] == 1

def test_input_ceiling(app):
    graph, ctx = app
    ctx = replace(ctx, settings=ctx.settings.model_copy(update={'input_token_ceiling': 100}))
    result = graph.invoke(seed(), config(), context=ctx)
    assert result['failure']['code'] == 'INPUT_TOO_LARGE' and result['model_calls'] == 0

def test_active_deadline(app):
    graph, ctx = app
    result = graph.invoke(seed(), config(), context=replace(ctx, active_deadline=999))
    assert result['failure']['code'] == 'ACTIVE_DEADLINE'

def test_timeout_is_typed(app):
    graph, ctx = app
    result = graph.invoke(seed('timeout'), config(), context=ctx)
    assert result['failure']['code'] == 'MODEL_TIMEOUT'
    assert result['failure']['retryable'] and result['reserved_tokens'] == 2000

def test_business_validation(app):
    graph, ctx = app
    result = graph.invoke(seed('wrong_invoice'), config(), context=ctx)
    assert result['failure']['code'] == 'EVIDENCE_MISMATCH' and not ctx.ledger.all()

@pytest.mark.parametrize('reply,code', [({'approved': 'yes'}, 'INVALID_APPROVAL'),
                                       ({'proposal_hash': 'a'*64}, 'STALE_APPROVAL')])
def test_untrusted_approval(app, reply, code):
    graph, ctx = app
    first = graph.invoke(seed(), config(), context=ctx)
    assert resume(graph, ctx, first, **reply)['failure']['code'] == code
    assert not ctx.ledger.all()

def test_approver_comes_from_context(app):
    graph, ctx = app
    first = graph.invoke(seed(), config(), context=ctx)
    result = graph.invoke(Command(resume={'approved': True, 'proposal_hash': first['proposal_hash']}), config(), context=ctx)
    assert result['failure']['code'] == 'APPROVAL_FORBIDDEN'

def test_approval_expiry(app):
    graph, ctx = app
    first = graph.invoke(seed(), config(), context=ctx)
    later = replace(ctx, clock=lambda: 2000, active_deadline=2060)
    assert resume(graph, later, first)['failure']['code'] == 'APPROVAL_EXPIRED'

def test_unknown_write_reconciliation(app):
    graph, ctx = app
    first = graph.invoke(seed('unknown_write'), config(), context=ctx)
    assert resume(graph, ctx, first)['status'] == 'needs_reconciliation'
    assert len(ctx.ledger.all()) == 1
    final = graph.invoke({'status': 'needs_reconciliation'}, config(), context=replace(ctx, principal=DIRECTORY['manager']))
    assert final['status'] == 'completed' and len(ctx.ledger.all()) == 1

def test_idempotency_payload_guard(tmp_path):
    ledger = TaskLedger(tmp_path / 'tasks.db')
    receipt = ledger.create('key', {'summary': 'first'})
    assert ledger.create('key', {'summary': 'first'}) == receipt
    with pytest.raises(ValueError):
        ledger.create('key', {'summary': 'different'})

def test_recursion_limit_is_independent(app):
    graph, ctx = app
    with pytest.raises(GraphRecursionError):
        graph.invoke(seed(), {**config(), 'recursion_limit': 1}, context=ctx)

def test_missing_usage_retains_reservation(app):
    graph, ctx = app
    class NoUsage(FakePlanner):
        def propose(self, evidence, attempt, scenario):
            result = super().propose(evidence, attempt, scenario)
            return ModelResult(result.proposal, None)
    first = graph.invoke(seed(), config(), context=replace(ctx, planner=NoUsage()))
    assert first['reserved_tokens'] == 2000 and first['reported_tokens'] == 0

def test_config_fails_fast():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, max_model_calls=0)

def cli(tmp_path, *args):
    env = {**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src'),
           'HARNESS_PROVIDER': 'fake', 'HARNESS_DATA_DIR': str(tmp_path)}
    return subprocess.run([sys.executable, '-m', 'enterprise_harness.cli', *args], env=env,
                          capture_output=True, text=True, timeout=20)

def test_resume_in_separate_process(tmp_path):
    assert cli(tmp_path, 'start', '--thread', 'restart').returncode == 0
    denied = cli(tmp_path, 'status', '--thread', 'restart', '--actor', 'outsider')
    assert denied.returncode != 0 and 'ACCESS_DENIED' in denied.stderr
    result = cli(tmp_path, 'resume', '--thread', 'restart', '--actor', 'manager')
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['status'] == 'completed'

def test_crash_after_commit(tmp_path):
    assert cli(tmp_path, 'start', '--thread', 'crash', '--scenario', 'crash_after_commit').returncode == 0
    assert cli(tmp_path, 'resume', '--thread', 'crash', '--actor', 'manager').returncode == 86
    recovered = cli(tmp_path, 'recover', '--thread', 'crash', '--actor', 'manager')
    assert recovered.returncode == 0, recovered.stderr
    assert json.loads(recovered.stdout)['status'] == 'completed'
    assert len(TaskLedger(tmp_path / 'tasks.sqlite').all()) == 1

def test_ledger_inspection_is_tenant_scoped(tmp_path):
    ledger = TaskLedger(tmp_path / 'tasks.sqlite')
    ledger.create('acme-in:request:hash', {'summary': 'private task'})
    outsider = cli(tmp_path, 'ledger', '--actor', 'outsider')
    assert outsider.returncode == 0
    assert json.loads(outsider.stdout) == []


def test_live_model_factory_contract_without_network(monkeypatch):
    import enterprise_harness.models as models
    from langchain_core.messages import AIMessage
    from enterprise_harness.contracts import Proposal
    captured = {}
    proposal = Proposal(action='create_review_task', case_id='SF-1042', invoice_id='SAP-8841',
                        summary='Review the duplicate renewal charge.', evidence_refs=['SF-1042', 'SAP-8841'])
    class StubModel:
        def with_structured_output(self, schema, include_raw):
            assert schema is Proposal and include_raw is True
            return self
        def get_num_tokens_from_messages(self, messages):
            return 123
        def invoke(self, messages):
            return {'raw': AIMessage(content='', usage_metadata={'input_tokens': 100, 'output_tokens': 20, 'total_tokens': 120}),
                    'parsed': proposal, 'parsing_error': None}
    def factory(**kwargs):
        captured.update(kwargs)
        return StubModel()
    monkeypatch.setattr(models, 'init_chat_model', factory)
    planner = models.make_planner(Settings(_env_file=None, provider='openai'))
    assert planner.estimate_input({}) == 123
    assert planner.propose({}, 1, 'happy').reported_tokens == 120
    assert captured['max_retries'] == 0 and captured['timeout'] == 10
