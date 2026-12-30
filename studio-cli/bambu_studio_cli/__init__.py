"""Run a Studio export in a caller-owned scratch directory."""

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path


def summary(report: dict) -> str:
    messages = [report.get("error_string")]
    messages.extend(
        plate.get("warning_message") for plate in report.get("sliced_plates", [])
    )
    return " ".join(message.strip() for message in messages if message)


def run_export(
    executable: str | Path,
    output: Path,
    arguments: Sequence[str],
    *,
    timeout: float,
    plate: int | None = None,
    expected_plates: int | None = None,
    data_dir: Path | None = None,
) -> dict:
    """Export only (None), slice all plates (0), or slice a one-based plate.

    Studio writes result.json and studio.log beside the output. Use a private
    directory for each job. Omit data_dir to use Studio's installed profiles.
    """
    if output.exists():
        raise FileExistsError(output)
    if plate is not None and plate < 0:
        raise ValueError("Plate must be zero or a positive index")
    directory = output.parent.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    report_path = directory / "result.json"
    report_path.unlink(missing_ok=True)
    log_path = directory / "studio.log"
    command = [
        str(executable),
        "--outputdir",
        str(directory),
        "--export-3mf",
        output.name,
    ]
    if data_dir is not None:
        command.extend(["--datadir", str(data_dir.resolve())])
    if plate is not None:
        command.extend(["--slice", str(plate)])
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [*command, *arguments], cwd=directory, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            code = process.wait(timeout=timeout)
        except (InterruptedError, subprocess.TimeoutExpired):
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            raise

    report = json.loads(report_path.read_text()) if report_path.is_file() else {}
    if code or report.get("return_code") != 0 or not output.is_file():
        with log_path.open("rb") as log:
            log.seek(max(0, log_path.stat().st_size - 3000))
            tail = log.read().decode(errors="replace")
        raise ValueError(
            f"Studio failed to export {output.name} (exit={code}, result={report.get('return_code')}): "
            f"{summary(report)}\n{tail}"
        )
    count = len(report.get("sliced_plates", []))
    if plate is None:
        expected_plates = 0
    elif plate:
        expected_plates = 1
    elif not count:
        raise ValueError("Studio did not slice any plates")
    if expected_plates is not None and count != expected_plates:
        raise ValueError(f"Studio sliced {count} plates, expected {expected_plates}")
    return report
