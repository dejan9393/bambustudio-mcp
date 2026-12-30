"""Contract between the export runner and Studio's filesystem protocol."""

import json
import subprocess
from unittest.mock import patch

import pytest
from bambu_studio_cli import run_export, summary


@pytest.fixture
def studio(tmp_path):
    with patch("bambu_studio_cli.subprocess.Popen") as spawn:

        def finish(timeout):
            if spawn.report is not None:
                (tmp_path / "result.json").write_text(json.dumps(spawn.report))
            if spawn.export:
                (tmp_path / "output.3mf").touch()
            return spawn.code

        spawn.code = 0
        spawn.export = True
        spawn.report = {"return_code": 0}
        spawn.return_value.wait.side_effect = finish
        yield spawn


@pytest.mark.parametrize("plate", [None, 0, 3])
def test_export_selects_only_requested_slice_mode(tmp_path, studio, plate):
    if plate is not None:
        studio.report["sliced_plates"] = [{"warning_message": "check support"}]
    run_export(
        "studio", tmp_path / "output.3mf", ["input.3mf"], timeout=25, plate=plate
    )
    assert studio.call_args.args[0] == [
        "studio",
        "--outputdir",
        str(tmp_path),
        "--export-3mf",
        "output.3mf",
        *([] if plate is None else ["--slice", str(plate)]),
        "input.3mf",
    ]


@pytest.mark.parametrize(
    ("code", "report", "export"),
    [
        (1, {"return_code": 0}, True),
        (0, {"return_code": 2}, True),
        (0, None, True),
        (0, {"return_code": 0}, False),
    ],
)
def test_export_requires_fresh_success_and_artifact(
    tmp_path, studio, code, report, export
):
    (tmp_path / "result.json").write_text('{"return_code": 0}')
    studio.code, studio.report, studio.export = code, report, export
    with pytest.raises(ValueError, match="Studio failed"):
        run_export("studio", tmp_path / "output.3mf", [], timeout=1)


@pytest.mark.parametrize(("plates", "expected"), [([], None), ([{}], 2)])
def test_export_rejects_incomplete_plate_set(tmp_path, studio, plates, expected):
    studio.report["sliced_plates"] = plates
    with pytest.raises(ValueError, match="plates"):
        run_export(
            "studio",
            tmp_path / "output.3mf",
            [],
            timeout=1,
            plate=0,
            expected_plates=expected,
        )


def test_interruption_reaps_an_unresponsive_process(tmp_path, studio):
    child = studio.return_value
    child.wait.side_effect = [
        InterruptedError,
        subprocess.TimeoutExpired("studio", 10),
        1,
    ]
    with pytest.raises(InterruptedError):
        run_export("studio", tmp_path / "output.3mf", [], timeout=5)
    child.terminate.assert_called_once()
    child.kill.assert_called_once()
    assert child.wait.call_count == 3


def test_summary_preserves_plate_warnings():
    report = {
        "error_string": "Success",
        "sliced_plates": [{}, {"warning_message": " check support "}],
    }
    assert summary(report) == "Success check support"
