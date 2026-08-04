#!/usr/bin/env python3
"""
trends_image.py - картинка-дашборд по velocity-trends.

Вход:
  --data PATH   trends_data.json от trends_process.py (default /tmp/trends_data.json)
  --out PATH    путь к .html (default output/velocity-trends/trends-YYYY-MM-DD.html)
  --no-png      не рендерить PNG, оставить только HTML

Пишет самодостаточный .html и рядом .png (headless Chrome). Если Chrome не найден -
HTML остаётся, PNG пропускается с предупреждением.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from jira_time import TZ  # noqa: E402

WIDTH, FALLBACK_HEIGHT = 1280, 900

CHROME_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]

TEMPLATE = r"""<!doctype html>
<meta charset="utf-8">
<title>Velocity Trends</title>
<style>
  :root {
    --bg: #0f1216; --card: #171b21; --line: #262c35;
    --fg: #e8edf3; --dim: #8a94a3;
    --accent: #f5c518; --good: #3ecf8e; --warn: #f0883e; --bad: #f2555a; --blue: #58a6ff;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; width: 1280px;
    background: var(--bg); color: var(--fg);
    font: 14px/1.45 -apple-system, "SF Pro Text", "Inter", system-ui, sans-serif;
    padding: 28px 32px 24px;
  }
  header { display: flex; align-items: baseline; gap: 14px; margin-bottom: 20px; }
  h1 { font-size: 26px; margin: 0; letter-spacing: -.4px; }
  h1 .b { color: var(--accent); }
  header .meta { color: var(--dim); font-size: 13px; margin-left: auto; }
  .kpis { display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 16px; }
  .kpi { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; }
  .kpi .l { color: var(--dim); font-size: 11px; text-transform: uppercase; letter-spacing: .6px; }
  .kpi .v { font-size: 26px; font-weight: 640; letter-spacing: -.5px; margin-top: 2px; }
  .kpi .v u { font-size: 14px; color: var(--dim); text-decoration: none; font-weight: 400; }
  .kpi .s { color: var(--dim); font-size: 12px; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px 8px; }
  .card h2 { font-size: 13px; margin: 0 0 2px; font-weight: 600; }
  .legend { display: flex; gap: 14px; font-size: 11px; color: var(--dim); margin-bottom: 4px; }
  .legend i { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 5px; vertical-align: -1px; }
  svg { display: block; width: 100%; }
  .notes { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
  .note { background: var(--card); border: 1px solid var(--line); border-left: 3px solid var(--warn);
          border-radius: 7px; padding: 7px 11px; font-size: 12.5px; color: #cdd6e0; }
  .note.red { border-left-color: var(--bad); }
  .note.good { border-left-color: var(--good); }
  footer { color: var(--dim); font-size: 11.5px; margin-top: 14px; text-align: right; }
</style>

<header>
  <h1>Velocity Trends <span class="b">·</span> <span id="proj"></span></h1>
  <span class="meta" id="meta"></span>
</header>

<div class="kpis" id="kpis"></div>

<div class="grid">
  <div class="card">
    <h2>Velocity</h2>
    <div class="legend"><span><i style="background:var(--accent)"></i>часов/день</span><span><i style="background:var(--blue)"></i>задач/день</span></div>
    <div id="c1"></div>
  </div>
  <div class="card">
    <h2>Predictability</h2>
    <div class="legend"><span><i style="background:var(--good)"></i>% завершения спринта</span></div>
    <div id="c2"></div>
  </div>
  <div class="card">
    <h2>Inflow / Rollover</h2>
    <div class="legend"><span><i style="background:var(--warn)"></i>inflow %</span><span><i style="background:var(--bad)"></i>rollover %</span></div>
    <div id="c3"></div>
  </div>
  <div class="card">
    <h2>KTLO / Flow Efficiency</h2>
    <div class="legend"><span><i style="background:var(--bad)"></i>KTLO %</span><span><i style="background:var(--good)"></i>flow efficiency %</span></div>
    <div id="c4"></div>
  </div>
</div>

<div class="notes" id="notes"></div>
<footer id="foot"></footer>

<script>
const D = __DATA__;
const S = D.sprints;

document.getElementById('proj').textContent = D.project;
document.getElementById('meta').textContent = D.meta;
document.getElementById('foot').textContent = D.footer;
document.getElementById('kpis').innerHTML = D.kpis.map(k =>
  `<div class="kpi"><div class="l">${k.l}</div>` +
  `<div class="v"${k.warn ? ' style="color:var(--warn)"' : ''}>${k.v}<u>${k.u || ''}</u></div>` +
  `<div class="s">${k.s}</div></div>`).join('');
document.getElementById('notes').innerHTML = D.notes.map(n =>
  `<div class="note ${n.level}">${n.text}</div>`).join('');

const W = 580, H = 190, P = {t: 12, r: 8, b: 22, l: 34, in: 14};
const x = i => P.l + P.in + i * (W - P.l - P.r - P.in * 2) / (S.length - 1);
const nice = v => { const m = Math.pow(10, Math.floor(Math.log10(v || 1)));
                    return Math.ceil(v / (m / 2)) * (m / 2); };

// chart(id, {bars, lines, max, max2}) — bars/lines: {v: [...], color, right: bool}
function chart(id, o) {
  const max = o.max, max2 = o.max2;
  const y = (v, r) => P.t + (1 - v / (r ? max2 : max)) * (H - P.t - P.b);
  let s = '';
  for (let g = 0; g <= 4; g++) {
    const yy = y(max * g / 4);
    s += `<line x1="${P.l}" y1="${yy}" x2="${W - P.r}" y2="${yy}" stroke="#262c35" stroke-width="1"/>`;
    s += `<text x="${P.l - 6}" y="${yy + 3.5}" fill="#8a94a3" font-size="9" text-anchor="end">${+(max * g / 4).toFixed(1)}</text>`;
    if (max2) s += `<text x="${W - P.r + 3}" y="${yy + 3.5}" fill="#8a94a3" font-size="9">${+(max2 * g / 4).toFixed(1)}</text>`;
  }
  const bw = (W - P.l - P.r) / S.length * 0.52;
  for (const b of o.bars || [])
    b.v.forEach((v, i) => { if (v == null) return;
      s += `<rect x="${x(i) - bw / 2}" y="${y(v)}" width="${bw}" height="${Math.max(0, y(0) - y(v))}" rx="2" fill="${b.color}" opacity=".85"/>`; });
  for (const l of o.lines || []) {
    const pts = l.v.map((v, i) => v == null ? null : [x(i), y(v, l.right)]).filter(Boolean);
    s += `<polyline points="${pts.map(p => p.join(',')).join(' ')}" fill="none" stroke="${l.color}" stroke-width="2.2" stroke-linejoin="round"/>`;
    s += pts.map(p => `<circle cx="${p[0]}" cy="${p[1]}" r="3" fill="${l.color}" stroke="#171b21" stroke-width="1.4"/>`).join('');
  }
  s += S.map((n, i) => `<text x="${x(i)}" y="${H - 6}" fill="#8a94a3" font-size="9.5" text-anchor="middle">${n}</text>`).join('');
  document.getElementById(id).innerHTML = `<svg viewBox="0 0 ${W} ${H}">${s}</svg>`;
}

const C = getComputedStyle(document.documentElement);
const c = n => C.getPropertyValue('--' + n).trim();
const mx = a => nice(Math.max(...a.filter(v => v != null), 0));

chart('c1', {max: mx(D.velocity_hours), max2: mx(D.velocity_tasks),
             bars: [{v: D.velocity_hours, color: c('accent')}],
             lines: [{v: D.velocity_tasks, color: c('blue'), right: true}]});
chart('c2', {max: 100, bars: [{v: D.completion, color: c('good')}]});
chart('c3', {max: mx(D.inflow.concat(D.rollover)),
             lines: [{v: D.inflow, color: c('warn')}, {v: D.rollover, color: c('bad')}]});
chart('c4', {max: 100, lines: [{v: D.ktlo, color: c('bad')}, {v: D.flow, color: c('good')}]});

// высоту страницы снимает trends_image.py через --dump-dom, чтобы кадрировать PNG
document.body.dataset.h = Math.ceil(document.body.scrollHeight) + 24;
</script>
"""


def col(sprints, key):
    return [s.get(key) for s in sprints]


def build_data(data):
    sprints = data["sprints"]
    last = sprints[-1]
    inflow = col(sprints, "inflow_pct")
    recent_inflow = [v for v in inflow[-3:] if v is not None]
    avg_inflow = round(sum(recent_inflow) / len(recent_inflow)) if recent_inflow else None
    today = datetime.now(TZ).strftime("%Y-%m-%d")

    kpis = [
        {"l": "Velocity (3 спринта)", "v": data.get("avg_velocity_last3"), "u": " зад/день",
         "s": f"{data.get('avg_velocity_hours_last3')} ч/день"},
        {"l": f"Predictability S{last['number']}", "v": f"{last['completion_pct']}%",
         "s": f"{last['done_count']} из {last['active_count']} задач"},
        {"l": "Inflow (сред. 3)", "v": f"{avg_inflow}%", "warn": (avg_inflow or 0) > 20,
         "s": "порог 20%"},
        {"l": f"Rollover S{last['number']}", "v": f"{last.get('rollover_pct')}%",
         "warn": (last.get("rollover_pct") or 0) >= 25,
         "s": f"{last.get('rollover_count')} переходящих"},
        {"l": "Рекоменд. объём", "v": data.get("capacity_hours_recommendation"), "u": " ч",
         "s": f"~{data.get('capacity_recommendation')} задач на спринт"},
    ]

    return {
        "project": config.jira()["project_key"],
        "meta": f"Sprint {sprints[0]['number']} - Sprint {last['number']} · "
                f"{len(sprints)} спринтов · {today}",
        "footer": "scrumabanana · /velocity-trends · Jira + GitLab MCP, read-only",
        "sprints": [s["number"] for s in sprints],
        "velocity_hours": col(sprints, "velocity_hours_per_day"),
        "velocity_tasks": col(sprints, "velocity_per_day"),
        "completion": col(sprints, "completion_pct"),
        "inflow": inflow,
        "rollover": col(sprints, "rollover_pct"),
        "ktlo": col(sprints, "ktlo_pct_hours"),
        "flow": col(sprints, "flow_efficiency_pct"),
        "kpis": kpis,
        "notes": [{"text": i["text"], "level": i.get("level", "yellow")}
                  for i in (data.get("insights") or [])],
    }


def render_png(html_path):
    """Два прохода Chrome: --dump-dom снимает реальную высоту страницы, второй кадрирует PNG."""
    chrome = next((p for p in CHROME_PATHS if os.path.exists(p)), None)
    if not chrome:
        print("Chrome не найден - PNG пропущен, HTML на месте", file=sys.stderr)
        return None

    base = [chrome, "--headless", "--disable-gpu", "--hide-scrollbars",
            "--virtual-time-budget=2000", f"--window-size={WIDTH},{FALLBACK_HEIGHT}"]
    dom = subprocess.run(base + ["--dump-dom", html_path],
                         capture_output=True, text=True).stdout
    m = re.search(r'data-h="(\d+)"', dom)
    height = int(m.group(1)) if m else FALLBACK_HEIGHT

    png = os.path.splitext(html_path)[0] + ".png"
    subprocess.run([
        chrome, "--headless", "--disable-gpu", "--hide-scrollbars",
        "--force-device-scale-factor=2", f"--window-size={WIDTH},{height}",
        f"--screenshot={png}", "--virtual-time-budget=2000", html_path,
    ], check=True, capture_output=True)
    return png, WIDTH * 2, height * 2


def self_check():
    def sprint(n, **kw):
        base = dict(number=n, completion_pct=50.0, done_count=5, active_count=10,
                    inflow_pct=10.0, rollover_pct=20.0, rollover_count=2,
                    velocity_hours_per_day=8.0, velocity_per_day=1.0,
                    ktlo_pct_hours=15.0, flow_efficiency_pct=60.0)
        base.update(kw)
        return base

    data = {
        "sprints": [sprint(1), sprint(2, inflow_pct=30.0), sprint(3, inflow_pct=40.0, rollover_pct=44.0)],
        "avg_velocity_last3": 1.0, "avg_velocity_hours_last3": 8.0,
        "capacity_recommendation": 10, "capacity_hours_recommendation": 80,
        "insights": [{"text": "тест", "level": "red"}],
    }
    d = build_data(data)
    assert d["sprints"] == [1, 2, 3], d["sprints"]
    assert d["inflow"] == [10.0, 30.0, 40.0], d["inflow"]
    # inflow-KPI = среднее по последним трём, помечается warn выше порога
    assert d["kpis"][2]["v"] == "27%", d["kpis"][2]
    assert d["kpis"][2]["warn"] is True
    assert d["kpis"][3]["warn"] is True  # rollover 44% >= 25
    assert d["notes"] == [{"text": "тест", "level": "red"}]

    html = TEMPLATE.replace("__DATA__", json.dumps(d, ensure_ascii=False))
    assert "__DATA__" not in html and "const D = {" in html

    # спринт без части метрик не должен ронять рендер - в графиках это дырка (null)
    d2 = build_data({"sprints": [sprint(1, rollover_pct=None), sprint(2)], "insights": []})
    assert d2["rollover"] == [None, 20.0], d2["rollover"]

    print("trends_image self-check OK")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/trends_data.json")
    ap.add_argument("--out")
    ap.add_argument("--no-png", action="store_true")
    ap.add_argument("--self-check", action="store_true")
    args = ap.parse_args()

    if args.self_check:
        self_check()
        return

    with open(args.data) as f:
        data = json.load(f)
    if not data.get("sprints"):
        sys.exit("В trends_data.json нет спринтов - сначала запусти trends_process.py")

    out = args.out
    if not out:
        today = datetime.now(TZ).strftime("%Y-%m-%d")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out_dir = os.path.join(root, "output", "velocity-trends")
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, f"trends-{today}.html")

    html = TEMPLATE.replace("__DATA__", json.dumps(build_data(data), ensure_ascii=False))
    with open(out, "w") as f:
        f.write(html)
    print(f"Wrote {out}")

    if not args.no_png:
        res = render_png(os.path.abspath(out))
        if res:
            print(f"Wrote {res[0]} ({res[1]}x{res[2]})")


if __name__ == "__main__":
    main()
