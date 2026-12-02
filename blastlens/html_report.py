"""Interactive self-contained HTML blast report generator for BlastLens."""

from __future__ import annotations

import html
import json
from blastlens.analyzer import BlastReport


def render_html_report(report: BlastReport) -> str:
    """Render a self-contained HTML report with layered SVG backdrops and interactive filters."""
    data_json = json.dumps(report.to_dict()).replace("</", "<\\/")
    test_cmd = f"pytest {' '.join(report.recommended_tests)}" if report.recommended_tests else "pytest"
    risk_color = (
        "#ff5f6d"
        if report.risk_score >= 75
        else "#ffb84d"
        if report.risk_score >= 50
        else "#38bdf8"
        if report.risk_score >= 25
        else "#2ee59d"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>BlastLens Impact Report — {html.escape(report.risk_level)} ({report.risk_score}/100)</title>
<style>
  :root {{
    --color-background: #0a0f1c;
    --color-surface: #121a2e;
    --color-secondary: #1b2744;
    --color-text: #eef4ff;
    --color-muted: #9fb0d0;
    --color-primary: #22d3ee;
    --color-accent: #ff6b4a;
    --color-ok: #2ee59d;
    --color-warn: #ffb84d;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: var(--color-background);
    color: var(--color-text);
    line-height: 1.55;
    overflow-x: hidden;
  }}
  .backdrop {{
    position: fixed;
    inset: 0;
    z-index: -1;
    pointer-events: none;
    overflow: hidden;
  }}
  .container {{
    max-width: 1120px;
    margin: 0 auto;
    padding: 40px 24px 72px;
  }}
  .hero {{
    position: relative;
    background: linear-gradient(145deg, rgba(18,26,46,0.92), rgba(12,18,34,0.96));
    border: 1px solid rgba(34,211,238,0.22);
    border-radius: 22px;
    padding: 32px;
    box-shadow: 0 24px 60px rgba(0,0,0,0.45);
    overflow: hidden;
  }}
  .hero-top {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 20px;
  }}
  .badge {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 5px 12px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.06em;
    background: rgba(34,211,238,0.14);
    color: var(--color-primary);
    border: 1px solid rgba(34,211,238,0.35);
  }}
  h1 {{ margin: 12px 0 6px; font-size: 30px; letter-spacing: -0.02em; }}
  .sub {{ color: var(--color-muted); font-size: 14px; margin: 0; }}
  .score-ring {{
    min-width: 132px;
    text-align: center;
    padding: 14px 20px;
    border-radius: 16px;
    background: rgba(10,15,28,0.75);
    border: 1px solid rgba(255,255,255,0.12);
  }}
  .score-val {{ font-size: 34px; font-weight: 800; color: {risk_color}; }}
  .score-lbl {{ font-size: 12px; font-weight: 700; color: var(--color-muted); letter-spacing: 0.08em; }}
  .kpis {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 14px;
    margin-top: 24px;
  }}
  .kpi {{
    background: rgba(27,39,68,0.55);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 14px;
    padding: 16px;
    transition: transform .22s ease, border-color .22s ease;
  }}
  .kpi:hover {{ transform: translateY(-3px); border-color: rgba(34,211,238,0.45); }}
  .kpi .num {{ font-size: 24px; font-weight: 800; }}
  .kpi .lbl {{ font-size: 12px; color: var(--color-muted); }}
  .toolbar {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin: 28px 0 18px;
  }}
  .tabs {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    background: var(--color-surface);
    padding: 6px;
    border-radius: 14px;
    border: 1px solid rgba(255,255,255,0.08);
  }}
  .tab {{
    border: 0;
    background: transparent;
    color: var(--color-muted);
    padding: 8px 14px;
    border-radius: 10px;
    font-weight: 600;
    font-size: 13px;
    cursor: pointer;
    transition: all .18s ease;
  }}
  .tab.active {{
    background: linear-gradient(135deg, var(--color-primary), #3b82f6);
    color: #06101d;
  }}
  .cta {{
    border: 1px solid rgba(34,211,238,0.4);
    background: rgba(34,211,238,0.12);
    color: var(--color-text);
    padding: 10px 16px;
    border-radius: 12px;
    font-weight: 600;
    font-size: 13px;
    cursor: pointer;
    transition: transform .15s ease, background .15s ease;
  }}
  .cta:hover {{ transform: scale(1.03); background: rgba(34,211,238,0.22); }}
  .grid {{ display: grid; gap: 14px; }}
  .card {{
    position: relative;
    background: var(--color-surface);
    border: 1px solid rgba(255,255,255,0.09);
    border-radius: 16px;
    padding: 20px;
    overflow: hidden;
    animation: rise .35s ease both;
  }}
  .card::before {{
    content: "";
    position: absolute;
    inset: 0;
    background: radial-gradient(360px circle at var(--mx, 50%) var(--my, 50%), rgba(34,211,238,0.12), transparent 65%);
    opacity: 0;
    transition: opacity .25s ease;
    pointer-events: none;
  }}
  .card:hover::before {{ opacity: 1; }}
  .card-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; align-items: center; }}
  .sev {{ padding: 3px 10px; border-radius: 999px; font-size: 11px; font-weight: 800; letter-spacing: 0.05em; }}
  .sev-CRITICAL {{ background: rgba(255,95,109,0.18); color: #ff7a85; border: 1px solid rgba(255,95,109,0.45); }}
  .sev-HIGH {{ background: rgba(255,184,77,0.18); color: #ffcc78; border: 1px solid rgba(255,184,77,0.45); }}
  .sev-MEDIUM {{ background: rgba(56,189,248,0.16); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.4); }}
  .sev-INFO {{ background: rgba(46,229,157,0.14); color: #6ee7b7; border: 1px solid rgba(46,229,157,0.35); }}
  .loc {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 13px; color: var(--color-primary); }}
  .msg {{ margin: 10px 0 8px; font-size: 15px; }}
  .rec {{ font-size: 13px; color: var(--color-muted); }}
  .chips {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }}
  .chip {{
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 12px;
    padding: 3px 9px;
    border-radius: 8px;
    background: var(--color-secondary);
    color: var(--color-text);
  }}
  .empty {{
    text-align: center;
    padding: 40px;
    border-radius: 16px;
    background: var(--color-surface);
    border: 1px dashed rgba(46,229,157,0.35);
    color: var(--color-ok);
    font-weight: 600;
  }}
  @keyframes rise {{
    from {{ opacity: 0; transform: translateY(10px); }}
    to {{ opacity: 1; transform: translateY(0); }}
  }}
</style>
</head>
<body>
<div class="backdrop">
  <svg viewBox="0 0 1440 900" width="100%" height="100%" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">
    <defs>
      <radialGradient id="b1" cx="15%" cy="18%" r="48%">
        <stop offset="0%" stop-color="#22d3ee" stop-opacity="0.22"/>
        <stop offset="100%" stop-color="#0a0f1c" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="b2" cx="85%" cy="22%" r="44%">
        <stop offset="0%" stop-color="#ff6b4a" stop-opacity="0.18"/>
        <stop offset="100%" stop-color="#0a0f1c" stop-opacity="0"/>
      </radialGradient>
    </defs>
    <rect width="1440" height="900" fill="url(#b1)"/>
    <rect width="1440" height="900" fill="url(#b2)"/>
    <path d="M0,740 C320,660 620,840 960,740 C1180,675 1320,710 1440,760 L1440,900 L0,900 Z" fill="#121a2e" fill-opacity="0.65"/>
    <path d="M0,805 C360,745 720,880 1080,800 C1240,765 1360,785 1440,820 L1440,900 L0,900 Z" fill="#1b2744" fill-opacity="0.55"/>
  </svg>
</div>

<div class="container">
  <section class="hero">
    <div class="hero-top">
      <div>
        <span class="badge">BLASTLENS • CROSS-STACK IMPACT RADAR</span>
        <h1>Pre-Commit Blast Radius Report</h1>
        <p class="sub">Target: <code>{html.escape(report.diff_target)}</code> • Repo: <code>{html.escape(report.repo_root)}</code></p>
      </div>
      <div class="score-ring">
        <div class="score-val">{report.risk_score}</div>
        <div class="score-lbl">{html.escape(report.risk_level)} RISK</div>
      </div>
    </div>
    <div class="kpis">
      <div class="kpi"><div class="num">{len(report.changed_files)}</div><div class="lbl">Changed Files</div></div>
      <div class="kpi"><div class="num" style="color:#ff7a85">{report.stats.get("critical", 0)}</div><div class="lbl">Critical Breakages</div></div>
      <div class="kpi"><div class="num" style="color:#ffcc78">{report.stats.get("high", 0)}</div><div class="lbl">High Risks</div></div>
      <div class="kpi"><div class="num" style="color:#2ee59d">{len(report.recommended_tests)}</div><div class="lbl">Targeted Test Files</div></div>
    </div>
  </section>

  <div class="toolbar">
    <div class="tabs" id="tabs">
      <button class="tab active" data-filter="ALL">All ({len(report.findings)})</button>
      <button class="tab" data-filter="CRITICAL">Critical</button>
      <button class="tab" data-filter="SIGNATURE">Signature / Callers</button>
      <button class="tab" data-filter="ENV_DRIFT">.env Drift</button>
      <button class="tab" data-filter="ROUTE_DRIFT">Route Drift</button>
      <button class="tab" data-filter="TEST_GAP">Test Gaps</button>
    </div>
    <button class="cta" id="copyCmd" data-cmd="{html.escape(test_cmd)}">Copy Test Command</button>
  </div>

  <div class="grid" id="cards"></div>
</div>

<script>
const REPORT = {data_json};
const cardsEl = document.getElementById("cards");
let activeFilter = "ALL";

function esc(s) {{
  return String(s || "").replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]));
}}

