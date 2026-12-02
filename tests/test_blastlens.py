"""End-to-end real-git tests for BlastLens cross-stack blast radius analyzer."""

import json
import subprocess
from pathlib import Path

from blastlens.analyzer import BlastAnalyzer
from blastlens.cli import main as cli_main


def _init_git_repo(tmp_path: Path, files: dict[str, str]) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=tmp_path, check=True, capture_output=True)
    for rel, content in files.items():
        fpath = tmp_path / rel
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=tmp_path, check=True, capture_output=True)


def test_detects_breaking_signature_caller_arity_and_removed_symbol(tmp_path: Path):
    _init_git_repo(
        tmp_path,
        {
            "billing.py": (
                "def create_invoice(user_id, amount):\n"
                "    return {'user_id': user_id, 'amount': amount}\n\n"
                "def legacy_tax(amount):\n"
                "    return amount * 0.1\n"
            ),
            "checkout.py": (
                "from billing import create_invoice, legacy_tax\n\n"
                "def process():\n"
                "    inv = create_invoice(101, 500)\n"
                "    return inv, legacy_tax(500)\n"
            ),
            "tests/test_checkout.py": (
                "from checkout import process\n"
                "def test_process():\n"
                "    assert process() is not None\n"
            ),
        },
    )

    # Break signature (new required param `currency`) and remove `legacy_tax`
    (tmp_path / "billing.py").write_text(
        "def create_invoice(user_id, amount, currency):\n"
        "    return {'user_id': user_id, 'amount': amount, 'currency': currency}\n",
        encoding="utf-8",
    )

    report = BlastAnalyzer(tmp_path).analyze()
    cats = {f.category for f in report.findings}
    assert "SIGNATURE" in cats
    assert "CALLER" in cats
    assert any(f.severity == "CRITICAL" and "checkout.py" in f.impacted_files for f in report.findings)
    assert "tests/test_checkout.py" in report.recommended_tests
    assert report.risk_score >= 60


def test_detects_env_drift_and_route_drift(tmp_path: Path):
    _init_git_repo(
        tmp_path,
        {
            ".env.example": "DATABASE_URL=sqlite:///app.db\n",
            "api.py": (
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n\n"
                "@app.get('/api/v1/orders')\n"
                "def list_orders():\n"
                "    return []\n"
            ),
            "web/client.ts": (
                "export async function loadOrders() {\n"
                "  return fetch('/api/v1/orders');\n"
                "}\n"
            ),
        },
    )

    # Backend renames route to /api/v2/orders and reads an undocumented env var
    (tmp_path / "api.py").write_text(
        "import os\n"
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n\n"
        "@app.get('/api/v2/orders')\n"
        "def list_orders():\n"
        "    secret = os.getenv('STRIPE_WEBHOOK_SECRET')\n"
        "    return [secret]\n",
        encoding="utf-8",
    )

    report = BlastAnalyzer(tmp_path).analyze()
    assert any(f.category == "ENV_DRIFT" and f.symbol == "STRIPE_WEBHOOK_SECRET" for f in report.findings)
    assert any(
        f.category == "ROUTE_DRIFT" and f.severity == "CRITICAL" and "web/client.ts" in f.impacted_files
        for f in report.findings
    )


def test_detects_test_gap_for_new_public_function(tmp_path: Path):
    _init_git_repo(
        tmp_path,
        {
            "utils.py": "def clamp(v):\n    return max(0, v)\n",
            "tests/test_utils.py": "from utils import clamp\ndef test_clamp():\n    assert clamp(-1) == 0\n",
        },
    )

    (tmp_path / "utils.py").write_text(
        "def clamp(v):\n    return max(0, v)\n\n"
        "def normalize_slug(text):\n    return text.strip().lower()\n",
        encoding="utf-8",
    )

    report = BlastAnalyzer(tmp_path).analyze()
    assert any(f.category == "TEST_GAP" and f.symbol == "normalize_slug" for f in report.findings)
    assert "tests/test_utils.py" in report.recommended_tests


def test_clean_change_and_cli_outputs_html_json_md(tmp_path: Path, monkeypatch, capsys):
    _init_git_repo(
        tmp_path,
        {
            "math_ops.py": "def add(a, b):\n    return a + b\n",
            "tests/test_math_ops.py": "from math_ops import add\ndef test_add():\n    assert add(1, 2) == 3\n",
        },
    )
    # Non-breaking optional arg default + test coverage intact
    (tmp_path / "math_ops.py").write_text("def add(a, b, offset=0):\n    return a + b + offset\n", encoding="utf-8")

    html_out = tmp_path / "report.html"
    monkeypatch.setattr(
        "sys.argv",
        ["blastlens", "analyze", str(tmp_path), "--format", "json", "--html", str(html_out), "--fail-above", "25"],
    )
    rc = cli_main()
    out = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert out["risk_score"] == 0
    assert out["findings"] == []
    assert html_out.exists()
    html_text = html_out.read_text(encoding="utf-8")
    assert "Pre-Commit Blast Radius Report" in html_text
    assert "<svg" in html_text

    # Markdown output + tests command check
    monkeypatch.setattr("sys.argv", ["blastlens", "analyze", str(tmp_path), "--format", "md"])
    assert cli_main() == 0
    md_out = capsys.readouterr().out
    assert "BlastLens Impact Report" in md_out

    monkeypatch.setattr("sys.argv", ["blastlens", "tests", str(tmp_path)])
    assert cli_main() == 0
    assert "tests/test_math_ops.py" in capsys.readouterr().out
