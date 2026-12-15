#!/usr/bin/env python3
"""Generate your own Garmin Year in Sport page.

Your Garmin Personal API key stays on your machine: it is read from the
GARMIN_PERSONAL_API_KEY environment variable (or a local .env file that is
gitignored) and is only ever sent to Garmin. Never paste your API key into
any website.

Usage:
    cp .env.example .env   # fill in your key, name, year
    python3 generate.py    # writes index.html
"""
import json, collections, datetime, os, sys, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.abspath(__file__))

def load_env():
    env = dict(os.environ)
    path = os.path.join(BASE, '.env')
    if os.path.exists(path):
        for line in open(path, encoding='utf-8-sig'):
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env

ENV = load_env()
API_KEY = ENV.get('GARMIN_PERSONAL_API_KEY', '')
DISPLAY_NAME = ENV.get('DISPLAY_NAME', 'Your Name')
YEAR = int((ENV.get('YEAR') or '').strip() or datetime.date.today().year)
BASE_URL = ENV.get('GARMIN_BASE_URL', 'https://personal.connectapi.garmin.com').rstrip('/')
if not API_KEY:
    sys.exit('Set GARMIN_PERSONAL_API_KEY in .env (see .env.example).')

def http_json(url, method='GET', headers=None):
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=b'' if method == 'POST' else None)
    try:
        resp_ctx = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        hint = {401: 'check your API key', 403: 'check your API key',
                429: 'Garmin rate limit — wait a while and re-run'}.get(e.code, 'try again later')
        sys.exit(f'Garmin API error {e.code}: {hint}.')
    except urllib.error.URLError as e:
        sys.exit(f'Could not reach Garmin ({e.reason}). Check your connection and re-run.')
    with resp_ctx as resp:
        body = resp.read().decode('utf-8', 'replace')
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return body

token = http_json(f'{BASE_URL}/personalapitoken-service/personal-api/personal-api-key/token', method='POST',
                  headers={'Authorization': f'ApiKey {API_KEY}', 'Accept': '*/*'})
bearer = token if isinstance(token, str) else next(
    (token[k] for k in ('access_token', 'token', 'jwt', 'accessToken') if isinstance(token.get(k), str)), None)
if not bearer:
    sys.exit('Token exchange failed; check your API key.')
AUTH = {'Authorization': f'Bearer {bearer}', 'Accept': 'application/json'}

RUN_TYPES = {'running', 'treadmill_running', 'track_running'}
raw_acts, start = [], 0
while True:
    page = http_json(f'{BASE_URL}/activitylist-service/activities/search/activities?start={start}&limit=100', headers=AUTH)
    items = page if isinstance(page, list) else page.get('activities', [])
    if not items:
        break
    raw_acts.extend(items)
    dates = [(a.get('startTimeLocal') or '')[:4] for a in items]
    if all(d and int(d) < YEAR for d in dates):
        break
    start += len(items)
    if len(items) < 100:
        break

cache_path = os.path.join(BASE, 'polylines.json')
polylines = json.load(open(cache_path, encoding='utf-8')) if os.path.exists(cache_path) else {}

def route_for(aid):
    if str(aid) in polylines:
        return polylines[str(aid)]
    try:
        detail = http_json(f'{BASE_URL}/activity-service/activity/{aid}/details', headers=AUTH)
        pts = ((detail.get('geoPolylineDTO') or {}).get('polyline') or [])
        pts = [[round(p['lat'], 5), round(p['lon'], 5)] for p in pts if p.get('lat') and p.get('lon')]
        if len(pts) > 160:
            step = len(pts) / 160
            pts = [pts[int(i * step)] for i in range(160)]
    except (Exception, SystemExit):
        return []  # transient failure: don't cache, retry on next run
    polylines[str(aid)] = pts
    return pts

# Prefetch missing route polylines in parallel (first run only; cached after).
_want = []
for a in raw_acts:
    typ = (a.get('activityType') or {}).get('typeKey') or a.get('activityType', '')
    date = (a.get('startTimeLocal') or '')[:10]
    if typ in RUN_TYPES and date.startswith(str(YEAR)) and str(a.get('activityId')) not in polylines:
        _want.append(a.get('activityId'))
