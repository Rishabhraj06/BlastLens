"""Core cross-stack blast radius and contract drift engine for BlastLens."""

from __future__ import annotations

import ast
import os
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    ".mypy_cache",
    ".ruff_cache",
}

GENERIC_METHODS = {
    "get",
    "set",
    "add",
    "pop",
    "run",
    "read",
    "write",
    "items",
    "keys",
    "values",
    "update",
    "append",
    "extend",
    "format",
    "strip",
    "split",
    "join",
    "close",
    "open",
}

BUILTIN_ENV_VARS = {
    "PATH",
    "HOME",
    "USER",
    "PWD",
    "SHELL",
    "TERM",
    "LANG",
    "NODE_ENV",
    "CI",
    "PYTHONPATH",
    "VIRTUAL_ENV",
    "GITHUB_ACTIONS",
    "PORT",
    "HOST",
    "DEBUG",
    "PYTEST_CURRENT_TEST",
}

PY_ENV_RE = re.compile(
    r"""(?:os\.getenv|os\.environ\.get)\(\s*['"]([A-Z][A-Z0-9_]{1,})['"]|os\.environ\[\s*['"]([A-Z][A-Z0-9_]{1,})['"]\s*\]"""
)
JS_ENV_RE = re.compile(r"""(?:process\.env|import\.meta\.env)\.([A-Z][A-Z0-9_]{1,})""")
ENV_DEF_RE = re.compile(r"""^\s*(?:export\s+)?([A-Z][A-Z0-9_]{1,})\s*=""")
YML_ENV_RE = re.compile(r"""^\s*-?\s*([A-Z][A-Z0-9_]{2,})\s*(?::|=)""")
SECRETS_RE = re.compile(r"""secrets\.([A-Z][A-Z0-9_]{2,})""")

PY_ROUTE_PREFIX_RE = re.compile(r"""APIRouter\([^)]*prefix\s*=\s*['"]([^'"]+)['"]""")
PY_ROUTE_RE = re.compile(
    r"""@\w+\.(get|post|put|patch|delete|route)\(\s*['"]([^'"]+)['"]""",
    re.IGNORECASE,
)
JS_ROUTE_RE = re.compile(
    r"""\b(?:app|router)\.(get|post|put|patch|delete)\(\s*['"`]([^'"`]+)['"`]""",
    re.IGNORECASE,
)
FE_FETCH_RE = re.compile(
    r"""(?:fetch|axios\.(?:get|post|put|patch|delete)|api\.(?:get|post|put|patch|delete))\(\s*['"`](/[^'"`\s]+)['"`]""",
    re.IGNORECASE,
)
STATIC_ASSET_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".css", ".js", ".ico", ".woff", ".woff2")


@dataclass
class FuncSig:
    name: str
    qualname: str
    lineno: int
    min_pos: int
    max_pos: Optional[int]
    pos_names: List[str]
    required_kwonly: Set[str]
    all_kw: Set[str]
    has_vararg: bool
    has_kwarg: bool
    is_method: bool
    class_name: Optional[str] = None

    @property
    def is_public(self) -> bool:
        if self.class_name and self.class_name.startswith("_"):
            return False
        return not self.name.startswith("_") or self.name == "__init__"


@dataclass
class CallSite:
    file_path: str
    lineno: int
    func_name: str
    is_attr: bool
    pos_count: int
    kw_names: Set[str]
    has_star_args: bool
    has_double_star_kwargs: bool
    is_test: bool


@dataclass
class ImpactFinding:
    category: str  # "SIGNATURE", "CALLER", "ENV_DRIFT", "ROUTE_DRIFT", "TEST_GAP"
    severity: str  # "CRITICAL", "HIGH", "MEDIUM", "INFO"
    file_path: str
    line_number: Optional[int]
    symbol: Optional[str]
    message: str
    impacted_files: List[str] = field(default_factory=list)
    recommendation: str = ""


