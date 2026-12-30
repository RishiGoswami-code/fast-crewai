"""AcceleratedTaskExecutor needs its Python state on the native path too (#67).

Tests here avoid the extension's name: conftest.py skips any test whose id contains
it when the extension is not built, and the fake executors must run then too.
"""

import asyncio

import pytest

from fast_crewai import tasks as tasks_module

EMPTY_STATS = {
    "tasks_scheduled": 0,
    "tasks_completed": 0,
    "tasks_failed": 0,
    "total_execution_time_ms": 0,
}


class FakeRustExecutor:
    """Knows no tasks, so mark_* raise ValueError as the Rust executor does."""

    def clear(self):
        pass

    def _unknown(self, task_id, *args):
        raise ValueError(f"Task '{task_id}' not found")

    mark_started = mark_completed = mark_failed = _unknown


class BrokenRustExecutor:
    """Raises RuntimeError from every method, as a poisoned Rust lock does."""

    def _fail(self, *args):
        raise RuntimeError("Lock error")

    register_task = get_ready_tasks = get_execution_order = _fail
    mark_started = mark_completed = mark_failed = _fail
    get_stats = clear = _fail


def _use_fake(monkeypatch, fake):
    monkeypatch.setattr(tasks_module, "_RUST_AVAILABLE", True)
    monkeypatch.setattr(tasks_module, "_RustTaskExecutor", fake, raising=False)


def _rust_path_executor():
    executor = tasks_module.AcceleratedTaskExecutor(use_rust=True)
    assert executor._use_rust
    assert executor.implementation == "rust"
    return executor


@pytest.fixture(
    params=[
        "fake",
        pytest.param(
            "extension",
            marks=pytest.mark.skipif(
                not tasks_module._RUST_AVAILABLE, reason="Rust extension not built"
            ),
        ),
    ]
)
def rust_executor(request, monkeypatch):
    if request.param == "fake":
        _use_fake(monkeypatch, FakeRustExecutor)
    return _rust_path_executor()


@pytest.fixture
def broken_executor(monkeypatch):
    _use_fake(monkeypatch, BrokenRustExecutor)
    return _rust_path_executor()


def test_clear(rust_executor):
    rust_executor.clear()
    assert rust_executor._use_rust


def test_execute_task(rust_executor):
    async def main():
        return await rust_executor.execute_task(lambda: 1)

    assert asyncio.run(main()) == 1
    assert rust_executor._active_tasks == 0


@pytest.mark.parametrize(
    "method,args",
    [("mark_started", ()), ("mark_completed", ()), ("mark_failed", ("boom",))],
)
def test_mark_unknown_task_raises_value_error(rust_executor, method, args):
    with pytest.raises(ValueError, match="'unknown' not found"):
        getattr(rust_executor, method)("unknown", *args)
    # A bad task id is the caller's mistake, so the Rust path stays in use.
    assert rust_executor._use_rust


def test_register_task_falls_back_to_python(broken_executor):
    broken_executor.register_task("a", [])
    assert not broken_executor._use_rust
    broken_executor.mark_started("a")
    broken_executor.mark_completed("a", "done")
    assert broken_executor.get_result("a") == "done"
    assert broken_executor.get_stats() == {
        **EMPTY_STATS,
        "tasks_scheduled": 1,
        "tasks_completed": 1,
    }


@pytest.mark.parametrize("method", ["get_ready_tasks", "get_execution_order"])
def test_queries_fall_back_to_python(broken_executor, method):
    assert getattr(broken_executor, method)() == []
    assert not broken_executor._use_rust


@pytest.mark.parametrize(
    "method,args",
    [("mark_started", ()), ("mark_completed", ()), ("mark_failed", ("boom",))],
)
def test_mark_methods_fall_back_to_python(broken_executor, method, args):
    # The Python fallback has no such task either, so it reports that.
    with pytest.raises(ValueError, match="'unknown' not found"):
        getattr(broken_executor, method)("unknown", *args)
    assert not broken_executor._use_rust


def test_get_stats_and_clear_survive_an_error(broken_executor):
    assert broken_executor.get_stats() == EMPTY_STATS
    broken_executor.clear()
    assert broken_executor.get_stats() == EMPTY_STATS
