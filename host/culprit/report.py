"""Turn an analysis (the dict from analyze.analyze) into text or one HTML page."""
import html
import json

CAUSE_WORD = {"inversion": "lower-priority thread had the CPU", "preempted": "same or higher priority thread had the CPU",
              "server": "waiting on a server", "holder": "mutex holder working", "blocked": "blocked", "own": "its own work",
              "other": "not explained"}


def ms(us):
    return f"{us / 1000:.2f} ms" if us >= 1000 else f"{us:.0f} µs"


def text(r, source=""):
    out = []
    t = r["trace"]
    out.append(f"Culprit: {source}")
    out.append(f"  QNX {t['TRACE_SYS_RELEASE']} on {t['TRACE_MACHINE']}, {r['seconds']} s of trace")
    out.append(f"  thread {r['thread']}: {r['jobs']} jobs, deadline {ms(r['deadline_us'])}")
    out.append(f"  response time: mean {ms(r['mean_response_us'])}, 99% under "
               f"{ms(r['p99_response_us'])}, worst {ms(r['worst_response_us'])}")
    if not r["late"]:
        out.append("  RESULT: every job met its deadline.")
        return "\n".join(out)
    out.append(f"  RESULT: {r['late']} of {r['jobs']} jobs late ({r['late_percent']}%).")
    for i, f in enumerate(r["findings"], 1):
        out.append("")
        out.append(f"  Cause {i}: {f['title']}  ({f['jobs']} late jobs)")
        out.append(f"    What happened: {f['what']}")
        if f["late_behind_them"]:
            out.append(f"    It happened {f['started_here']} times; {f['late_behind_them']} more jobs "
                       f"were late only because they started behind those.")
        total = sum(f["time_us"].values()) or 1
        parts = [f"{CAUSE_WORD[c]} {100 * v / total:.0f}%" for c, v in f["time_us"].items() if v / total >= 0.01]
        out.append(f"    Where the time went: {', '.join(parts)}")
        for s, p in f["server_priority_seen"].items():
            if p < f["victim_priority"]:
                out.append(f"    Proof: {s} ran at priority {p} while serving a priority-"
                           f"{f['victim_priority']} client. It did not inherit.")
        for s, p in f.get("holder_priority_seen", {}).items():
            if p < f["victim_priority"]:
                out.append(f"    Proof: {s} ran at priority {p} while holding a mutex a priority-"
                           f"{f['victim_priority']} thread was waiting for. It did not inherit.")
        out.append(f"    Worst case: job {f['worst_job']} took {ms(f['worst_response_us'])} "
                   f"(at {f['worst_at_s']} s)")
        out.append(f"    Check it yourself: trace lines {', '.join(map(str, f['evidence_lines'][:6]))}")
        out.append(f"    Fix: {f['fix']}")
    return "\n".join(out)


def compare_text(a, b, name_a, name_b):
    rows = [("jobs", "jobs", str), ("late jobs", "late", str), ("late %", "late_percent", str),
            ("mean response", "mean_response_us", ms), ("99% under", "p99_response_us", ms),
            ("worst response", "worst_response_us", ms)]
    w = max(len(name_a), len(name_b), 12)
    out = [f"{'':16}{name_a:>{w}}  {name_b:>{w}}"]
    for label, key, fmt in rows:
        out.append(f"{label:16}{fmt(a[key]):>{w}}  {fmt(b[key]):>{w}}")
    ca = ", ".join(f"{f['title']} ({f['jobs']})" for f in a["findings"]) or "none"
    cb = ", ".join(f"{f['title']} ({f['jobs']})" for f in b["findings"]) or "none"
    out.append(f"causes in {name_a}: {ca}")
    out.append(f"causes in {name_b}: {cb}")
    if a["late"] and not b["late"]:
        out.append("VERDICT: fixed. No job is late any more.")
    elif b["late"] < a["late"]:
        out.append(f"VERDICT: better, but {b['late']} jobs are still late.")
    elif b["late"] > a["late"]:
        out.append("VERDICT: worse.")
    else:
        out.append("VERDICT: no change.")
    return "\n".join(out)


COLOUR = {"RUNNING": "#2e9e5b", "READY": "#d9534f", "SEND": "#c9a227", "REPLY": "#c9a227",
          "RECEIVE": "#c8ccd4"}
LEGEND = [("#2e9e5b", "running"), ("#d9534f", "ready, but kept off the CPU"),
          ("#c9a227", "waiting for a server's reply"), ("#c8ccd4", "waiting for work"),
          ("#8d93a1", "other")]


def _svg(example):
    rows = example["rows"]
    length = max(example["length_us"], 1)
    w, left, rh = 900, 210, 34
    h = rh * len(rows) + 46
    p = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Timeline of the worst late job">']
    for i, row in enumerate(rows):
        y = 8 + i * rh
        p.append(f'<text x="{left - 10}" y="{y + 16}" text-anchor="end" class="lbl">'
                 f'{html.escape(row["thread"])}</text>')
        p.append(f'<rect x="{left}" y="{y}" width="{w - left - 10}" height="22" fill="#f1f2f5"/>')
        for a, b, state, prio in row["segments"]:
            x = left + (w - left - 10) * a / length
            bw = max((w - left - 10) * (b - a) / length, 0.6)
            p.append(f'<rect x="{x:.1f}" y="{y}" width="{bw:.1f}" height="22" '
                     f'fill="{COLOUR.get(state, "#8d93a1")}"><title>{state.lower()} at priority '
                     f'{prio}, {ms(b - a)}</title></rect>')
            if bw > 34 and state in ("RUNNING", "READY"):
                p.append(f'<text x="{x + 4:.1f}" y="{y + 15}" class="pr">p{prio}</text>')
    y = 8 + len(rows) * rh + 4
    p.append(f'<line x1="{left}" y1="{y}" x2="{w - 10}" y2="{y}" stroke="#8d93a1"/>')
    for k in range(5):
        x = left + (w - left - 10) * k / 4
        anchor = "start" if k == 0 else "end" if k == 4 else "middle"
        p.append(f'<text x="{x:.0f}" y="{y + 16}" text-anchor="{anchor}" class="ax">{ms(length * k / 4)}</text>')
    p.append("</svg>")
    return "".join(p)


