"""Measure the extraction on a labeled test set ("golden set").

Folder layout: each document next to a JSON file with the expected values, same name:
    facture_steg.pdf   facture_steg.json   -> {"doc_type": "utility_bill", "fields": {"total_ttc": "214.600", …}}
Only the fields written in the JSON are judged. Run inside the worker container (it has OCR):
    docker compose cp golden worker:/tmp/golden
    docker compose exec worker python -m app.cli eval --dir /tmp/golden
    docker compose exec -e LLM_PROVIDER=anthropic -e ANTHROPIC_API_KEY=... worker python -m app.cli eval --dir /tmp/golden
"""
import json
import time
from pathlib import Path

from app.engine.accuracy import compare_fields, summarize


def load_cases(folder: Path) -> list[tuple[Path, dict]]:
    cases = []
    for f in sorted(folder.iterdir()):
        if f.suffix.lower() == ".json" or not f.is_file():
            continue
        expected = f.with_suffix(".json")
        if expected.exists():
            cases.append((f, json.loads(expected.read_text(encoding="utf-8"))))
    return cases


def run(folder: str, out: str | None = None, tier: str = "main") -> dict:
    from app.pipeline.tasks import read_file

    results, details = [], []
    for path, expected in load_cases(Path(folder)):
        started = time.monotonic()
        try:
            r = read_file(path.read_bytes(), path.name, allow_split=False, tier=tier)
            got, doc_type, model, error = r.data, r.doc_type, r.model, None
        except Exception as e:  # noqa: BLE001 - one bad file must not stop the evaluation
            got, doc_type, model, error = {}, None, None, str(e)[:300]
        checks = compare_fields(expected.get("fields", {}), got)
        if expected.get("doc_type"):
            checks["doc_type"] = doc_type == expected["doc_type"]
        results.append(checks)
        details.append({"file": path.name, "model": model, "seconds": round(time.monotonic() - started, 1),
                        "error": error, "wrong": {k: {"expected": expected.get("fields", {}).get(k), "got": got.get(k)}
                                                  for k, ok in checks.items() if not ok and k != "doc_type"},
                        "doc_type": {"expected": expected.get("doc_type"), "got": doc_type}})
        print(f"{'OK ' if all(checks.values()) else 'ERR'} {path.name} ({details[-1]['seconds']} s)", flush=True)
    report = {"summary": summarize(results), "documents": details, "tier": tier}
    s = report["summary"]
    if s["documents"]:
        print(f"\n{s['documents']} documents, {s['perfect_documents']} parfaits, précision {s['accuracy']:.1%}")
        for f in s["fields"]:
            print(f"  {f['field']:<24} {f['correct']}/{f['total']}  {f['accuracy']:.0%}")
    else:
        print("Aucun cas trouvé (il faut un .json à côté de chaque document)")
    if out:
        Path(out).write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return report
