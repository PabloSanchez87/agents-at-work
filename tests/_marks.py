"""Markers for the test runner (tests/run.py, policy in tests/README.md). Plain unittest and pytest ignore them.

    from _marks import slow, serial

    @slow        # over a few seconds: `tests/run.py --fast` leaves it out
    class Big(unittest.TestCase): ...

    @serial      # cannot run beside other tests (shared fixed path, port, window...): run alone, at the end
    class Shared(unittest.TestCase): ...

Both work on a class or on a single test method.
"""


def slow(obj):
    obj._my_slow = True
    return obj


def serial(obj):
    obj._my_serial = True
    return obj


def marked(test, mark):
    """Whether a test (instance) or its method carries mark ("slow" or "serial")."""
    attr = "_my_" + mark
    return bool(getattr(test, attr, False) or getattr(getattr(test, test._testMethodName, None), attr, False))
