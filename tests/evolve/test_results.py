"""Tests for evolve.results (B2): reading B1's run output and summarizing it.

Run from the repo root:
    python -m uv run pytest tests/evolve/test_results.py -v
"""

import json
from pathlib import Path

import pytest

from evolve.results import (
    EvaluationResult,
    ResultsError,
    TaskRun,
    combine_repeats,
    load_run_dir,
    merge_reruns,
    parse_report_name,
    result_from_reports,
    task_run_from_report,
)


def report(task_id="task_01", outcome="passed", split="train", **changes):
    passed = outcome == "passed"
    data = {
        "schema_version": 1,
        "run_id": "run-1",
        "task_id": task_id,
        "candidate_id": "candidate-000",
        "split": split,
        "outcome": outcome,
        "passed": passed,
        "score": 1.0 if passed else 0.0,
        "tokens": 1000,
        "steps": 5,
        "time_seconds": 12.5,
        "failure_reason": None if passed else f"{outcome} reason",
        "trajectory_ref": f"bench/runs/run-1/trajectories/{task_id}.jsonl",
    }
    data.update(changes)
    return data


def run(task_id, repeat, outcome="passed", **changes):
    passed = outcome == "passed"
    values = {
        "task_id": task_id,
        "repeat": repeat,
        "outcome": outcome,
        "passed": passed,
        "tokens": 100,
        "steps": 3,
        "time_seconds": 1.0,
        "failure_reason": None if passed else "boom",
    }
    values.update(changes)
    return TaskRun(**values)


def write_run_dir(root: Path, reports: dict[str, dict], finished=True, summary=None) -> Path:
    (root / "reports").mkdir(parents=True)
    for name, content in reports.items():
        (root / "reports" / name).write_text(json.dumps(content), encoding="utf-8")
    if summary is not None:
        (root / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    elif finished:
        infra_count = sum(report.get("outcome") in ("error", "timeout") for report in reports.values())
        (root / "summary.json").write_text(
            json.dumps({"finished_at": "2026-11-20T10:00:00Z", "error_or_timeout": infra_count}),
            encoding="utf-8",
        )
    return root


# --- file names --------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("task_01__r1.json", ("task_01", 1)),
        ("train-008-semver-sorter__r12.json", ("train-008-semver-sorter", 12)),
        ("x__r0.json", ("x", 0)),
        ("task_01.json", ("task_01", 1)),  # a --repeat 1 run has no suffix: repeat 1
        ("train-012-http-status-summary.json", ("train-012-http-status-summary", 1)),
    ],
)
def test_parse_report_name(name, expected):
    assert parse_report_name(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        "task__r.json",  # suffix without a number
        "task__rX.json",
        "__r1.json",  # empty task id
        ".json",
        "t__r1.txt",  # not a .json file
        "a__r2__r3.json",  # task ids never contain "__", so this is malformed
        "task",
    ],
)
def test_bad_report_names_are_rejected(name):
    with pytest.raises(ResultsError):
        parse_report_name(name)


# --- one report --------------------------------------------------------------


def test_a_valid_report_becomes_a_task_run():
    task_run, split = task_run_from_report(report(), repeat=2)
    assert split == "train"
    assert (task_run.task_id, task_run.repeat, task_run.passed) == ("task_01", 2, True)
    assert task_run.failure_reason is None and not task_run.infra


@pytest.mark.parametrize("outcome", ["failed", "error", "timeout"])
def test_non_passing_outcomes(outcome):
    task_run, _ = task_run_from_report(report(outcome=outcome), repeat=1)
    assert task_run.passed is False
    assert task_run.infra == (outcome != "failed")
    assert task_run.failure_reason


@pytest.mark.parametrize(
    "change",
    [
        {"task_id": ""},
        {"task_id": 5},
        {"split": "test"},
        {"outcome": "maybe"},
        {"passed": False},
        {"passed": "yes"},
        {"tokens": -1},
        {"tokens": 1.5},
        {"tokens": True},
        {"tokens": None},
        {"steps": -2},
        {"time_seconds": -1},
        {"time_seconds": "fast"},
        {"time_seconds": True},
        {"failure_reason": "should be null when passed"},
    ],
)
def test_bad_passing_reports_are_rejected(change):
    with pytest.raises(ResultsError):
        task_run_from_report(report(**change), repeat=1)


@pytest.mark.parametrize("bad_reason", [None, "", 5])
def test_failures_need_a_reason(bad_reason):
    with pytest.raises(ResultsError):
        task_run_from_report(report(outcome="failed", failure_reason=bad_reason), repeat=1)


def test_missing_fields_and_non_objects_are_rejected():
    for junk in (None, [], "x"):
        with pytest.raises(ResultsError):
            task_run_from_report(junk, repeat=1)
    for key in ("task_id", "split", "outcome", "passed", "tokens", "steps", "time_seconds"):
        broken = report()
        del broken[key]
        with pytest.raises(ResultsError):
            task_run_from_report(broken, repeat=1)


