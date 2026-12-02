# BlastLens

> **Zero-LLM Pre-Commit Cross-Stack Blast Radius & Contract Drift Analyzer**  
> *Catch broken Python callers, `.env` drift, frontend/backend route mismatches, and missing test coverage before your commit leaves your machine.*

<div align="center">
  <img src="assets/demo.gif" width="100%" alt="BlastLens Live Demo"/>
</div>

---

## Why BlastLens?

`git diff` only shows the lines you edited — **not what silently breaks elsewhere in your repository**, especially during fast multi-file or AI-assisted coding:
- **Broken Caller Arity:** Adding a required parameter or removing a function in Python silently breaks callers in other modules.
- **`.env` Contract Drift:** Reading a new `os.getenv("KEY")` or `process.env.KEY` in code without adding it to `.env.example` or CI configs breaks deployments.
- **API Route <-> Frontend Drift:** Changing a FastAPI/Flask/Express route path leaves frontend `fetch()` or `axios` calls hitting 404s.
- **Slow Guesswork Testing:** Running an entire test suite instead of targeting the exact direct and transitive test files impacted by your diff.

**BlastLens** solves all four in one pure Python standard-library CLI (`0` runtime dependencies, runs in milliseconds, no LLM API keys required).

---

## Core Capabilities

### 1. Python AST Signature & Caller Arity Radar
Compares before/after AST signatures against `HEAD`, `--staged`, or `--base <ref>`:
- Flags removed/renamed public functions or methods that still have active callers.
- Detects increased required positional arguments, new required keyword-only parameters, reduced max positional arguments, and removed parameter names.
- Pinpoints exact broken call sites (`file:line`) across the repository.

### 2. Cross-Layer `.env` & Config Drift Detector
Scans Python (`os.getenv`, `os.environ.get`, `os.environ[...]`) and JS/TS (`process.env.*`, `import.meta.env.*`) references and verifies them against `.env.example`, `.env.template`, `docker-compose*.yml`, and `.github/workflows/*.yml`.

### 3. Backend Route <-> Frontend Fetch Drift
Parses FastAPI/Flask (`@app.get`, `@router.post`, `APIRouter(prefix=...)`) and Express/Fastify (`app.get`, `router.post`) routes alongside frontend `fetch(...)` / `axios.*(...)` calls, catching removed or mismatched endpoints.

### 4. Smart Transitive Test Selector & Interactive HTML Report
- Maps both **changed** and **impacted** modules (via module stems and AST imports) to recommended test files (`blastlens tests`).
- Generates a self-contained interactive HTML blast report (`--html blastlens-report.html`) with risk score breakdown, category filters, and one-click test command copy.
- Supports `--format json`, `--format md` (PR comment ready), and `--fail-above <score>` CI gates.

---

## Installation & Quickstart

```bash
git clone https://github.com/Rishabhraj06/BlastLens.git
cd BlastLens
pip install -e .
```

---

## Usage

```bash
# Analyze uncommitted working tree changes vs HEAD
blastlens analyze

# Analyze against main branch and generate interactive HTML report
blastlens analyze --base main --html blastlens-report.html

# Gate CI/pre-commit if risk score exceeds 50
blastlens analyze --staged --fail-above 50

# Emit Markdown PR summary or JSON
blastlens analyze --format md
blastlens analyze --format json

# Print only impacted test files
blastlens tests
```

---

## Verification

Run the automated test suite covering real multi-file `git` repositories, signature breakage, `.env` drift, route mismatches, and CLI outputs:

```bash
python -m pytest tests -v
# 4 passed
```

---

## Author & License

- **Author:** Rishabh Raj ([@Rishabhraj06](https://github.com/Rishabhraj06))
- **License:** MIT
