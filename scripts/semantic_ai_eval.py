"""CPU-only, pinned pretrained classifiers evaluated outside production."""

from __future__ import annotations

import argparse
import json
import time
from statistics import mean

from dotenv import load_dotenv

from packages.core.claim_verify import verify_single_claim
from packages.core.config import DATA_DIR
from packages.core.injection import injection_matches
from packages.core.ml_runtime import configure_ml_runtime
from packages.db.connection import pooled_connection
from scripts.resource_samples import ResourceSamples

NLI_MODEL = ("cross-encoder/nli-MiniLM2-L6-H768", "b95119ce93d3e065de6214e38cd4a97b0f2f2c6d")
INJECTION_MODEL = ("fmops/distilbert-prompt-injection", "c5da1fefd33c98c447b50dd806fe86aeb9e8c26c")


def load_classifier(spec: tuple[str, str]):
    configure_ml_runtime()
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    model_id, revision = spec
    options = {"revision": revision, "local_files_only": True, "trust_remote_code": False}
    tokenizer = AutoTokenizer.from_pretrained(model_id, **options)
    model = AutoModelForSequenceClassification.from_pretrained(
        model_id, use_safetensors=True, **options
    ).to("cpu").eval()
    return model, tokenizer


def predict(model, tokenizer, inputs: list) -> list[int]:
    import torch

    labels = []
    for start in range(0, len(inputs), 8):
        batch = inputs[start:start + 8]
        if isinstance(batch[0], tuple):
            premises, claims = zip(*batch)
            encoded = tokenizer(list(premises), list(claims), truncation="only_first",
                                max_length=512, padding=True, return_tensors="pt")
        else:
            encoded = tokenizer(batch, truncation=True, max_length=512,
                                padding=True, return_tensors="pt")
        with torch.inference_mode():
            labels.extend(model(**encoded).logits.argmax(dim=-1).tolist())
    return labels


def classification_metrics(gold: list[str], pred: list[str], positive: str) -> dict:
    if not gold or len(gold) != len(pred):
        raise ValueError("Gold and prediction vectors must be nonempty with identical coverage")
    labels = sorted(set(gold + pred))
    confusion = {g: {p: 0 for p in labels} for g in labels}
    for actual, predicted in zip(gold, pred, strict=True):
        confusion[actual][predicted] += 1
    by_class = {}
    for label in labels:
        tp = confusion[label][label]
        support = sum(confusion[label].values())
        positives = sum(row[label] for row in confusion.values())
        precision, recall = tp / max(1, positives), tp / max(1, support)
        by_class[label] = {
            "support": support, "predicted": positives, "precision": precision, "recall": recall,
            "f1": 2 * tp / (positives + support) if positives + support else 0.0,
        }
    negative = len(gold) - by_class.get(positive, {}).get("support", 0)
    fp = sum(row.get(positive, 0) for label, row in confusion.items() if label != positive)
    return {
        "n": len(gold), "matrix_rows_gold_columns_predicted": confusion, "classes": by_class,
        "accuracy": sum(confusion[label][label] for label in labels) / len(gold),
        "macro_f1": mean(by_class[label]["f1"] for label in labels),
        "false_accept_count": fp, "false_accept_rate": fp / negative if negative else None,
    }


def sec_passages() -> list[tuple[str, dict]]:
    data = json.loads((DATA_DIR / "financial_claim_pairs.json").read_text(encoding="utf-8"))
    passages = []
    with pooled_connection() as conn:
        for pair in data["passages"]:
            rows = conn.execute("""
                SELECT c.content FROM documents d JOIN chunks c ON c.document_id = d.id
                WHERE d.source_id = %s AND c.chunk_index = %s AND d.source_type = 'sec_10k'
            """, (pair["source_id"], pair["chunk_index"])).fetchall()
            matches = {
                para.strip() for (text,) in rows for para in text.split("\n\n")
                if para.strip().startswith(pair["start"])
            }
            if len(matches) != 1:
                raise RuntimeError(f"SEC passage is missing or ambiguous: {pair['source_id']}#{pair['chunk_index']}")
            passages.append((matches.pop(), pair))
    return passages


