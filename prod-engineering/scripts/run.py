"""Operator commands for the billing workflow.

Scenarios use the local adapters. This script selects a run directory,
prints source excerpts, and summarizes CLI results.
"""
import ast
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

CODE = Path(__file__).resolve().parents[1]
POINTER = CODE / '.local' / 'current.json'
SCENARIOS = {'case': 'happy', 'restart': 'happy', 'rejection': 'happy', 'malformed': 'malformed',
             'wrong-invoice': 'wrong_invoice', 'loop': 'loop', 'one-call': 'loop',
             'budget': 'loop', 'timeout': 'timeout', 'crash': 'crash_after_commit',
             'unknown': 'unknown_write'}


def load():
    if not POINTER.exists():
        raise SystemExit('Run ./scripts/run.sh prepare first.')
    return json.loads(POINTER.read_text())


def save(data):
    POINTER.parent.mkdir(parents=True, exist_ok=True)
    temporary = POINTER.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2))
    temporary.replace(POINTER)


def environment(data, overrides=None):
    # Keep this run on its own settings. Ignore unrelated HARNESS_ values from the shell.
    env = {k: v for k, v in os.environ.items() if not k.startswith('HARNESS_')}
    defaults = {'PROVIDER': 'fake', 'MODEL': 'gpt-5.4-mini', 'DATA_DIR': data['data_dir'],
                'MAX_MODEL_CALLS': '3', 'INPUT_TOKEN_CEILING': '1600', 'OUTPUT_TOKENS': '400',
                'TOTAL_TOKEN_BUDGET': '6000', 'CALL_TIMEOUT_SECONDS': '10',
                'ACTIVE_RUN_SECONDS': '60', 'APPROVAL_TTL_SECONDS': '900'}
    env.update({'HARNESS_' + k: v for k, v in defaults.items()})
    env.update(overrides or {})
    env['LANGSMITH_TRACING'] = 'false'
    return env


def invoke(data, *args, overrides=None, expected_failure=None):
    result = subprocess.run([sys.executable, '-m', 'enterprise_harness.cli', *args],
                            cwd=CODE, env=environment(data, overrides), capture_output=True, text=True)
    if result.returncode == 86:
        print('EXPECTED PROCESS EXIT: 86')
        print('The task committed in the task store. The graph did not save its receipt.')
        print('Next: ./scripts/run.sh ledger crash')
        print('Then: ./scripts/run.sh recover crash')
        return None
    if result.returncode:
        if expected_failure and expected_failure in result.stderr:
            if expected_failure == 'max_model_calls':
                print('EXPECTED VALIDATION FAILURE: max_model_calls must be at least 1.')
            else:
                print('EXPECTED REFUSAL:', result.stderr.strip().splitlines()[-1])
            return None
        print(result.stderr.strip() or result.stdout.strip())
        raise SystemExit(result.returncode)
    try:
        return json.JSONDecoder().raw_decode(result.stdout.lstrip())[0]
    except json.JSONDecodeError:
        print(result.stdout.strip())
        return None


def state_for(data, role):
    if role not in data['threads']:
        raise SystemExit(f'Run ./scripts/run.sh {role} first.')
    return invoke(data, 'status', '--thread', data['threads'][role], '--actor', 'manager')['state']


def summary(result, role):
    if result is None:
        return
    state = result.get('state', result)
    print('RUN:', role)
    paused = '__interrupt__' in result or 'approval' in result.get('next', [])
    print('status:', state.get('status'), '(paused for manager approval)' if paused else '')
    print('model_calls:', state.get('model_calls'))
    print('reserved_tokens:', state.get('reserved_tokens'))
    print('reported_tokens:', state.get('reported_tokens'))
    if state.get('proposal'):
        p = state['proposal']
        print('proposal:', p['action'], '/', p['case_id'], '/', p['invoice_id'])
        print('summary:', p['summary'])
    if state.get('approved_by'):
        print('approved_by:', state['approved_by'])
    if state.get('receipt'):
        print('task_id:', state['receipt']['task_id'])
    if state.get('failure'):
        print('failure:', state['failure']['code'])
        print('retryable:', state['failure']['retryable'])
    if 'next' in result:
        print('next:', ', '.join(result['next']) or '(no pending node)')


def show(module, symbol):
    path = CODE / 'src' / 'enterprise_harness' / (module + '.py')
    if not path.exists():
        raise SystemExit('Module not found. Use config, contracts, models, graph, adapters, or cli.')
    text = path.read_text(); tree = ast.parse(text); nodes = tree.body
    target = None
    for part in symbol.split('.'):
        target = next((n for n in nodes if getattr(n, 'name', None) == part or
                       (isinstance(n, ast.Assign) and any(getattr(t, 'id', None) == part for t in n.targets))), None)
        if target is None:
            raise SystemExit(f'Symbol not found: {module}.{symbol}')
        nodes = getattr(target, 'body', [])
    print(f'FILE: src/enterprise_harness/{module}.py    FIND: {symbol}')
    for number, line in enumerate(text.splitlines()[target.lineno-1:target.end_lineno], target.lineno):
        print(f'{number:>3}  {line}')