def page(r, source=""):
    e = html.escape
    t = r["trace"]
    ok = not r["late"]
    b = [f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Culprit: {e(source)}</title>
<style>
body{{font:16px/1.5 system-ui,sans-serif;color:#1d2330;background:#fff;max-width:960px;margin:2rem auto;padding:0 1rem}}
h1{{font-size:1.6rem;margin:0}} h2{{font-size:1.2rem;margin:2rem 0 .3rem}}
.sub{{color:#5b6372}} .verdict{{font-size:1.25rem;font-weight:600;padding:.7rem 1rem;border-radius:6px;margin:1rem 0;
background:{'#e7f5ec' if ok else '#fdecea'};color:{'#1c6b3c' if ok else '#9c2b22'}}}
table{{border-collapse:collapse}} td,th{{padding:.25rem .9rem .25rem 0;text-align:left}} th{{color:#5b6372;font-weight:500}}
.card{{border:1px solid #dfe2e8;border-radius:8px;padding:1rem 1.2rem;margin:1rem 0}}
.fix{{background:#eef4ff;border-radius:6px;padding:.6rem .9rem;margin-top:.6rem}}
.proof{{font-weight:600}} svg{{width:100%;height:auto;margin-top:.6rem}}
.lbl{{font:13px system-ui;fill:#1d2330}} .ax{{font:12px system-ui;fill:#5b6372}} .pr{{font:11px system-ui;fill:#fff}}
.key span{{display:inline-block;margin-right:1rem;font-size:.85rem;color:#5b6372}}
.key i{{display:inline-block;width:.8rem;height:.8rem;margin-right:.3rem;vertical-align:-1px}}
code{{background:#f1f2f5;padding:0 .25rem;border-radius:3px}}
</style>
<h1>Culprit</h1>
<div class="sub">{e(source)} · QNX {e(t['TRACE_SYS_RELEASE'])} on {e(t['TRACE_MACHINE'])} · {r['seconds']} s of kernel trace</div>
<div class="verdict">{'Every job met its deadline.' if ok else f"{r['late']} of {r['jobs']} jobs missed the deadline ({r['late_percent']}%)."}</div>
<table><tr><th>Thread</th><th>Deadline</th><th>Mean</th><th>99% under</th><th>Worst</th></tr>
<tr><td>{e(r['thread'])}</td><td>{ms(r['deadline_us'])}</td><td>{ms(r['mean_response_us'])}</td>
<td>{ms(r['p99_response_us'])}</td><td>{ms(r['worst_response_us'])}</td></tr></table>"""]
    for i, f in enumerate(r["findings"], 1):
        total = sum(f["time_us"].values()) or 1
        parts = ", ".join(f"{CAUSE_WORD[c]} {100 * v / total:.0f}%" for c, v in f["time_us"].items()
                          if v / total >= 0.01)
        b.append(f'<div class="card"><h2>Cause {i}: {e(f["title"])}</h2>'
                 f'<div class="sub">{f["jobs"]} late jobs</div><p>{e(f["what"])}</p>')
        if f["late_behind_them"]:
            b.append(f'<p>It happened {f["started_here"]} times. {f["late_behind_them"]} more jobs were '
                     f'late only because they started behind those.</p>')
        for s, p in f["server_priority_seen"].items():
            if p < f["victim_priority"]:
                b.append(f'<p class="proof">Proof: {e(s)} ran at priority {p} while serving a '
                         f'priority-{f["victim_priority"]} client. It did not inherit.</p>')
        for s, p in f.get("holder_priority_seen", {}).items():
            if p < f["victim_priority"]:
                b.append(f'<p class="proof">Proof: {e(s)} ran at priority {p} while holding a mutex a '
                         f'priority-{f["victim_priority"]} thread was waiting for. It did not inherit.</p>')
        b.append(f'<p>Where the time went: {e(parts)}.</p>')
        b.append(f'<p>Worst case: job {f["worst_job"]}, {ms(f["worst_response_us"])}, at {f["worst_at_s"]} s.</p>')
        b.append(_svg(f["example"]))
        b.append('<div class="key">' + "".join(f'<span><i style="background:{c}"></i>{e(n)}</span>'
                                               for c, n in LEGEND) + "</div>")
        b.append(f'<p class="sub">Check it yourself: trace lines '
                 f'{", ".join(map(str, f["evidence_lines"][:8]))}.</p>')
        b.append(f'<div class="fix"><b>Fix.</b> {e(f["fix"])}</div></div>')
    data = json.dumps(r).replace("</", "<\\/")  # outside the f-string: Python < 3.12 rejects a backslash there
    b.append(f'<script type="application/json" id="data">{data}</script></html>')
    return "\n".join(b)
