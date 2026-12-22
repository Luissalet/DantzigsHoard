"""Opening the app must not pay for a library that only some screens need."""
import subprocess
import sys


def test_the_heavy_library_waits_until_it_is_used():
    code = """
import sys, threading
import dantzig.solver
assert not {"ortools.sat.cp_model_pb2", "pandas"} & set(sys.modules), "read on import"
broken = []
def use():
    try:
        from dantzig.solver import cp_model
        cp_model.CpModel()
    except Exception as error:
        broken.append(error)
threads = [threading.Thread(target=use) for _ in range(6)]
[t.start() for t in threads]; [t.join() for t in threads]
assert not broken, broken
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