if _want:
    print(f'Fetching {len(_want)} route maps (first run only, cached after)...')
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i, _ in enumerate(pool.map(route_for, _want), 1):
            if i % 25 == 0 or i == len(_want):
                print(f'  {i}/{len(_want)} routes')
    json.dump(polylines, open(cache_path, 'w', encoding='utf-8'))

acts = []
for a in raw_acts:
    typ = (a.get('activityType') or {}).get('typeKey') or a.get('activityType', '')
    date = (a.get('startTimeLocal') or '')[:10]
    if typ not in RUN_TYPES or not date.startswith(str(YEAR)):
        continue
    dist, dur = a.get('distance') or 0, a.get('duration') or 0
    pace = (dur / (dist / 1000)) if dist and dur else None
    acts.append({
        'id': a.get('activityId'), 'name': a.get('activityName') or 'Run', 'type': typ, 'date': date,
        'km': round(dist / 1000, 2), 'dur': round(dur),
        'pace': round(pace) if pace else None,
        'elev': round(a.get('elevationGain') or 0),
        'cal': round(a.get('calories') or 0),
        'hr': round(a['averageHR']) if a.get('averageHR') else None,
        'route': route_for(a.get('activityId')),
    })
acts.sort(key=lambda a: a['date'])
json.dump(polylines, open(cache_path, 'w', encoding='utf-8'))
if not acts:
    sys.exit(f'No running activities found for {YEAR}.')
print(f'{len(acts)} runs in {YEAR}')

months = []
for m in range(1, 13):
    key = f'{YEAR}-{m:02d}'
    sel = [a for a in acts if a['date'].startswith(key)]
    months.append({'key': key, 'label': datetime.date(YEAR, m, 1).strftime('%b'),
                   'km': round(sum(a['km'] for a in sel), 1), 'runs': len(sel)})
max_km = max(m['km'] for m in months) or 1
for m in months:
    m['h'] = max(4, round(m['km'] / max_km * 100))

tot_km = round(sum(a['km'] for a in acts), 1)
tot_h = round(sum(a['dur'] for a in acts) / 3600)
tot_elev = sum(a['elev'] for a in acts)
active_days = len(set(a['date'] for a in acts))
avg_km = round(tot_km / len(acts), 1) if acts else 0
weeks = collections.Counter()
for a in acts:
    d = datetime.date.fromisoformat(a['date'])
    weeks[d - datetime.timedelta(days=d.weekday())] += 1
ws = sorted(weeks); best = cur = 1
for a, b in zip(ws, ws[1:]):
    cur = cur + 1 if (b - a).days == 7 else 1
    best = max(best, cur)
longest = max(acts, key=lambda a: a['km'])
fast_candidates = [a for a in acts if a['km'] >= 5 and a['pace']]
fast = min(fast_candidates, key=lambda a: a['pace']) if fast_candidates else None
fast_card = (f'<div class="card"><div class="num">{fast["pace"]//60}:{fast["pace"]%60:02d} /km</div>'
             f'<div class="lab">Fastest run over 5 km — {fast["km"]} km on {fast["date"]}</div></div>') if fast else ''
big_month = max(months, key=lambda m: m['km'])
wkm = collections.Counter()
for a in acts:
    d = datetime.date.fromisoformat(a['date'])
    wkm[d - datetime.timedelta(days=d.weekday())] += a['km']
big_week_start, big_week_km = max(wkm.items(), key=lambda kv: kv[1])

def pace_str(s):
    return f"{s//60}:{s%60:02d}" if s else '—'

DATA = json.dumps({'acts': acts, 'months': months}, separators=(',', ':'))

bars = ''.join(
    f'<div class="bar-col" onclick="showMonth(\'{m["key"]}\',\'{m["label"]} {YEAR}\')" title="{m["label"]}: {m["km"]} km, {m["runs"]} runs — click to view">'
    f'<div class="bar-val">{round(m["km"])}</div><div class="bar" style="height:{m["h"]}%"></div>'
    f'<div class="bar-lab">{m["label"]}</div></div>' for m in months)

