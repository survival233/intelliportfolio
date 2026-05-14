"""
Brief evaluation.

Honest measures of brief quality - the things you can actually check on a
class-project timeline. Explicitly does NOT measure directional accuracy
against realized returns (one-shot 30-day forecasts vs a 50% baseline give
noise, not signal, at this sample size).

What this checks:
  1. Completeness    - all required sections populated, non-trivial length
  2. Balance         - bull case and bear case both substantive
  3. Citation density- LLM-judge over the brief, classifying factual claims
                       and whether each has an inline citation marker
  4. Numeric inventory - extract numbers from quant sections for human spot-check

Usage (from repository root):
    python scripts/eval.py briefs/AAPL_2024-01-15.json
    python scripts/eval.py briefs/*.json
    python scripts/eval.py briefs/*.json --out my_eval.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from paths import REPO_ROOT

load_dotenv(REPO_ROOT / ".env")
oai = OpenAI()
MODEL = os.getenv("OPENAI_EVAL_MODEL", "gpt-4o-mini")


JUDGE_SYSTEM = """You are an evaluator of structured research briefs (equities or crypto). Be strict.

Identify all FACTUAL CLAIMS in the brief - statements with specific numbers,
dates, quoted phrases, or attributable facts about the asset. For each:
  - claim text (verbatim)
  - has_citation: bool (does it have an inline marker like [tool_name] or
                       [search_filings:chunk_N]?)
  - citation_plausible: bool (does the citation format look right?)

Return ONLY this JSON, nothing else:
{
  "claims": [{"text": "...", "has_citation": bool, "citation_plausible": bool}],
  "total_claims": int,
  "cited_claims": int,
  "citation_rate": float
}
"""


def evaluate_citations(brief: dict) -> dict:
    resp = oai.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": f"Brief:\n{json.dumps(brief, indent=2)}"},
        ],
        response_format={"type": "json_object"},
    )
    return json.loads(resp.choices[0].message.content)


def check_completeness(brief: dict) -> dict:
    required = [
        ("company_profile.business_summary_1line",
         brief.get("company_profile", {}).get("business_summary_1line", "")),
        ("quantitative_summary.valuation",
         brief.get("quantitative_summary", {}).get("valuation", "")),
        ("quantitative_summary.profitability",
         brief.get("quantitative_summary", {}).get("profitability", "")),
        ("quantitative_summary.growth",
         brief.get("quantitative_summary", {}).get("growth", "")),
        ("quantitative_summary.performance_1y",
         brief.get("quantitative_summary", {}).get("performance_1y", "")),
        ("qualitative_outlook", brief.get("qualitative_outlook", "")),
        ("macro_context_note", brief.get("macro_context_note", "")),
    ]

    issues, populated = [], 0
    for name, val in required:
        s = str(val).strip()
        if len(s) < 20 or "insufficient data" in s.lower():
            issues.append(f"{name}: missing/too short ({len(s)} chars)")
        else:
            populated += 1

    bull = brief.get("bull_case", [])
    bear = brief.get("bear_case", [])
    uncertainties = brief.get("key_uncertainties", [])
    developments = brief.get("recent_developments", [])

    balance = (
        min(len(bull), len(bear)) / max(len(bull), len(bear))
        if max(len(bull), len(bear)) > 0 else 0.0
    )

    return {
        "required_fields_populated": populated,
        "required_fields_total": len(required),
        "completeness_rate": populated / len(required) if required else 0,
        "bull_case_count": len(bull),
        "bear_case_count": len(bear),
        "uncertainties_count": len(uncertainties),
        "developments_count": len(developments),
        "balance_ratio": round(balance, 3),
        "issues": issues,
    }


_NUM_RX = re.compile(
    r"(\$?\d+(?:,\d{3})*(?:\.\d+)?(?:\s*[%xX]|\s*(?:billion|million|thousand|[BMK]))?)"
)


def extract_numeric_claims(brief: dict) -> list[dict]:
    out: list[dict] = []
    qs = brief.get("quantitative_summary", {})
    if isinstance(qs, dict):
        for k, v in qs.items():
            if isinstance(v, str):
                nums = _NUM_RX.findall(v)
                if nums:
                    out.append({"section": f"quantitative_summary.{k}",
                                "text": v, "numbers": nums})
    for field in ("qualitative_outlook", "macro_context_note"):
        v = brief.get(field, "")
        if isinstance(v, str):
            nums = _NUM_RX.findall(v)
            if nums:
                out.append({"section": field, "text": v, "numbers": nums})
    return out


def evaluate_brief(brief_path: Path) -> dict:
    print(f"\n=== {brief_path.name} ===")
    brief = json.loads(brief_path.read_text())

    report = {
        "brief": brief_path.name,
        "ticker": brief.get("ticker"),
        "as_of": brief.get("as_of"),
    }

    print("  - completeness...")
    report["completeness"] = check_completeness(brief)
    c = report["completeness"]
    print(f"    populated: {c['required_fields_populated']}/{c['required_fields_total']}"
          f"  balance: {c['balance_ratio']:.2f}")

    print("  - citation density (LLM judge)...")
    try:
        report["citations"] = evaluate_citations(brief)
        rate = report["citations"].get("citation_rate", 0)
        total = report["citations"].get("total_claims", 0)
        print(f"    {report['citations'].get('cited_claims', 0)}/{total} cited ({rate:.0%})")
    except Exception as e:
        report["citations"] = {"error": str(e)}
        print(f"    ! {e}")

    print("  - numeric inventory...")
    report["numeric_claims"] = extract_numeric_claims(brief)
    print(f"    {len(report['numeric_claims'])} sections with numbers")

    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("briefs", nargs="+")
    ap.add_argument("--out", default=str(REPO_ROOT / "eval_results.json"))
    args = ap.parse_args()

    reports = []
    for p in args.briefs:
        path = Path(p)
        if not path.exists():
            print(f"Skip: {path} not found")
            continue
        try:
            reports.append(evaluate_brief(path))
        except Exception as e:
            print(f"  ERROR: {e}")
            reports.append({"brief": path.name, "error": str(e)})

    cite_rates = [
        r["citations"]["citation_rate"]
        for r in reports
        if isinstance(r.get("citations"), dict)
        and "citation_rate" in r.get("citations", {})
    ]
    comp_rates = [
        r["completeness"]["completeness_rate"]
        for r in reports
        if isinstance(r.get("completeness"), dict)
    ]

    summary = {
        "total_briefs": len(reports),
        "avg_completeness": round(sum(comp_rates) / len(comp_rates), 3) if comp_rates else 0.0,
        "avg_citation_rate": round(sum(cite_rates) / len(cite_rates), 3) if cite_rates else 0.0,
    }

    Path(args.out).write_text(json.dumps(
        {"summary": summary, "reports": reports}, indent=2,
    ))

    print("\n=== Summary ===")
    print(f"  Briefs evaluated:  {summary['total_briefs']}")
    print(f"  Avg completeness:  {summary['avg_completeness']:.0%}")
    print(f"  Avg citation rate: {summary['avg_citation_rate']:.0%}")
    print(f"  Report: {args.out}")


if __name__ == "__main__":
    main()
