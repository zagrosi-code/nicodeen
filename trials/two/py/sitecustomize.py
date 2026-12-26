import builtins
for name in ('ok', 'list_', 'one', 'show'): setattr(builtins, name, lambda *a, **k: None)
