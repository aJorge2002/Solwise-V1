"""Run targeted regressions against isolated in-memory mutants; keep production files unchanged."""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path('C:/Users/ajorg/Solwise V2')
TARGETS = {
    'duplicate': 'tests/test_chat_calculations.py::test_duplicate_operand_and_model_supplied_result_are_rejected',
    'currency': 'tests/test_chat_calculations.py::test_overlapping_sources_cross_period_and_zero_denominator_are_refused',
    'period': 'tests/test_chat_calculations.py::test_overlapping_sources_cross_period_and_zero_denominator_are_refused',
    'overlap': 'tests/test_chat_calculations.py::test_overlapping_sources_cross_period_and_zero_denominator_are_refused',
    'denominator': 'tests/test_chat_calculations.py::test_overlapping_sources_cross_period_and_zero_denominator_are_refused',
    'rounding': str(HERE / 'test_rounding_contract.py'),
    'binding_period': 'tests/test_sol_bound.py::test_sol_rejects_wrong_metric_period_and_sign_with_valid_numbers',
    'binding_currency': 'tests/test_chat_calculations.py::test_report_chat_rejects_a_known_number_in_the_wrong_period_or_currency',
    'binding_metric': 'tests/test_sol_bound.py::test_sol_rejects_wrong_metric_period_and_sign_with_valid_numbers',
}
results = []
for mutation, target in TARGETS.items():
    env = dict(os.environ)
    env['SOLWISE_CONTINUATION_MUTATION'] = mutation
    env['PYTHONPATH'] = os.pathsep.join((str(HERE), str(ROOT / 'src'), str(ROOT / 'tests')))
    result = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-p', 'mutation_plugin', target],
                            cwd=ROOT, env=env, capture_output=True, text=True)
    caught = result.returncode == 1 and 'AssertionError' in result.stdout
    results.append({'mutation': mutation, 'caught': caught, 'exit_code': result.returncode})
    (HERE / ('mutation-' + mutation + '.log')).write_text(result.stdout + result.stderr, encoding='utf-8')
    print(mutation + ': ' + ('caught' if caught else 'NOT VERIFIED'), flush=True)
(HERE / 'mutation-results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
raise SystemExit(0 if all(r['caught'] for r in results) else 1)
