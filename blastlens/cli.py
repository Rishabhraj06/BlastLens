"""Command-line interface for BlastLens."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from blastlens import __version__
from blastlens.analyzer import BlastAnalyzer, BlastReport
from blastlens.html_report import render_html_report

RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
GREEN = "\033[92m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _format_markdown(report: BlastReport) -> str:
    lines = [
        f"## BlastLens Impact Report (`{report.risk_score}/100` — {report.risk_level})",
        f"- **Target:** `{report.diff_target}`",
        f"- **Changed files:** {len(report.changed_files)}",
        f"- **Findings:** {report.stats['critical']} critical, {report.stats['high']} high, {report.stats['medium']} medium",
        "",
    ]
    if report.findings:
        lines.append("### Findings")
        for f in report.findings:
            loc = f"{f.file_path}:{f.line_number}" if f.line_number else f.file_path
            lines.append(f"- **[{f.severity}] {f.category}** (`{loc}`): {f.message}")
    else:
        lines.append("No cross-stack breakage detected.")
    if report.recommended_tests:
        lines.extend(["", "### Recommended Tests", f"`pytest {' '.join(report.recommended_tests)}`"])
    return "\n".join(lines)


def _print_terminal(report: BlastReport) -> None:
    color = RED if report.risk_score >= 75 else YELLOW if report.risk_score >= 50 else CYAN if report.risk_score >= 25 else GREEN
    print(f"{BOLD}BlastLens v{__version__}{RESET} — {report.diff_target}")
    print(f"Changed files: {len(report.changed_files)} | Risk Score: {color}{BOLD}{report.risk_score}/100 ({report.risk_level}){RESET}\n")

    if not report.findings:
        print(f"{GREEN}No silent cross-stack breakage or contract drift detected.{RESET}")
    else:
        for idx, f in enumerate(report.findings, start=1):
            badge_col = RED if f.severity == "CRITICAL" else YELLOW if f.severity == "HIGH" else CYAN
            loc = f"{f.file_path}:{f.line_number}" if f.line_number else f.file_path
            print(f"{idx}. {badge_col}[{f.severity}] {f.category}{RESET} at {BOLD}{loc}{RESET}")
            print(f"   {f.message}")
            if f.impacted_files:
                print(f"   Impacted: {', '.join(f.impacted_files)}")
            if f.recommendation:
                print(f"   Fix: {f.recommendation}")
            print()

    if report.recommended_tests:
        print(f"{BOLD}Recommended tests:{RESET} pytest {' '.join(report.recommended_tests)}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blastlens",
        description="Zero-LLM pre-commit cross-stack blast radius & contract drift analyzer",
    )
    parser.add_argument("-v", "--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    for name, help_text in (
        ("analyze", "Analyze git diff for caller, .env, route, and test impacts"),
        ("tests", "Print only recommended test files for current changes"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("path", nargs="?", default=".", help="Repository path (default: .)")
        p.add_argument("--base", help="Compare against a git ref (e.g. main, HEAD~1)")
        p.add_argument("--staged", action="store_true", help="Analyze staged changes only")
        p.add_argument("--format", choices=("text", "json", "md"), default="text", help="Output format")
        p.add_argument("--html", metavar="FILE", help="Write interactive self-contained HTML report")
        p.add_argument("--fail-above", type=int, metavar="SCORE", help="Exit 1 if risk score exceeds SCORE")

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return 0

    analyzer = BlastAnalyzer(Path(args.path))
    report = analyzer.analyze(base_ref=args.base, staged=args.staged)

    if args.html:
        html_path = Path(args.html)
        html_path.write_text(render_html_report(report), encoding="utf-8")

    if args.command == "tests":
        if args.format == "json":
            print(json.dumps(report.recommended_tests, indent=2))
        else:
            print(" ".join(report.recommended_tests) if report.recommended_tests else "No matching test files found.")
        return 0

    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2))
    elif args.format == "md":
        print(_format_markdown(report))
    else:
        _print_terminal(report)

    if args.fail_above is not None and report.risk_score > args.fail_above:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