def test_extra_fields_in_a_report_are_ignored():
    task_run_from_report(report(extra_field="anything", run_id="r"), repeat=1)


# --- EvaluationResult --------------------------------------------------------


def make_result():
    return EvaluationResult(
        (
            run("a", 1), run("a", 2), run("a", 3, "failed"),
            run("b", 1), run("b", 2, "error"), run("b", 3, "timeout"),
            run("c", 1, "failed"), run("c", 2, "failed"), run("c", 3, "failed"),
        )
    )


def test_totals_and_rates_use_outcomes_not_scores():
    result = make_result()
    assert result.n_runs == 9
    assert result.total_passes == 3
    assert result.pass_rate == pytest.approx(3 / 9)
    assert len(result.infra_runs) == 2
    assert result.completed_pass_rate == pytest.approx(3 / 7)  # errors and timeouts excluded


def test_completed_pass_rate_is_none_when_everything_errored():
    result = EvaluationResult((run("a", 1, "error"), run("a", 2, "timeout")))
    assert result.completed_pass_rate is None
    assert result.pass_rate == 0


def test_per_task_counts_and_grouping():
    result = make_result()
    assert result.passes_by_task() == {"a": 2, "b": 1, "c": 0}
    assert result.task_ids == ("a", "b", "c")
    assert result.repeats() == 3
    assert [r.repeat for r in result.runs_by_task()["a"]] == [1, 2, 3]


def test_uneven_repeats_are_detected():
    result = EvaluationResult((run("a", 1), run("a", 2), run("b", 1)))
    with pytest.raises(ResultsError):
        result.repeats()


def test_task_tokens_exclude_nothing_and_include_everything():
    assert make_result().task_tokens == 900


def test_duplicate_task_runs_are_rejected():
    with pytest.raises(ResultsError):
        EvaluationResult((run("a", 1), run("a", 1)))


def test_an_empty_complete_result_is_rejected_but_an_incomplete_one_is_allowed():
    with pytest.raises(ResultsError):
        EvaluationResult(())
    assert EvaluationResult((), complete=False).n_runs == 0


def test_bad_split_is_rejected():
    with pytest.raises(ResultsError):
        EvaluationResult((run("a", 1),), split="dev")


# --- building from reports ---------------------------------------------------


def test_result_from_in_memory_reports_and_combining_repeats():
    one = result_from_reports([report("a"), report("b", "failed")], repeat=1, source="s1")
    two = result_from_reports([report("a"), report("b")], repeat=2, source="s2")
    combined = combine_repeats([one, two], source="both")
    assert combined.source == "both"
    assert combined.repeats() == 2
    assert combined.passes_by_task() == {"a": 2, "b": 1}


def test_mixed_splits_are_rejected():
    with pytest.raises(ResultsError):
        result_from_reports([report("a"), report("b", split="heldout")], repeat=1)
    train = result_from_reports([report("a")], repeat=1)
    held = result_from_reports([report("a", split="heldout")], repeat=2)
    with pytest.raises(ResultsError):
        combine_repeats([train, held])


def test_combining_nothing_is_rejected():
    with pytest.raises(ResultsError):
        combine_repeats([])


# --- reading a run directory -------------------------------------------------


def test_a_complete_run_directory_is_loaded(tmp_path):
    reports = {
        "task_01__r1.json": report("task_01"),
        "task_01__r2.json": report("task_01", "failed"),
        "task_02__r1.json": report("task_02"),
        "task_02__r2.json": report("task_02"),
    }
    result = load_run_dir(write_run_dir(tmp_path / "run", reports))
    assert result.complete and result.split == "train"
    assert result.repeats() == 2
    assert result.passes_by_task() == {"task_01": 1, "task_02": 2}
    assert result.source.endswith("run")


def test_a_repeat_1_run_with_no_suffix_is_loaded_as_repeat_one(tmp_path):
    reports = {"task_01.json": report("task_01"), "task_02.json": report("task_02", "failed")}
    result = load_run_dir(write_run_dir(tmp_path / "run", reports))
    assert result.complete and result.repeats() == 1
    assert sorted(r.repeat for r in result.runs) == [1, 1]
    assert result.passes_by_task() == {"task_01": 1, "task_02": 0}


def test_mixing_the_suffixed_and_unsuffixed_form_for_the_same_task_is_an_error(tmp_path):
    reports = {"task_01.json": report("task_01"), "task_01__r1.json": report("task_01")}
    with pytest.raises(ResultsError):
        load_run_dir(write_run_dir(tmp_path / "run", reports))


def test_a_file_whose_task_id_does_not_match_its_unsuffixed_name_is_an_error(tmp_path):
    root = write_run_dir(tmp_path / "run", {"oops.json": report("task_01")})
    with pytest.raises(ResultsError):
        load_run_dir(root)


def test_a_run_without_summary_json_is_no_evidence(tmp_path):
    root = write_run_dir(tmp_path / "run", {"task_01__r1.json": report()}, finished=False)
    assert load_run_dir(root).complete is False


