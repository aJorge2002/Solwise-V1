"""In-memory mutants only. Never rewrites the application source."""
import decimal
import inspect
import os


def pytest_sessionstart(session):
    mutation = os.environ['SOLWISE_CONTINUATION_MUTATION']
    if mutation.startswith('binding_'):
        from gambit.insights import chat
        module, name = chat, 'bound'
        replacements = {
            'binding_period': ('        if own_period:\n', '        if False:\n'),
            'binding_currency': ("        if kind == 'money':\n", '        if False:\n'),
            'binding_metric': ('        if spots:\n', '        if False:\n'),
        }
    else:
        from gambit.insights import calculations
        module, name = calculations, 'calculate'
        replacements = {
            'duplicate': (' or len(set(operands)) != len(operands)', ''),
            'currency': ("r.get('_currency') != currency or ", ''),
            'period': (" or r.get('period') != period", ''),
            'overlap': ("    if op in ('sum', 'average'):\n", '    if False:\n'),
            'denominator': ("else first) <= 0:", "else first) == 0:"),
        }
    source = inspect.getsource(getattr(module, name))
    namespace = dict(module.__dict__)
    if mutation == 'rounding':
        namespace['ROUND_HALF_EVEN'] = decimal.ROUND_DOWN
    else:
        old, new = replacements[mutation]
        if source.count(old) != 1:
            raise RuntimeError('Mutation target is not unique: ' + mutation)
        source = source.replace(old, new)
    exec(compile(source, '<in-memory-mutant:' + mutation + '>', 'exec'), namespace)
    setattr(module, name, namespace[name])