function render() {{
  const items = REPORT.findings.filter(f => {{
    if (activeFilter === "ALL") return true;
    if (activeFilter === "CRITICAL") return f.severity === "CRITICAL";
    if (activeFilter === "SIGNATURE") return f.category === "SIGNATURE" || f.category === "CALLER";
    return f.category === activeFilter;
  }});
  if (!items.length) {{
    cardsEl.innerHTML = '<div class="empty">No impact findings in this view — safe to proceed.</div>';
    return;
  }}
  cardsEl.innerHTML = items.map((f, i) => `
    <article class="card" style="animation-delay:${{i * 40}}ms">
      <div class="card-head">
        <span class="sev sev-${{esc(f.severity)}}">${{esc(f.severity)}} • ${{esc(f.category)}}</span>
        <span class="loc">${{esc(f.file_path)}}${{f.line_number ? ':' + f.line_number : ''}}</span>
      </div>
      <div class="msg">${{esc(f.message)}}</div>
      ${{f.recommendation ? `<div class="rec">Fix: ${{esc(f.recommendation)}}</div>` : ''}}
      ${{(f.impacted_files && f.impacted_files.length) ? `<div class="chips">${{f.impacted_files.map(p => `<span class="chip">${{esc(p)}}</span>`).join('')}}</div>` : ''}}
    </article>
  `).join("");
  document.querySelectorAll(".card").forEach(card => {{
    card.addEventListener("mousemove", e => {{
      const r = card.getBoundingClientRect();
      card.style.setProperty("--mx", `${{e.clientX - r.left}}px`);
      card.style.setProperty("--my", `${{e.clientY - r.top}}px`);
    }});
  }});
}}

document.querySelectorAll(".tab").forEach(btn => {{
  btn.addEventListener("click", () => {{
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    activeFilter = btn.dataset.filter;
    render();
  }});
}});

document.getElementById("copyCmd").addEventListener("click", async e => {{
  const btn = e.currentTarget;
  try {{ await navigator.clipboard.writeText(btn.dataset.cmd); btn.textContent = "Copied!"; setTimeout(() => btn.textContent = "Copy Test Command", 1500); }}
  catch {{ btn.textContent = btn.dataset.cmd; }}
}});

render();
</script>
</body>
</html>
"""