TODAY = datetime.date.today().isoformat()
html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{DISPLAY_NAME} — {YEAR} Year in Sport</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>if(!window.L){{document.write('<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"><\\/script>');}}</script>
<style>
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{ font-family:-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; background:#0B1020; color:#f5f5f7; }}
  .wrap {{ max-width:880px; margin:0 auto; padding:48px 20px 64px; }}
  .kicker {{ color:#2DD4BF; font-weight:700; letter-spacing:4px; font-size:13px; text-transform:uppercase; }}
  h1 {{ font-family:Georgia,'Times New Roman',serif; font-size:56px; font-weight:600; letter-spacing:.5px; line-height:1.05; margin:12px 0 8px; color:#F2E8D5; }}
  .sub {{ color:#9FB0C9; font-size:17px; margin-bottom:40px; }}
  .hero {{ background:linear-gradient(135deg,#13294B,#0E4D4A); border:1px solid #C9A86A; border-radius:20px; padding:36px; margin-bottom:20px; box-shadow:0 18px 44px rgba(0,0,0,.45); }}
  .hero .big {{ font-family:Georgia,'Times New Roman',serif; font-size:80px; font-weight:600; line-height:1; color:#E3C98F; }}
  .hero .label {{ font-size:16px; opacity:.92; margin-top:6px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:16px; margin-bottom:20px; }}
  .card {{ background:#121A2E; border:1px solid #22304D; border-radius:16px; padding:22px; }}
  .card .num {{ font-size:36px; font-weight:800; }}
  .card .lab {{ color:#9FB0C9; font-size:14px; margin-top:4px; }}
  .clickable {{ cursor:pointer; transition:border-color .15s, transform .15s; }}
  .clickable:hover {{ border-color:#C9A86A; transform:translateY(-2px); }}
  .hint {{ color:#C9A86A; font-size:12px; font-weight:600; margin-top:8px; }}
  h2 {{ font-size:24px; margin:36px 0 16px; }}
  .chart {{ background:#121A2E; border:1px solid #22304D; border-radius:16px; padding:24px; }}
  .bars {{ display:flex; align-items:flex-end; gap:8px; height:180px; }}
  .bar-col {{ flex:1; display:flex; flex-direction:column; align-items:center; justify-content:flex-end; height:100%; cursor:pointer; }}
  .bar-col:hover .bar {{ background:#E3C98F; }}
  .bar {{ width:100%; max-width:44px; background:linear-gradient(180deg,#2DD4BF,#C9A86A); border-radius:6px 6px 0 0; }}
  .bar-val {{ font-size:11px; color:#9FB0C9; margin-bottom:6px; }}
  .bar-lab {{ font-size:12px; color:#9FB0C9; margin-top:8px; }}
  .hl {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:16px; }}
  .hl .card .num {{ font-size:30px; color:#C9A86A; }}
  .foot {{ color:#7186A8; font-size:13px; margin-top:44px; line-height:1.6; }}
  #listSection {{ display:none; margin-top:36px; }}
  .list-head {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:16px; }}
  .close-btn {{ background:#22304D; color:#f5f5f7; border:none; border-radius:10px; padding:8px 16px; cursor:pointer; font-size:14px; }}
  .act {{ display:flex; gap:16px; background:#121A2E; border:1px solid #22304D; border-radius:16px; padding:16px; margin-bottom:12px; cursor:pointer; align-items:center; }}
  .act:hover {{ border-color:#C9A86A; }}
  .act canvas {{ width:120px; height:90px; border-radius:10px; background:#0D1526; flex-shrink:0; }}
  .act .name {{ font-weight:700; font-size:16px; }}
  .act .meta {{ color:#9FB0C9; font-size:13px; margin-top:4px; line-height:1.55; }}
  .act .dist {{ margin-left:auto; text-align:right; flex-shrink:0; }}
  .act .dist .n {{ font-size:24px; font-weight:800; color:#C9A86A; }}
  #modal {{ display:none; position:fixed; inset:0; background:rgba(0,0,0,.88); z-index:50; }}
  #modalBox {{ max-width:860px; margin:4vh auto; background:#0F1830; border-radius:18px; overflow:hidden; width:94%; }}
  #map {{ width:100%; height:56vh; background:#0D1526; }}
  #mapCanvas {{ width:100%; height:56vh; display:block; background:#0D1526; }}
  .modal-body {{ padding:20px 24px 24px; }}
  .modal-title {{ font-size:24px; font-weight:800; color:#FFFFFF; letter-spacing:.2px; }}
  .modal-meta {{ margin:14px 0 18px; display:grid; grid-template-columns:1fr 1fr; gap:8px 28px; }}
  .stat-row {{ display:flex; justify-content:space-between; align-items:baseline; border-bottom:1px solid #1E2C47; padding:6px 0; }}
  .stat-lab {{ color:#7E8FAD; font-size:12px; font-weight:700; letter-spacing:1.2px; text-transform:uppercase; }}
  .stat-val {{ font-size:16px; font-weight:700; font-variant-numeric:tabular-nums; }}
  .v-date {{ color:#E8EEF7; }} .v-dist {{ color:#2DD4BF; }} .v-dur {{ color:#C9A86A; }}
  .v-pace {{ color:#7DD3FC; }} .v-elev {{ color:#A3E635; }} .v-hr {{ color:#FB7185; }} .v-cal {{ color:#FBBF24; }}
  @media (max-width:640px) {{ .modal-meta {{ grid-template-columns:1fr; }} }}
  .controls {{ display:flex; gap:12px; align-items:center; }}
  .play-btn {{ background:#C9A86A; color:#fff; border:none; border-radius:12px; padding:12px 26px; font-size:16px; font-weight:700; cursor:pointer; }}
  .prog {{ flex:1; height:8px; background:#22304D; border-radius:4px; overflow:hidden; }}
  .prog-fill {{ height:100%; width:0%; background:#FFFFFF; border-radius:4px; }}
  .live {{ font-variant-numeric:tabular-nums; font-weight:800; min-width:130px; text-align:right; color:#2DD4BF; font-size:16px; }}
  @media (max-width:640px) {{
    .wrap {{ padding:28px 14px 48px; }}
    h1 {{ font-size:36px; }}
    .sub {{ font-size:15px; margin-bottom:24px; }}
    .hero {{ padding:24px; }}
    .hero .big {{ font-size:52px; }}
    .grid {{ grid-template-columns:1fr 1fr; gap:10px; }}
    .card {{ padding:16px; }}
    .card .num {{ font-size:26px; }}
    .chart {{ padding:16px 10px; }}
    .bars {{ gap:4px; height:150px; }}
    .bar-val {{ font-size:9px; }}
    .bar-lab {{ font-size:10px; }}
    .act {{ flex-wrap:wrap; gap:10px; padding:12px; }}
    .act canvas {{ width:100%; height:110px; }}
    .act .dist {{ margin-left:0; text-align:left; }}
    .act .dist .n {{ font-size:20px; }}
    #modalBox {{ margin:0; width:100%; height:100%; border-radius:0; }}
    #map {{ height:52vh; }}
    #mapCanvas {{ height:52vh; }}
    .controls {{ flex-wrap:wrap; }}
    .live {{ min-width:0; }}
  }}

</style>
</head>
<body>
<div class="wrap">
  <div class="kicker">{YEAR} Year in Sport</div>
  <h1>{DISPLAY_NAME}</h1>
  <div class="sub">Running recap · Jan 1 – Dec 31, {YEAR}</div>

  <div class="hero">
    <div class="big">{tot_km:,.0f} km</div>
    <div class="label">total running distance in {YEAR}</div>
  </div>

  <div class="grid">
    <div class="card clickable" onclick="showAll()"><div class="num">{len(acts)}</div><div class="lab">Runs</div><div class="hint">Tap to view all activities →</div></div>
    <div class="card"><div class="num">{tot_h} h</div><div class="lab">time on feet</div></div>
    <div class="card"><div class="num">{tot_elev:,} m</div><div class="lab">elevation gain</div></div>
    <div class="card"><div class="num">{active_days}</div><div class="lab">active days</div></div>
    <div class="card"><div class="num">{avg_km} km</div><div class="lab">average run</div></div>
    <div class="card"><div class="num">{best} wks</div><div class="lab">longest weekly streak</div></div>
  </div>

  <h2>Monthly Distances (km)</h2>
  <div class="chart"><div class="bars">{bars}</div></div>

  <div id="listSection">
    <div class="list-head"><h2 id="listTitle" style="margin:0"></h2>
    <button class="close-btn" onclick="hideList()">Close ✕</button></div>
    <div id="actList"></div>
  </div>

  <h2>Highlights</h2>
  <div class="hl">
    <div class="card"><div class="num">{longest['km']} km</div><div class="lab">Longest run — {longest['date']}</div></div>
    {fast_card}
    <div class="card"><div class="num">{round(big_week_km,1)} km</div><div class="lab">Biggest week — week of {big_week_start.isoformat()}</div></div>
    <div class="card"><div class="num">{big_month['km']} km</div><div class="lab">Biggest month — {big_month['label']} {YEAR} ({big_month['runs']} runs)</div></div>
    <div class="card"><div class="num">{sum(1 for a in acts if a['km']>=10)}</div><div class="lab">runs of 10 km or more</div></div>
    <div class="card"><div class="num">{sum(1 for a in acts if a['km']>=21.1)}</div><div class="lab">half-marathon-distance runs (21.1 km+)</div></div>
  </div>

  <div class="foot">Generated {TODAY}. Includes road, track, and treadmill runs recorded on Garmin.
  Tap Runs or any month to browse activities; tap an activity to replay its route. Generated with garmin-year-in-sport-template.</div>
</div>

<div id="modal" onclick="if(event.target===this)closeModal()">
  <div id="modalBox">
    <div id="map"></div><canvas id="mapCanvas" style="display:none"></canvas>
    <div class="modal-body">
      <div class="modal-title" id="mTitle"></div>
      <div class="modal-meta" id="mMeta"></div>
      <div class="controls">
        <button class="play-btn" id="playBtn" onclick="togglePlay()">▶ Replay</button>
        <div class="prog"><div class="prog-fill" id="progFill"></div></div>
        <div class="live" id="liveStats">0.0 km</div>
      </div>
    </div>
  </div>
</div>

<script>
const DATA = {DATA};
const byId = {{}}; DATA.acts.forEach(a => byId[a.id] = a);
function fmtDur(s) {{ const h=Math.floor(s/3600), m=Math.round(s%3600/60); return h? h+'h '+String(m).padStart(2,'0')+'m' : m+' min'; }}
function fmtPace(s) {{ return s? Math.floor(s/60)+':'+String(s%60).padStart(2,'0')+' /km' : '—'; }}
function fmtDate(d) {{ return new Date(d+'T00:00:00').toLocaleDateString('en-GB',{{day:'numeric',month:'short',year:'numeric'}}); }}

function drawThumb(cv, route) {{
  const ctx = cv.getContext('2d'); const W=cv.width, H=cv.height;
  ctx.fillStyle='#0D1526'; ctx.fillRect(0,0,W,H);
  if (!route || route.length<2) {{ ctx.fillStyle='#55556a'; ctx.font='13px sans-serif'; ctx.fillText('No GPS route', 18, H/2); return; }}
  const lats=route.map(p=>p[0]), lons=route.map(p=>p[1]);
  const minLa=Math.min(...lats), maxLa=Math.max(...lats), minLo=Math.min(...lons), maxLo=Math.max(...lons);
  const pad=10, sx=(W-2*pad)/Math.max(maxLo-minLo,1e-6), sy=(H-2*pad)/Math.max(maxLa-minLa,1e-6), s=Math.min(sx,sy);
  const ox=(W-(maxLo-minLo)*s)/2, oy=(H-(maxLa-minLa)*s)/2;
  ctx.strokeStyle='#C9A86A'; ctx.lineWidth=2.5; ctx.lineJoin='round'; ctx.beginPath();
  route.forEach((p,i)=>{{ const x=ox+(p[1]-minLo)*s, y=H-(oy+(p[0]-minLa)*s); i?ctx.lineTo(x,y):ctx.moveTo(x,y); }});
  ctx.stroke();
  const p0=route[0], p1=route[route.length-1];
  ctx.fillStyle='#2ecc71'; ctx.beginPath(); ctx.arc(ox+(p0[1]-minLo)*s, H-(oy+(p0[0]-minLa)*s), 4, 0, 7); ctx.fill();
  ctx.fillStyle='#f5f5f7'; ctx.beginPath(); ctx.arc(ox+(p1[1]-minLo)*s, H-(oy+(p1[0]-minLa)*s), 4, 0, 7); ctx.fill();
}}

function renderList(title, list) {{
  document.getElementById('listTitle').textContent = title + ' (' + list.length + ')';
  const el = document.getElementById('actList'); el.innerHTML='';
  list.forEach(a => {{
    const d=document.createElement('div'); d.className='act'; d.onclick=()=>openActivity(a.id);
    d.innerHTML = '<canvas width="240" height="180"></canvas><div><div class="name"></div><div class="meta"></div></div>'
      + '<div class="dist"><div class="n">'+a.km.toFixed(2)+' km</div><div class="meta">'+fmtPace(a.pace)+'</div></div>';
    d.querySelector('.name').textContent = a.name;
    d.querySelectorAll('.meta')[0].innerHTML =
      fmtDate(a.date)+' · '+fmtDur(a.dur)+' · Pace '+fmtPace(a.pace)+' · ↑ '+a.elev+' m'
      + (a.hr? ' · ♥ '+a.hr+' bpm':'') + ' · '+a.cal+' kcal';
    el.appendChild(d);
    drawThumb(d.querySelector('canvas'), a.route);
  }});
  const sec=document.getElementById('listSection'); sec.style.display='block';
  sec.scrollIntoView({{behavior:'smooth'}});
}}
function showAll() {{ renderList('All Runs — {YEAR}', DATA.acts); }}
function showMonth(key, label) {{ renderList(label, DATA.acts.filter(a=>a.date.startsWith(key))); }}
function hideList() {{ document.getElementById('listSection').style.display='none'; }}

let cur=null, prog=0, playing=false, anim=null, map=null, marker=null, trail=null, useLeaflet=false;
function project(route, W, H, zoom, focus) {{
  const lats=route.map(p=>p[0]), lons=route.map(p=>p[1]);
  const minLa=Math.min(...lats), maxLa=Math.max(...lats), minLo=Math.min(...lons), maxLo=Math.max(...lons);
  const pad=36, sx=(W-2*pad)/Math.max(maxLo-minLo,1e-6), sy=(H-2*pad)/Math.max(maxLa-minLa,1e-6);
  const base=Math.min(sx,sy)*zoom;
  const cLa=focus?focus[0]:(minLa+maxLa)/2, cLo=focus?focus[1]:(minLo+maxLo)/2;
  return p=>[W/2+(p[1]-cLo)*base, H/2-(p[0]-cLa)*base];
}}
function drawScene() {{
  const cv=document.getElementById('mapCanvas');
  const W=cv.clientWidth, H=cv.clientHeight;
  if (cv.width!==W*2) {{ cv.width=W*2; cv.height=H*2; }}
  const ctx=cv.getContext('2d'); ctx.setTransform(2,0,0,2,0,0);
  ctx.fillStyle='#0D1526'; ctx.fillRect(0,0,W,H);
  ctx.strokeStyle='#1B2947'; ctx.lineWidth=1;
  for(let x=0;x<W;x+=44){{ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,H);ctx.stroke();}}
  for(let y=0;y<H;y+=44){{ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(W,y);ctx.stroke();}}
  if (!cur.route || cur.route.length<2) {{
    ctx.fillStyle='#9FB0C9'; ctx.font='16px sans-serif'; ctx.textAlign='center';
    ctx.fillText('No GPS route for this activity', W/2, H/2); return;
  }}
  const route=cur.route, idx=Math.min(route.length-1, Math.floor(prog*(route.length-1)));
  const zoom = prog>0 ? 2.2 : 1;
  const focus = prog>0 ? route[idx] : null;
  const pr=project(route,W,H,zoom,focus);
  ctx.strokeStyle='rgba(201,168,106,.35)'; ctx.lineWidth=3; ctx.lineJoin='round'; ctx.beginPath();
  route.forEach((p,i)=>{{const q=pr(p); i?ctx.lineTo(q[0],q[1]):ctx.moveTo(q[0],q[1]);}}); ctx.stroke();
  if (idx>0){{ ctx.strokeStyle='#C9A86A'; ctx.lineWidth=5; ctx.beginPath();
    route.slice(0,idx+1).forEach((p,i)=>{{const q=pr(p); i?ctx.lineTo(q[0],q[1]):ctx.moveTo(q[0],q[1]);}}); ctx.stroke(); }}
  const s0=pr(route[0]), f0=pr(route[route.length-1]);
  ctx.fillStyle='#2ecc71'; ctx.beginPath(); ctx.arc(s0[0],s0[1],6,0,7); ctx.fill();
  ctx.fillStyle='#f5f5f7'; ctx.beginPath(); ctx.arc(f0[0],f0[1],6,0,7); ctx.fill();
  const m0=pr(route[idx]);
  ctx.fillStyle='#C9A86A'; ctx.strokeStyle='#fff'; ctx.lineWidth=3;
  ctx.beginPath(); ctx.arc(m0[0],m0[1],10,0,7); ctx.fill(); ctx.stroke();
}}
function openActivity(id) {{
  cur=byId[id]; prog=0; playing=false;
  document.getElementById('modal').style.display='block';
  document.getElementById('mTitle').textContent=cur.name;
  const row=(lab,val,cls)=>'<div class="stat-row"><span class="stat-lab">'+lab+'</span><span class="stat-val '+cls+'">'+val+'</span></div>';
  document.getElementById('mMeta').innerHTML =
    row('Date', fmtDate(cur.date), 'v-date')
    + row('Distance', cur.km.toFixed(2)+' km', 'v-dist')
    + row('Duration', fmtDur(cur.dur), 'v-dur')
    + row('Pace', fmtPace(cur.pace), 'v-pace')
    + row('Elevation', '↑ '+cur.elev+' m', 'v-elev')
    + row('Heart Rate', cur.hr? '♥ '+cur.hr+' bpm' : '—', 'v-hr')
    + row('Calories', cur.cal+' kcal', 'v-cal');
  document.getElementById('playBtn').textContent='▶ Replay';
  document.getElementById('progFill').style.width='0%';
  document.getElementById('liveStats').textContent='0.0 km';
  useLeaflet = !!window.L && cur.route && cur.route.length>1;
  document.getElementById('map').style.display = useLeaflet ? 'block' : 'none';
  document.getElementById('mapCanvas').style.display = useLeaflet ? 'none' : 'block';
  if (useLeaflet) {{
    if (!map) {{ map=L.map('map'); L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}',{{attribution:'Esri, Maxar, Earthstar Geographics',maxZoom:18}}).addTo(map); L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{{z}}/{{y}}/{{x}}',{{maxZoom:18}}).addTo(map); }}
    if (trail) {{ map.removeLayer(trail); trail=null; }}
    if (marker) {{ map.removeLayer(marker); marker=null; }}
    if (window._full) {{ map.removeLayer(window._full); }}
    window._full=L.polyline(cur.route,{{color:'#C9A86A',weight:3,opacity:.35}}).addTo(map);
    trail=L.polyline([],{{color:'#C9A86A',weight:5}}).addTo(map);
    marker=L.circleMarker(cur.route[0],{{radius:8,color:'#fff',weight:2,fillColor:'#C9A86A',fillOpacity:1}}).addTo(map);
    setTimeout(()=>{{ map.invalidateSize(); map.fitBounds(L.latLngBounds(cur.route),{{padding:[30,30]}}); }},60);
  }} else requestAnimationFrame(drawScene);
}}
function closeModal() {{ stopAnim(); document.getElementById('modal').style.display='none'; }}
function stopAnim() {{ playing=false; if (anim) cancelAnimationFrame(anim); }}
function togglePlay() {{
  if (!cur.route || cur.route.length<2) return;
  if (playing) {{ stopAnim(); document.getElementById('playBtn').textContent='▶ Resume'; return; }}
  if (prog>=1) prog=0;
  playing=true; document.getElementById('playBtn').textContent='⏸ Pause';
  const DURATION=12000; let last=performance.now();
  function step(now) {{
    if (!playing) return;
    prog += (now-last)/DURATION; last=now;
    if (prog>=1) {{ prog=1; playing=false; document.getElementById('playBtn').textContent='↻ Replay again'; }}
    if (useLeaflet) {{
      const route=cur.route, idx=Math.min(route.length-1, Math.floor(prog*(route.length-1)));
      trail.setLatLngs(route.slice(0,idx+1)); marker.setLatLng(route[idx]);
      if (!map.getBounds().contains(route[idx])) map.panTo(route[idx]);
    }} else drawScene();
    document.getElementById('progFill').style.width=(prog*100)+'%';
    document.getElementById('liveStats').textContent=(cur.km*prog).toFixed(1)+' / '+cur.km.toFixed(1)+' km · '+fmtPace(cur.pace);
    if (playing) anim=requestAnimationFrame(step);
  }}
  anim=requestAnimationFrame(step);
}}
window.addEventListener('resize', ()=>{{ if(document.getElementById('modal').style.display==='block') drawScene(); }});
document.addEventListener('keydown', e=>{{ if(e.key==='Escape') closeModal(); }});
</script>
</body>
</html>
"""

out = os.path.join(BASE, 'index.html')
open(out, 'w', encoding='utf-8').write(html)
print('wrote', out, len(html), 'bytes;', len(acts), 'activities;',
      sum(1 for a in acts if len(a['route']) > 1), 'with routes')