@dataclass
class BlastReport:
    repo_root: str
    diff_target: str
    changed_files: List[str]
    risk_score: int
    risk_level: str
    findings: List[ImpactFinding]
    recommended_tests: List[str]
    stats: Dict[str, int]

    def to_dict(self) -> Dict[str, object]:
        return {
            "repo_root": self.repo_root,
            "diff_target": self.diff_target,
            "changed_files": self.changed_files,
            "risk_score": self.risk_score,
            "risk_level": self.risk_level,
            "findings": [asdict(f) for f in self.findings],
            "recommended_tests": self.recommended_tests,
            "stats": self.stats,
        }


class _SigExtractor(ast.NodeVisitor):
    """Extract module-level functions and class methods without descending into nested functions."""

    def __init__(self) -> None:
        self.sigs: Dict[str, FuncSig] = {}
        self._class_stack: List[str] = []
        self._func_depth = 0

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._class_stack.append(node.name)
        self.generic_visit(node)
        self._class_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._record(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._record(node)

    def _record(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if self._func_depth == 0:
            is_method = bool(self._class_stack)
            cls_name = self._class_stack[-1] if is_method else None
            qualname = f"{cls_name}.{node.name}" if cls_name else node.name

            decorators = {
                ast.unparse(d) if hasattr(ast, "unparse") else ""
                for d in node.decorator_list
            }
            drop_first = is_method and not any("staticmethod" in d for d in decorators)

            pos_args = list(getattr(node.args, "posonlyargs", [])) + list(node.args.args)
            if drop_first and pos_args:
                pos_args = pos_args[1:]

            total_pos = len(pos_args)
            defaults_count = len(node.args.defaults)
            # Defaults apply to the last N positional parameters
            min_pos = max(0, total_pos - defaults_count)
            max_pos = None if node.args.vararg else total_pos
            pos_names = [a.arg for a in pos_args]

            kwonly_args = node.args.kwonlyargs
            kw_defaults = node.args.kw_defaults
            required_kwonly = {
                a.arg for a, d in zip(kwonly_args, kw_defaults) if d is None
            }
            all_kw = {a.arg for a in pos_args} | {a.arg for a in kwonly_args}

            self.sigs[qualname] = FuncSig(
                name=node.name,
                qualname=qualname,
                lineno=node.lineno,
                min_pos=min_pos,
                max_pos=max_pos,
                pos_names=pos_names,
                required_kwonly=required_kwonly,
                all_kw=all_kw,
                has_vararg=node.args.vararg is not None,
                has_kwarg=node.args.kwarg is not None,
                is_method=is_method,
                class_name=cls_name,
            )

        self._func_depth += 1
        self.generic_visit(node)
        self._func_depth -= 1


def _extract_python_sigs(source: str) -> Dict[str, FuncSig]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    extractor = _SigExtractor()
    extractor.visit(tree)
    return extractor.sigs


def _extract_python_calls(source: str, rel_path: str, is_test: bool) -> Tuple[List[CallSite], Set[str]]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [], set()

    calls: List[CallSite] = []
    imports: Set[str] = set()
    aliases: Dict[str, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.update(alias.name.split("."))
                if alias.asname:
                    aliases[alias.asname] = alias.name.split(".")[-1]
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.update(node.module.split("."))
            for alias in node.names:
                imports.add(alias.name)
                if alias.asname:
                    aliases[alias.asname] = alias.name
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                func_name = aliases.get(node.func.id, node.func.id)
                is_attr = False
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr
                is_attr = True
            else:
                continue

            has_star = any(isinstance(a, ast.Starred) for a in node.args)
            has_kwstar = any(k.arg is None for k in node.keywords)
            kw_names = {k.arg for k in node.keywords if k.arg is not None}
            calls.append(
                CallSite(
                    file_path=rel_path,
                    lineno=node.lineno,
                    func_name=func_name,
                    is_attr=is_attr,
                    pos_count=len(node.args),
                    kw_names=kw_names,
                    has_star_args=has_star,
                    has_double_star_kwargs=has_kwstar,
                    is_test=is_test,
                )
            )
    return calls, imports


def _normalize_route(path: str) -> str:
    clean = path.split("?", 1)[0].strip()
    clean = re.sub(r"\{[^}]+\}|<[^>]+>|:[A-Za-z_][A-Za-z0-9_]*|\$\{[^}]+\}", "{param}", clean)
    if len(clean) > 1 and clean.endswith("/"):
        clean = clean[:-1]
    return clean


def _is_test_file(rel_path: str) -> bool:
    p = Path(rel_path)
    parts_low = {part.lower() for part in p.parts}
    name_low = p.name.lower()
    return (
        "tests" in parts_low
        or "test" in parts_low
        or name_low.startswith("test_")
        or name_low.endswith("_test.py")
        or ".test." in name_low
        or ".spec." in name_low
    )


class BlastAnalyzer:
    """Analyze git changes for silent cross-stack breakage across a repository."""

    def __init__(self, repo_root: Path):
        self.repo_root = Path(repo_root).resolve()

    def analyze(
        self,
        base_ref: Optional[str] = None,
        staged: bool = False,
        changed_files: Optional[List[str]] = None,
    ) -> BlastReport:
        changes, diff_label = self._discover_changes(base_ref=base_ref, staged=staged, explicit=changed_files)
        all_files = self._walk_repo_files()
        changed_map = {rel: status for rel, status in changes}
        changed_list = sorted(changed_map.keys())

        findings: List[ImpactFinding] = []
        recommended_tests: Set[str] = set()

        # 1. Python AST signature breakage + caller arity + test mapping
        py_findings, py_tests, py_imports = self._analyze_python(changes, all_files, base_ref=base_ref or "HEAD")
        findings.extend(py_findings)
        recommended_tests.update(py_tests)

        # 2. Cross-layer .env & config drift
        findings.extend(self._analyze_env_drift(changed_map, all_files))

        # 3. Backend route <-> frontend fetch drift
        findings.extend(self._analyze_route_drift(changed_map, all_files, base_ref=base_ref or "HEAD"))

        # 4. Smart test selection across changed + impacted modules (stem & import graph)
        test_files = [f for f in all_files if _is_test_file(f)]
        affected_modules = set(changed_list) | {imp for f in findings for imp in f.impacted_files}
        affected_stems = {Path(p).stem.lower() for p in affected_modules if not _is_test_file(p)}
        for rel in affected_modules:
            if _is_test_file(rel):
                recommended_tests.add(rel)
        for tf in test_files:
            tf_stem = Path(tf).stem.lower()
            tf_imports = {i.lower() for i in py_imports.get(tf, set())}
            if any(stem and (stem in tf_stem or stem in tf_imports) for stem in affected_stems):
                recommended_tests.add(tf)

        risk_score = self._compute_risk_score(findings)
        risk_level = (
            "CRITICAL" if risk_score >= 75 else "HIGH" if risk_score >= 50 else "MODERATE" if risk_score >= 25 else "LOW"
        )
        stats = {
            "critical": sum(1 for f in findings if f.severity == "CRITICAL"),
            "high": sum(1 for f in findings if f.severity == "HIGH"),
            "medium": sum(1 for f in findings if f.severity == "MEDIUM"),
            "info": sum(1 for f in findings if f.severity == "INFO"),
            "total_findings": len(findings),
            "repo_files_scanned": len(all_files),
        }

        return BlastReport(
            repo_root=self.repo_root.as_posix(),
            diff_target=diff_label,
            changed_files=changed_list,
            risk_score=risk_score,
            risk_level=risk_level,
            findings=findings,
            recommended_tests=sorted(recommended_tests),
            stats=stats,
        )

    def _run_git(self, args: List[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=self.repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

    def _git_has_head(self) -> bool:
        return self._run_git(["rev-parse", "--verify", "HEAD"]).returncode == 0

    def _read_git_blob(self, ref: str, rel_path: str) -> Optional[str]:
        proc = self._run_git(["show", f"{ref}:{rel_path}"])
        return proc.stdout if proc.returncode == 0 else None

    def _read_file_text(self, rel_path: str) -> str:
        try:
            return (self.repo_root / rel_path).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""

    def _walk_repo_files(self) -> List[str]:
        files: List[str] = []
        for root, dirs, fnames in os.walk(self.repo_root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for fn in fnames:
                full = Path(root) / fn
                files.append(full.relative_to(self.repo_root).as_posix())
        return sorted(files)

    def _discover_changes(
        self,
        base_ref: Optional[str],
        staged: bool,
        explicit: Optional[List[str]],
    ) -> Tuple[List[Tuple[str, str]], str]:
        if explicit is not None:
            return [(Path(p).as_posix(), "M") for p in explicit], "explicit"

        has_head = self._git_has_head()
        changes: Dict[str, str] = {}

        if base_ref:
            proc = self._run_git(["diff", "--name-status", base_ref])
            label = f"diff vs {base_ref}"
        elif staged:
            args = ["diff", "--cached", "--name-status"]
            proc = self._run_git(args)
            label = "staged"
        elif has_head:
            proc = self._run_git(["diff", "--name-status", "HEAD"])
            label = "working tree vs HEAD"
        else:
            proc = None
            label = "initial workspace"

        if proc and proc.returncode == 0:
            for line in proc.stdout.splitlines():
                parts = line.strip().split("\t")
                if len(parts) >= 2:
                    st = parts[0][0]
                    rel = Path(parts[-1]).as_posix()
                    changes[rel] = st

        if not staged and not base_ref:
            if has_head:
                untracked = self._run_git(["ls-files", "--others", "--exclude-standard"])
                if untracked.returncode == 0:
                    for line in untracked.stdout.splitlines():
                        rel = Path(line.strip()).as_posix()
                        if rel and rel not in changes:
                            changes[rel] = "A"
            else:
                for rel in self._walk_repo_files():
                    changes[rel] = "A"

        return sorted(changes.items()), label

    def _analyze_python(
        self,
        changes: List[Tuple[str, str]],
        all_files: List[str],
        base_ref: str,
    ) -> Tuple[List[ImpactFinding], Set[str], Dict[str, Set[str]]]:
        findings: List[ImpactFinding] = []
        rec_tests: Set[str] = set()

        py_files = [f for f in all_files if f.endswith(".py")]
        repo_calls: Dict[str, Tuple[List[CallSite], Set[str]]] = {}
        for pf in py_files:
            repo_calls[pf] = _extract_python_calls(self._read_file_text(pf), pf, _is_test_file(pf))
        repo_imports = {pf: imports for pf, (_, imports) in repo_calls.items()}

        for rel, status in changes:
            if not rel.endswith(".py"):
                continue

            module_stem = Path(rel).stem
            before_src = self._read_git_blob(base_ref, rel) if status != "A" else None
            after_src = self._read_file_text(rel) if status != "D" else ""

            before_sigs = _extract_python_sigs(before_src) if before_src else {}
            after_sigs = _extract_python_sigs(after_src) if after_src else {}

            # Compare existing symbols for removals and breaking signature changes
            for qname, old_sig in before_sigs.items():
                if not old_sig.is_public:
                    continue
                new_sig = after_sigs.get(qname)
                if new_sig is None:
                    callers = self._find_matching_callers(old_sig, rel, module_stem, repo_calls)
                    if callers:
                        impacted = sorted({c.file_path for c in callers})
                        for c in callers:
                            if c.is_test:
                                rec_tests.add(c.file_path)
                        findings.append(
                            ImpactFinding(
                                category="CALLER",
                                severity="CRITICAL",
                                file_path=rel,
                                line_number=old_sig.lineno,
                                symbol=qname,
                                message=(
                                    f"Symbol '{qname}' was removed/renamed, but {len(callers)} active call site(s) "
                                    f"across {len(impacted)} file(s) still reference it."
                                ),
                                impacted_files=impacted,
                                recommendation="Restore alias or update all callers before committing.",
                            )
                        )
                    continue

                sig_reasons = self._diff_signatures(old_sig, new_sig)
                if sig_reasons:
                    callers = self._find_matching_callers(new_sig, rel, module_stem, repo_calls)
                    broken_callers: List[str] = []
                    warn_callers: List[str] = []
                    for c in callers:
                        if c.is_test:
                            rec_tests.add(c.file_path)
                        if self._is_call_arity_broken(c, old_sig, new_sig):
                            broken_callers.append(f"{c.file_path}:{c.lineno}")
                        else:
                            warn_callers.append(f"{c.file_path}:{c.lineno}")

                    if broken_callers:
                        findings.append(
                            ImpactFinding(
                                category="SIGNATURE",
                                severity="CRITICAL",
                                file_path=rel,
                                line_number=new_sig.lineno,
                                symbol=qname,
                                message=(
                                    f"Breaking signature change in '{qname}' ({'; '.join(sig_reasons)}) "
                                    f"breaks {len(broken_callers)} caller(s): {', '.join(broken_callers[:5])}"
                                ),
                                impacted_files=sorted({loc.rsplit(":", 1)[0] for loc in broken_callers}),
                                recommendation="Update caller arguments or add a default value for new parameters.",
                            )
                        )
                    elif warn_callers:
                        findings.append(
                            ImpactFinding(
                                category="SIGNATURE",
                                severity="HIGH",
                                file_path=rel,
                                line_number=new_sig.lineno,
                                symbol=qname,
                                message=(
                                    f"Signature changed for '{qname}' ({'; '.join(sig_reasons)}); "
                                    f"verify {len(warn_callers)} caller(s): {', '.join(warn_callers[:5])}"
                                ),
                                impacted_files=sorted({loc.rsplit(":", 1)[0] for loc in warn_callers}),
                                recommendation="Verify all matching call sites match the updated contract.",
                            )
                        )

            # Check test coverage for modified/added public functions in non-test files
            if not _is_test_file(rel):
                for qname, sig in after_sigs.items():
                    if not sig.is_public or sig.name == "__init__":
                        continue
                    callers = self._find_matching_callers(sig, rel, module_stem, repo_calls)
                    test_callers = [c for c in callers if c.is_test]
                    for tc in test_callers:
                        rec_tests.add(tc.file_path)
                    # Flag only if symbol was newly added or its signature/body file changed and no test references it
                    if not test_callers and qname not in before_sigs:
                        findings.append(
                            ImpactFinding(
                                category="TEST_GAP",
                                severity="MEDIUM",
                                file_path=rel,
                                line_number=sig.lineno,
                                symbol=qname,
                                message=f"New public symbol '{qname}' has no matching call reference in any test file.",
                                recommendation=f"Add a unit test exercising '{qname}'.",
                            )
                        )

        return findings, rec_tests, repo_imports

    @staticmethod
    def _diff_signatures(old: FuncSig, new: FuncSig) -> List[str]:
        reasons: List[str] = []
        if new.min_pos > old.min_pos:
            reasons.append(f"required positional args increased {old.min_pos} -> {new.min_pos}")
        new_req_kw = new.required_kwonly - old.required_kwonly
        if new_req_kw:
            reasons.append(f"new required keyword-only arg(s): {', '.join(sorted(new_req_kw))}")
        if (old.max_pos is None and new.max_pos is not None) or (
            old.max_pos is not None and new.max_pos is not None and new.max_pos < old.max_pos
        ):
            reasons.append(f"max positional args reduced {old.max_pos} -> {new.max_pos}")
        removed_kw = (old.all_kw - new.all_kw) if not new.has_kwarg else set()
        if removed_kw:
            reasons.append(f"removed param(s): {', '.join(sorted(removed_kw))}")
        return reasons

    @staticmethod
    def _find_matching_callers(
        sig: FuncSig,
        def_rel: str,
        module_stem: str,
        repo_calls: Dict[str, Tuple[List[CallSite], Set[str]]],
    ) -> List[CallSite]:
        target_name = sig.class_name if sig.name == "__init__" and sig.class_name else sig.name
        matches: List[CallSite] = []
        for fpath, (calls, imports) in repo_calls.items():
            same_file = fpath == def_rel
            imports_target = same_file or module_stem in imports or target_name in imports or (
                sig.class_name is not None and sig.class_name in imports
            )
            for c in calls:
                if c.func_name != target_name:
                    continue
                if same_file and c.lineno == sig.lineno:
                    continue
                if sig.is_method and sig.name != "__init__":
                    if not c.is_attr:
                        continue
                    if target_name in GENERIC_METHODS and not imports_target:
                        continue
                else:
                    if c.is_attr and not imports_target:
                        continue
                matches.append(c)
        return matches

    @staticmethod
    def _is_call_arity_broken(call: CallSite, old: FuncSig, new: FuncSig) -> bool:
        if call.has_star_args or call.has_double_star_kwargs:
            return False
        # Positional args + keyword args filling positional slots
        filled_pos = call.pos_count + len(call.kw_names & set(new.pos_names[call.pos_count :]))
        if filled_pos < new.min_pos:
            return True
        if new.max_pos is not None and call.pos_count > new.max_pos:
            return True
        if (new.required_kwonly - old.required_kwonly) - call.kw_names:
            return True
        if not new.has_kwarg and (call.kw_names & (old.all_kw - new.all_kw)):
            return True
        return False

    def _analyze_env_drift(self, changed_map: Dict[str, str], all_files: List[str]) -> List[ImpactFinding]:
        findings: List[ImpactFinding] = []
        declared_example: Set[str] = set()
        declared_infra: Set[str] = set()
        has_env_template = False

        for rel in all_files:
            name_low = Path(rel).name.lower()
            if name_low in {".env.example", ".env.sample", ".env.template"}:
                has_env_template = True
                for line in self._read_file_text(rel).splitlines():
                    m = ENV_DEF_RE.match(line)
                    if m:
                        declared_example.add(m.group(1))
            elif name_low.startswith("docker-compose") and name_low.endswith((".yml", ".yaml")):
                for line in self._read_file_text(rel).splitlines():
                    m = YML_ENV_RE.match(line)
                    if m:
                        declared_infra.add(m.group(1))
            elif rel.startswith(".github/workflows/") and name_low.endswith((".yml", ".yaml")):
                txt = self._read_file_text(rel)
                for m in SECRETS_RE.findall(txt):
                    declared_infra.add(m)
                for line in txt.splitlines():
                    m = YML_ENV_RE.match(line)
                    if m:
                        declared_infra.add(m.group(1))

        code_env_refs: Dict[str, List[Tuple[str, int]]] = {}
        for rel in all_files:
            if not rel.endswith((".py", ".js", ".jsx", ".ts", ".tsx")) or _is_test_file(rel):
                continue
            for idx, line in enumerate(self._read_file_text(rel).splitlines(), start=1):
                for m in PY_ENV_RE.finditer(line):
                    key = m.group(1) or m.group(2)
                    if key not in BUILTIN_ENV_VARS:
                        code_env_refs.setdefault(key, []).append((rel, idx))
                for m in JS_ENV_RE.finditer(line):
                    key = m.group(1)
                    if key not in BUILTIN_ENV_VARS:
                        code_env_refs.setdefault(key, []).append((rel, idx))

        declared_all = declared_example | declared_infra
        for key, locs in sorted(code_env_refs.items()):
            in_changed = any(f in changed_map for f, _ in locs)
            if has_env_template and key not in declared_all:
                first_file, first_line = locs[0]
                findings.append(
                    ImpactFinding(
                        category="ENV_DRIFT",
                        severity="HIGH" if in_changed else "MEDIUM",
                        file_path=first_file,
                        line_number=first_line,
                        symbol=key,
                        message=f"Environment variable '{key}' is read in code but missing from .env.example / CI config.",
                        impacted_files=sorted({f for f, _ in locs}),
                        recommendation=f"Document {key}= in .env.example (and deployment env config).",
                    )
                )
            elif not has_env_template and in_changed:
                first_file, first_line = locs[0]
                findings.append(
                    ImpactFinding(
                        category="ENV_DRIFT",
                        severity="MEDIUM",
                        file_path=first_file,
                        line_number=first_line,
                        symbol=key,
                        message=f"Changed code introduces env var '{key}' without a .env.example contract file.",
                        impacted_files=sorted({f for f, _ in locs}),
                        recommendation=f"Add a .env.example file listing {key}= so teammates & CI stay in sync.",
                    )
                )

        return findings

    def _analyze_route_drift(
        self,
        changed_map: Dict[str, str],
        all_files: List[str],
        base_ref: str,
    ) -> List[ImpactFinding]:
        findings: List[ImpactFinding] = []
        backend_routes: Set[str] = set()
        backend_files_changed = False

        for rel in all_files:
            if not rel.endswith((".py", ".js", ".ts")) or _is_test_file(rel):
                continue
            txt = self._read_file_text(rel)
            file_routes = self._extract_routes(rel, txt)
            if file_routes:
                backend_routes.update(file_routes)
                if rel in changed_map:
                    backend_files_changed = True

        # Also inspect removed routes from changed backend files
        removed_routes: Dict[str, str] = {}
        for rel, status in changed_map.items():
            if status in ("M", "D") and rel.endswith((".py", ".js", ".ts")):
                before_txt = self._read_git_blob(base_ref, rel)
                if not before_txt:
                    continue
                old_r = self._extract_routes(rel, before_txt)
                cur_r = self._extract_routes(rel, self._read_file_text(rel)) if status != "D" else set()
                for r in old_r - cur_r:
                    removed_routes[r] = rel

        if not backend_routes and not removed_routes:
            return findings

        fe_calls: List[Tuple[str, int, str]] = []
        for rel in all_files:
            if not rel.endswith((".js", ".jsx", ".ts", ".tsx")) or _is_test_file(rel):
                continue
            for idx, line in enumerate(self._read_file_text(rel).splitlines(), start=1):
                for m in FE_FETCH_RE.finditer(line):
                    raw_url = m.group(1)
                    if raw_url.lower().endswith(STATIC_ASSET_EXTS):
                        continue
                    fe_calls.append((rel, idx, _normalize_route(raw_url)))

        for rel, lineno, norm_path in fe_calls:
            if norm_path in removed_routes:
                findings.append(
                    ImpactFinding(
                        category="ROUTE_DRIFT",
                        severity="CRITICAL",
                        file_path=removed_routes[norm_path],
                        line_number=None,
                        symbol=norm_path,
                        message=f"Removed/changed backend route '{norm_path}' is still called in {rel}:{lineno}.",
                        impacted_files=[rel],
                        recommendation=f"Update frontend fetch call at {rel}:{lineno} or keep route compatibility.",
                    )
                )
            elif backend_routes and norm_path not in backend_routes:
                sev = "CRITICAL" if (rel in changed_map or backend_files_changed) else "HIGH"
                findings.append(
                    ImpactFinding(
                        category="ROUTE_DRIFT",
                        severity=sev,
                        file_path=rel,
                        line_number=lineno,
                        symbol=norm_path,
                        message=f"Frontend calls '{norm_path}', which does not match any backend route in this repo.",
                        impacted_files=[rel],
                        recommendation="Verify endpoint URL and HTTP router prefix match backend definitions.",
                    )
                )

        return findings

    @staticmethod
    def _extract_routes(rel_path: str, text: str) -> Set[str]:
        routes: Set[str] = set()
        if rel_path.endswith(".py"):
            prefix_m = PY_ROUTE_PREFIX_RE.search(text)
            prefix = prefix_m.group(1).rstrip("/") if prefix_m else ""
            for _, raw_route in PY_ROUTE_RE.findall(text):
                full = f"{prefix}{raw_route}" if raw_route.startswith("/") else f"{prefix}/{raw_route}"
                routes.add(_normalize_route(full))
        else:
            for _, raw_route in JS_ROUTE_RE.findall(text):
                routes.add(_normalize_route(raw_route))
        return routes

    @staticmethod
    def _compute_risk_score(findings: List[ImpactFinding]) -> int:
        weights = {"CRITICAL": 30, "HIGH": 15, "MEDIUM": 6, "INFO": 0}
        score = sum(weights.get(f.severity, 0) for f in findings)
        fanout = len({p for f in findings for p in f.impacted_files})
        score += min(20, fanout * 3)
        return min(100, score)
