"""Local reports from isolated verification runs."""
import json
from pathlib import Path
import uuid


def require_new_path(path: Path) -> None:
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)


def report_path(name: str, output: Path | None = None) -> Path:
    if output is not None:
        require_new_path(output)
        return output
    directory = Path('.cache/verification')
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f'{name}-{uuid.uuid4().hex}.json'


def save_report(path: Path, report: dict) -> None:
    with path.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
    print(json.dumps(report))
