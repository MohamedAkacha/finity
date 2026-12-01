import json

from app.evaluation import load_cases


def test_golden_cases_need_a_json_next_to_the_document(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"%PDF")
    (tmp_path / "a.json").write_text(json.dumps({"doc_type": "invoice", "fields": {"number": "F-1"}}), encoding="utf-8")
    (tmp_path / "b.jpg").write_bytes(b"x")  # no expected answer: ignored
    cases = load_cases(tmp_path)
    assert [(p.name, e["fields"]["number"]) for p, e in cases] == [("a.pdf", "F-1")]
