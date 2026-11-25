"""settings_ui.py — HTML5/CSS/JS mobile dashboard for FFBE-Forever settings."""

def get_settings_html() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0">
<title>FFBE-Forever Controls</title>
<style>
  :root {
    --bg: #0e1117;
    --card: #181d27;
    --border: #2b3548;
    --accent: #3b82f6;
    --accent-hover: #2563eb;
    --text: #f1f5f9;
    --subtext: #94a3b8;
    --success: #10b981;
    --gold: #f59e0b;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 16px;
    line-height: 1.5;
  }
  .container { max-width: 600px; margin: 0 auto; }
  header { text-align: center; margin-bottom: 24px; padding-bottom: 12px; border-bottom: 1px solid var(--border); }
  h1 { font-size: 24px; color: #60a5fa; letter-spacing: 0.5px; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 9999px; font-size: 11px; font-weight: 600; background: #1e3a8a; color: #93c5fd; margin-top: 4px; }
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px;
    margin-bottom: 16px;
    box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.3);
  }
  h2 { font-size: 16px; font-weight: 600; margin-bottom: 12px; color: #e2e8f0; display: flex; align-items: center; justify-content: space-between; }
  .row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
  .row:last-child { margin-bottom: 0; }
  label { font-size: 14px; font-weight: 500; }
  .desc { font-size: 12px; color: var(--subtext); margin-top: -8px; margin-bottom: 12px; }
  
  /* Switch */
  .switch { position: relative; display: inline-block; width: 48px; height: 26px; }
  .switch input { opacity: 0; width: 0; height: 0; }
  .slider { position: absolute; cursor: pointer; top: 0; left: 0; right: 0; bottom: 0; background-color: #334155; transition: .3s; border-radius: 26px; }
  .slider:before { position: absolute; content: ""; height: 20px; width: 20px; left: 3px; bottom: 3px; background-color: white; transition: .3s; border-radius: 50%; }
  input:checked + .slider { background-color: var(--accent); }
  input:checked + .slider:before { transform: translateX(22px); }

  /* Inputs */
  input[type="number"], select, input[type="text"] {
    background: #0f172a;
    border: 1px solid var(--border);
    border-radius: 8px;
    color: var(--text);
    padding: 8px 12px;
    font-size: 14px;
    width: 120px;
    text-align: right;
  }
  select { width: 100%; text-align: left; margin-bottom: 12px; }
  
  /* Buttons */
  button {
    background: var(--accent);
    color: white;
    border: none;
    border-radius: 8px;
    padding: 10px 16px;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    width: 100%;
    transition: background .2s;
  }
  button:hover { background: var(--accent-hover); }
  button.secondary { background: #334155; margin-top: 8px; }
  button.secondary:hover { background: #475569; }
  button.gold { background: #d97706; }
  button.gold:hover { background: #b45309; }

  /* Quick presets */
  .preset-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 12px; }
  .preset-btn { background: #1e293b; border: 1px solid var(--border); font-size: 12px; padding: 8px; border-radius: 6px; }
  .preset-btn:hover { background: #334155; }

  /* Banner Preview */
  .banner-box { background: #0f172a; border-radius: 8px; padding: 12px; margin-top: 8px; border: 1px solid var(--border); }
  .banner-title { font-weight: 600; color: #38bdf8; font-size: 14px; }
  .banner-meta { font-size: 12px; color: var(--subtext); margin-top: 4px; }
  .upcoming-item { padding: 6px 0; border-bottom: 1px solid #1e293b; font-size: 12px; }
  .upcoming-item:last-child { border-bottom: none; }

  .status-toast {
    position: fixed;
    bottom: 20px;
    left: 50%;
    transform: translateX(-50%);
    background: var(--success);
    color: white;
    padding: 8px 16px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 600;
    display: none;
    z-index: 999;
  }
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>FFBE-Forever</h1>
    <div class="badge">Classic Progression & Server Controls</div>
  </header>

  <!-- Game Language -->
  <div class="card" id="language_card">
    <h2>Game Language / 遊戲語言 <span id="lang_active" style="font-size:12px; color:var(--subtext)"></span></h2>
    <select id="lang_select"></select>
    <div class="desc" style="margin-top:0">
      Text, item names and story use the Global client's official translations, downloaded once from the
      public FFBE content archive on archive.org (about 0.5 GB per language).
      Restart the game after a change. Text added by this project stays English.
    </div>
    <div class="banner-box" id="lang_progress_box" style="display:none">
      <div class="banner-meta" id="lang_progress"></div>
      <div style="background:#1e293b; border-radius:4px; height:6px; margin-top:6px;">
        <div id="lang_bar" style="background:var(--accent); height:6px; border-radius:4px; width:0%"></div>
      </div>
    </div>
    <div class="banner-meta" id="lang_result" style="margin-bottom:8px"></div>
    <button onclick="setLanguage()" id="lang_apply">Apply Language</button>
    <button class="secondary" onclick="languageAction({action: 'cancel'})" id="lang_cancel" style="display:none">Cancel</button>
    <button class="secondary" onclick="removeLanguage()" id="lang_remove">Delete Downloaded Language Data</button>
  </div>

  <!-- Gameplay Mechanics -->
  <div class="card">
    <h2>Stamina (NRG)</h2>
    <div class="row">
      <label for="stamina_toggle">Infinite Stamina</label>
      <label class="switch">
        <input type="checkbox" id="stamina_toggle">
        <span class="slider"></span>
      </label>
    </div>
    <div class="desc">Off = Classic consumable stamina costs. On = Dungeons consume 0 NRG.</div>
  </div>

  <div class="card">
    <h2>Rewards & Progression Multipliers</h2>
    <div class="row">
      <label for="lapis_mult">Lapis Multiplier</label>
      <input type="number" id="lapis_mult" min="1" max="10" step="0.5" value="1.0">
    </div>
    <div class="desc">Multiplies all earned challenge, first-clear, and rank-up Lapis.</div>

    <div class="row">
      <label for="daily_lapis">Daily Login Lapis</label>
      <input type="number" id="daily_lapis" min="0" max="50000" step="50" value="250">
    </div>
    <div class="desc">Base Lapis granted every daily login.</div>

    <button onclick="saveMainSettings()">Save Gameplay Settings</button>
  </div>

  <!-- Historical Banner Timeline -->
  <div class="card">
    <h2>Historical Banner Timeline <span id="banner_count" style="font-size:12px; color:var(--subtext)"></span></h2>
    <label for="banner_mode" style="display:block; margin-bottom:6px;">Progression Mode</label>
    <select id="banner_mode" onchange="toggleBannerModeInputs()">
      <option value="auto_days">Auto-Advance by Days (Chronological)</option>
      <option value="manual">Manual Era Selection</option>
      <option value="all">Unlock All Historical Summons</option>
    </select>

    <div id="auto_days_box" class="row">
      <label for="days_per_banner">Days Per Banner</label>
      <input type="number" id="days_per_banner" min="1" max="30" value="7">
    </div>

    <div class="banner-box">
      <div style="font-size:11px; text-transform:uppercase; color:#94a3b8; font-weight:600;">Currently Active Banner</div>
      <div class="banner-title" id="active_banner_name">Loading...</div>
      <div class="banner-meta" id="active_banner_meta"></div>
    </div>

    <div style="margin-top:12px;">
      <div style="font-size:12px; font-weight:600; margin-bottom:6px;">Upcoming In Queue:</div>
      <div id="upcoming_list"></div>
    </div>

    <div style="margin-top:12px; display:flex; gap:8px;">
      <button class="secondary" onclick="advanceBanner(1)">Next Banner (+1)</button>
      <button class="secondary" onclick="advanceBanner(-1)">Previous (-1)</button>
    </div>
  </div>

  <!-- Mailbox Gifting -->
  <div class="card">
    <h2>Mailbox Dispatcher</h2>
    <div class="desc">Send custom rewards directly into your in-game mailbox.</div>
    <div class="preset-grid">
      <button class="preset-btn" onclick="sendGift('5,000 Lapis', [{'type': 50, 'id': 1, 'count': 5000}])">+5,000 Lapis</button>
      <button class="preset-btn" onclick="sendGift('100,000 Gil', [{'type': 20, 'id': 100000001, 'count': 100000}])">+100k Gil</button>
      <button class="preset-btn" onclick="sendGift('10x Rare Tickets', [{'type': 21, 'id': 10001, 'count': 10}])">+10 Tickets</button>
      <button class="preset-btn" onclick="sendGift('King Metal Minituar x10', [{'type': 10, 'id': 50000005, 'count': 10}])">+10 Cactuars</button>
    </div>

    <div style="border-top:1px solid var(--border); padding-top:12px; margin-top:8px;">
      <div class="row">
        <label>Custom Lapis Count</label>
        <input type="number" id="custom_lapis" min="100" max="1000000" step="500" value="1000">
      </div>
      <button class="gold" onclick="sendCustomLapis()">Send to Mailbox</button>
    </div>
  </div>
</div>

<div class="status-toast" id="toast">Settings Saved!</div>

<script>
let currentConfig = {};

async function loadStatus() {
  try {
    const res = await fetch('/api/config');
    const data = await res.json();
    currentConfig = data.config || {};
    document.getElementById('stamina_toggle').checked = !!currentConfig.stamina_infinite;
    document.getElementById('lapis_mult').value = currentConfig.lapis_multiplier || 1.0;
    document.getElementById('daily_lapis').value = currentConfig.daily_lapis_override || 250;
    document.getElementById('banner_mode').value = currentConfig.banner_progression_mode || 'auto_days';
    document.getElementById('days_per_banner').value = currentConfig.days_per_banner || 7;
    toggleBannerModeInputs();

    // Render Banners
    const prog = data.progression || {};
    document.getElementById('banner_count').textContent = `(Banner ${prog.current_index + 1} of ${prog.total})`;
    if (prog.active_banners && prog.active_banners.length > 0) {
      const cur = prog.active_banners[prog.active_banners.length - 1];
      document.getElementById('active_banner_name').textContent = cur.name || 'Standard Summon';
      document.getElementById('active_banner_meta').textContent = `Release Date: ${cur.release || 'Launch'} | Draws: ${cur.draws || 1}`;
    }
    const upEl = document.getElementById('upcoming_list');
    upEl.innerHTML = '';
    if (prog.upcoming_banners && prog.upcoming_banners.length > 0) {
      prog.upcoming_banners.forEach(b => {
        const item = document.createElement('div');
        item.className = 'upcoming_item';
        item.textContent = `• ${b.name} (${b.release || 'Era'})`;
        upEl.appendChild(item);
      });
    } else {
      upEl.innerHTML = '<div style="font-size:12px; color:var(--subtext);">No further banners in queue.</div>';
    }
  } catch(e) {
    console.error('Failed to load status:', e);
  }
}

function toggleBannerModeInputs() {
  const mode = document.getElementById('banner_mode').value;
  document.getElementById('auto_days_box').style.display = (mode === 'auto_days') ? 'flex' : 'none';
}

async function saveMainSettings() {
  const update = {
    stamina_infinite: document.getElementById('stamina_toggle').checked,
    lapis_multiplier: parseFloat(document.getElementById('lapis_mult').value) || 1.0,
    daily_lapis_override: parseInt(document.getElementById('daily_lapis').value) || 250,
    banner_progression_mode: document.getElementById('banner_mode').value,
    days_per_banner: parseInt(document.getElementById('days_per_banner').value) || 7
  };
  await postConfig(update);
}

async function advanceBanner(step) {
  const curIdx = currentConfig.manual_banner_index || 0;
  const update = {
    banner_progression_mode: 'manual',
    manual_banner_index: Math.max(0, curIdx + step)
  };
  await postConfig(update);
}

async function postConfig(payload) {
  try {
    const res = await fetch('/api/config', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    showToast('Saved successfully!');
    loadStatus();
  } catch(e) {
    alert('Error saving settings: ' + e);
  }
}

async function sendGift(name, items) {
  try {
    const res = await fetch('/api/mailbox/send', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        title: 'FFBE-Forever Gift',
        message: 'Dispatched from dashboard: ' + name,
        items: items
      })
    });
    showToast('Sent ' + name + ' to mailbox!');
  } catch(e) {
    alert('Error sending gift: ' + e);
  }
}

function sendCustomLapis() {
  const amount = parseInt(document.getElementById('custom_lapis').value) || 1000;
  sendGift(amount.toLocaleString() + ' Lapis', [{'type': 50, 'id': 1, 'count': amount}]);
}

function showToast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.style.display = 'block';
  setTimeout(() => { t.style.display = 'none'; }, 2000);
}

document.getElementById('banner_mode').addEventListener('change', saveMainSettings);
document.getElementById('stamina_toggle').addEventListener('change', saveMainSettings);

// ---- Game language ----
const PHASES = {starting: 'Starting', text: 'Text tables', images: 'Images', apply: 'Applying',
                story: 'Story scenes', revert: 'Restoring English', 'revert-story': 'Restoring English story'};
let langTimer = null;
let langStatus = null;

function renderLanguage(s) {
  langStatus = s;
  const card = document.getElementById('language_card');
  if (!s.available) {
    document.getElementById('lang_result').textContent = s.reason || s.error || 'Unavailable here.';
    ['lang_apply', 'lang_remove', 'lang_select'].forEach(id => document.getElementById(id).disabled = true);
    return;
  }
  const sel = document.getElementById('lang_select');
  if (!sel.options.length) {
    s.languages.forEach(l => { const o = document.createElement('option'); o.value = l.code; o.textContent = l.label; sel.appendChild(o); });
    sel.value = s.active;
  }
  const label = (s.languages.find(l => l.code === s.active) || {}).label || s.active;
  document.getElementById('lang_active').textContent = '(current: ' + label + ')';
  const p = s.progress || {};
  const box = document.getElementById('lang_progress_box');
  box.style.display = s.busy ? 'block' : 'none';
  if (s.busy) {
    const pct = p.total ? Math.round(100 * p.done / p.total) : 0;
    document.getElementById('lang_progress').textContent = (PHASES[p.phase] || p.phase) +
      (p.total ? ` ${p.done} / ${p.total}` : '') + (p.item ? ' · ' + p.item : '');
    document.getElementById('lang_bar').style.width = pct + '%';
  }
  let result = '';
  if (p.phase === 'done') {
    result = 'Done. Restart the game to see it.';
    if (p.download_errors) result += ` ${p.download_errors} downloads failed; press Apply again to retry.`;
  } else if (p.phase === 'error') {
    result = 'Failed: ' + p.error;
  } else if (p.phase === 'cancelled') {
    result = 'Cancelled.';
  }
  if (!s.busy && s.active !== 'en') {
    result += ` ${s.applied_files} files and ${s.story_packs} story packs translated.`;
    if (s.stale) result += ` ${s.stale} files changed after preparing; press Apply again.`;
  }
  document.getElementById('lang_result').textContent = result.trim();
  document.getElementById('lang_apply').disabled = s.busy;
  document.getElementById('lang_remove').disabled = s.busy;
  document.getElementById('lang_cancel').style.display = s.busy ? 'block' : 'none';
  clearTimeout(langTimer);
  if (s.busy) langTimer = setTimeout(loadLanguage, 1500);
}

async function loadLanguage() {
  try {
    const res = await fetch('/api/language');
    renderLanguage(await res.json());
  } catch(e) {
    document.getElementById('lang_result').textContent = 'Language status unavailable: ' + e;
  }
}

async function languageAction(payload) {
  const res = await fetch('/api/language', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)
  });
  const data = await res.json();
  if (data.error) alert(data.error);
  else renderLanguage(data);
}

function setLanguage() {
  languageAction({action: 'set', language: document.getElementById('lang_select').value});
}

function removeLanguage() {
  const code = document.getElementById('lang_select').value;
  if (code === 'en') return alert('Pick the language whose data you want to delete.');
  if (confirm('Delete the downloaded data for this language? It can be downloaded again.')) {
    languageAction({action: 'remove', language: code});
  }
}

loadStatus();
loadLanguage();
</script>
</body>
</html>
"""