def main():
    args = sys.argv[1:]
    command = args[0] if args else 'help'
    if command == 'prepare':
        try:
            import langgraph, langchain, pydantic_settings
        except ImportError as exc:
            raise SystemExit(f'Missing dependency: {exc}. Install with pip install -e ".[dev]" in a virtual environment.')
        run_id = uuid.uuid4().hex[:8]
        data = {'data_dir': str(CODE / '.local' / 'runs' / run_id), 'threads': {}}
        save(data)
        print('READY: local model and Salesforce/SAP/ServiceNow records')
        print('A new run directory is active. Earlier runs remain on disk.')
        print('Python:', sys.executable)
        print('LangGraph:', importlib.metadata.version('langgraph'))
        print('Next: ./scripts/run.sh case')
        return
    if command == 'show':
        if len(args) != 3: raise SystemExit('Usage: ./scripts/run.sh show graph reserve_call')
        show(args[1], args[2]); return
    if command == 'repo':
        print('contracts.py  accepted input, proposal, approval, failure, and durable state')
        print('config.py     non-secret settings and startup validation')
        print('models.py     local and live model adapters')
        print('adapters.py   case reads and task storage')
        print('graph.py      orchestration, business checks, approval, execution, recovery')
        print('cli.py        dependency construction and start/resume/recover commands')
        return
    if command == 'strict-approval':
        from pydantic import ValidationError
        from enterprise_harness.contracts import Approval
        try: Approval.model_validate({'approved': 'yes', 'proposal_hash': 'a'*64})
        except ValidationError:
            print('INPUT: approved="yes"')
            print('REJECTED: approved must be a real boolean, not a string.')
        return
    if command == 'help':
        print('Prepare: prepare. Read source: repo, show MODULE SYMBOL. Settings: settings, invalid-config.')
        print('Scenarios:', ', '.join(SCENARIOS))
        print('Continue: approve ROLE, reject ROLE, inspect ROLE, ledger ROLE, recover ROLE, reconcile ROLE, deny ROLE.')
        print('Validate: strict-approval, tests. Commands use the local adapters.')
        return
    data = load()
    if command in SCENARIOS:
        thread = command + '-' + uuid.uuid4().hex[:6]
        data['threads'][command] = thread; save(data)
        overrides = {'HARNESS_MAX_MODEL_CALLS': '1'} if command == 'one-call' else (
            {'HARNESS_TOTAL_TOKEN_BUDGET': '2000'} if command == 'budget' else {})
        summary(invoke(data, 'start', '--thread', thread, '--scenario', SCENARIOS[command], overrides=overrides), command)
    elif command in ['approve', 'reject', 'inspect', 'recover', 'reconcile', 'deny']:
        role = args[1] if len(args) > 1 else 'case'
        if role not in data['threads']: raise SystemExit(f'Run ./scripts/run.sh {role} first.')
        thread = data['threads'][role]
        if command == 'deny':
            invoke(data, 'status', '--thread', thread, '--actor', 'outsider', expected_failure='ACCESS_DENIED'); return
        operation = {'approve': 'resume', 'reject': 'resume', 'inspect': 'status'}.get(command, command)
        extra = ['--decision', 'reject'] if command == 'reject' else []
        summary(invoke(data, operation, '--thread', thread, '--actor', 'manager', *extra), role)
    elif command == 'ledger':
        role = args[1] if len(args) > 1 else None
        rows = invoke(data, 'ledger', '--actor', 'manager')
        if role:
            state = state_for(data, role)
            rows = [r for r in rows if ':' + state['request_id'] + ':' in r['action_key']]
        print('Tasks' + (f' for {role}' if role else '') + ':', len(rows))
        for row in rows: print('task_id:', row['task_id'])
    elif command == 'settings':
        settings = invoke(data, 'config')
        for key in ['provider','max_model_calls','input_token_ceiling','output_tokens','total_token_budget',
                    'call_timeout_seconds','active_run_seconds','approval_ttl_seconds']:
            print(f'{key}: {settings[key]}')
    elif command == 'invalid-config':
        invoke(data, 'config', overrides={'HARNESS_MAX_MODEL_CALLS': '0'}, expected_failure='max_model_calls')
    elif command == 'tests':
        raise SystemExit(subprocess.run([sys.executable,'-m','pytest','-q'], cwd=CODE, env=environment(data)).returncode)
    else:
        raise SystemExit('Unknown command. Run ./scripts/run.sh help.')

if __name__ == '__main__': main()