def test_a_summary_without_finished_at_or_with_bad_json_is_no_evidence(tmp_path):
    root = write_run_dir(tmp_path / "a", {"task_01__r1.json": report()}, summary={"seed": 1})
    assert load_run_dir(root).complete is False
    root = write_run_dir(tmp_path / "b", {"task_01__r1.json": report()}, finished=False)
    (root / "summary.json").write_text("{broken", encoding="utf-8")
    assert load_run_dir(root).complete is False


def test_a_run_with_no_reports_is_incomplete(tmp_path):
    root = write_run_dir(tmp_path / "run", {})
    result = load_run_dir(root)
    assert result.complete is False and result.n_runs == 0


def test_missing_reports_folder_is_an_error(tmp_path):
    (tmp_path / "run").mkdir()
    with pytest.raises(ResultsError):
        load_run_dir(tmp_path / "run")


def test_task_id_must_match_the_file_name(tmp_path):
    root = write_run_dir(tmp_path / "run", {"task_01__r1.json": report("task_99")})
    with pytest.raises(ResultsError):
        load_run_dir(root)


def test_bad_file_names_and_bad_json_are_errors(tmp_path):
    root = write_run_dir(tmp_path / "a", {"task__rX.json": report()})
    with pytest.raises(ResultsError):
        load_run_dir(root)
    root = write_run_dir(tmp_path / "b", {})
    (root / "reports" / "task_01__r1.json").write_text("{nope", encoding="utf-8")
    with pytest.raises(ResultsError):
        load_run_dir(root)


def test_mixed_splits_in_a_directory_are_an_error(tmp_path):
    reports = {"a__r1.json": report("a"), "b__r1.json": report("b", split="heldout")}
    with pytest.raises(ResultsError):
        load_run_dir(write_run_dir(tmp_path / "run", reports))


def test_other_files_in_the_reports_folder_are_ignored(tmp_path):
    root = write_run_dir(tmp_path / "run", {"task_01__r1.json": report()})
    (root / "reports" / "notes.txt").write_text("hello", encoding="utf-8")
    assert load_run_dir(root).n_runs == 1


# --- reruns ------------------------------------------------------------------


def test_reruns_replace_only_the_matching_task_runs():
    result = make_result()
    fixed = run("b", 2, "passed")
    merged = merge_reruns(result, [fixed, run("b", 3, "timeout")])
    assert merged.passes_by_task()["b"] == 2
    assert merged.n_runs == 9
    assert len(merged.infra_runs) == 1
    assert result.passes_by_task()["b"] == 1  # the original is unchanged


def test_a_rerun_for_an_unknown_task_run_is_an_error():
    with pytest.raises(ResultsError):
        merge_reruns(make_result(), [run("zzz", 1)])


# --- partial runs, error_or_timeout and the error / timeout split -------------


def test_error_and_timeout_runs_are_listed_separately():
    result = make_result()
    assert [r.key for r in result.error_runs] == [("b", 2)]
    assert [r.key for r in result.timeout_runs] == [("b", 3)]
    assert len(result.infra_runs) == 2


def test_a_partial_summary_marks_the_result_as_partial(tmp_path):
    root = write_run_dir(
        tmp_path / "run",
        {"task_01.json": report("task_01")},
        summary={"finished_at": "2026-11-20T10:00:00Z", "partial": True, "error_or_timeout": 0},
    )
    result = load_run_dir(root)
    assert result.complete and result.partial


def test_a_full_run_is_not_partial(tmp_path):
    root = write_run_dir(tmp_path / "run", {"task_01.json": report("task_01")})
    assert load_run_dir(root).partial is False
    root = write_run_dir(
        tmp_path / "other",
        {"task_01.json": report("task_01")},
        summary={"finished_at": "2026-11-20T10:00:00Z", "partial": False, "error_or_timeout": 0},
    )
    assert load_run_dir(root).partial is False


def test_error_or_timeout_in_the_summary_is_checked_against_the_reports(tmp_path):
    reports = {
        "t__r1.json": report("t", "error"),
        "t__r2.json": report("t", "timeout"),
        "t__r3.json": report("t"),
    }
    good = write_run_dir(
        tmp_path / "good", reports,
        summary={"finished_at": "2026-11-20T10:00:00Z", "error_or_timeout": 2},
    )
    assert len(load_run_dir(good).infra_runs) == 2
    bad = write_run_dir(
        tmp_path / "bad", reports,
        summary={"finished_at": "2026-11-20T10:00:00Z", "error_or_timeout": 1},
    )
    with pytest.raises(ResultsError):
        load_run_dir(bad)


def test_a_missing_or_non_integer_error_or_timeout_is_rejected(tmp_path):
    for count in (None, "two", True, 2.5):
        summary = {"finished_at": "2026-11-20T10:00:00Z"}
        if count is not None:
            summary["error_or_timeout"] = count
        reports = {"t.json": report("t", "error")}
        root = write_run_dir(tmp_path / f"r{count}", reports, summary=summary)
        with pytest.raises(ResultsError, match="integer error_or_timeout"):
            load_run_dir(root)