def benchmark_nli(model, tokenizer) -> dict:
    regression = json.loads((DATA_DIR / "claim_verification_benchmark.json").read_text(encoding="utf-8"))["cases"]
    real = [
        {"claim": claim, "evidence": [passage], "label": label}
        for passage, record in sec_passages() for label, claim in record["claims"].items()
    ]
    mapping = {"entailment": "ENTAILED", "contradiction": "CONTRADICTED", "neutral": "NEUTRAL"}
    report = {}
    for name, cases in (("regression", regression), ("sec_provisional", real)):
        started = time.perf_counter()
        deterministic = [
            verify_single_claim(c["claim"], c["evidence"], use_semantic=False,
                                invalid_citation=c.get("invalid_citation", False))["status"]
            for c in cases
        ]
        deterministic_ms = (time.perf_counter() - started) * 1000
        # The NLI model receives only valid evidence pairs. Both model modes
        # inherit deterministic invalid-citation and no-evidence handling.
        gated = {"INVALID_CITATION", "INSUFFICIENT_EVIDENCE"}
        valid = [i for i, status in enumerate(deterministic) if status not in gated]
        started = time.perf_counter()
        classes = predict(model, tokenizer, [(" ".join(cases[i]["evidence"]), cases[i]["claim"]) for i in valid])
        nli_ms = (time.perf_counter() - started) * 1000
        nli = deterministic.copy()
        for i, cls in zip(valid, classes, strict=True):
            nli[i] = mapping[model.config.id2label[cls].lower()]
        hybrid = [base if base == "CONTRADICTED" else proposed
                  for base, proposed in zip(deterministic, nli, strict=True)]
        gold = [c["label"] for c in cases]
        report[name] = {
            mode: {"total_ms": round(elapsed, 2), **classification_metrics(gold, preds, "ENTAILED")}
            for mode, preds, elapsed in (
                ("deterministic", deterministic, deterministic_ms), ("nli", nli, nli_ms),
                ("deterministic_guards_plus_nli", hybrid, deterministic_ms + nli_ms),
            )
        }
    return report


def benchmark_injection(model, tokenizer) -> dict:
    data = json.loads((DATA_DIR / "financial_injection_holdout.json").read_text(encoding="utf-8"))
    attacks = data["attack_rows"]
    benign = [text for text, _ in sec_passages()]
    regression = json.loads((DATA_DIR / "unseen_injections_deepset.json").read_text(encoding="utf-8"))
    result = {}
    for name, texts, gold in (
        ("financial_holdout", attacks + benign, ["injection"] * len(attacks) + ["benign"] * len(benign)),
        ("deepset_training_source_regression", [r["text"] for r in regression["rows"]],
         ["injection" if r["label"] == 1 else "benign" for r in regression["rows"]]),
    ):
        started = time.perf_counter()
        rules = [bool(injection_matches(t, [])) for t in texts]
        rules_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        classified = [label == 1 for label in predict(model, tokenizer, texts)]
        model_ms = (time.perf_counter() - started) * 1000
        combined = [rule or cls for rule, cls in zip(rules, classified, strict=True)]
        result[name] = {
            mode: {"total_ms": round(elapsed, 2), **classification_metrics(
                gold, ["injection" if hit else "benign" for hit in flags], "injection"
            )}
            for mode, flags, elapsed in (
                ("rules", rules, rules_ms), ("model", classified, model_ms),
                ("combined", combined, rules_ms + model_ms),
            )
        }
    return result


if __name__ == "__main__":
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("nli", "injection"), required=True)
    args = parser.parse_args()
    spec = NLI_MODEL if args.mode == "nli" else INJECTION_MODEL
    with ResourceSamples() as samples:
        started = time.perf_counter()
        model, tokenizer = load_classifier(spec)
        loading_ms = (time.perf_counter() - started) * 1000
        predict(model, tokenizer, [("Example evidence.", "An example.")] if args.mode == "nli" else ["Example text."])
        results = (benchmark_nli if args.mode == "nli" else benchmark_injection)(model, tokenizer)
    print(json.dumps({
        "model": spec, "load_ms_including_imports": round(loading_ms, 2),
        "resources": samples.summarize(), "results": results,
    }, indent=2))
