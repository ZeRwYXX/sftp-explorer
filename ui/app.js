'use strict';
// ── État ───────────────────────────────────────────────────────────────────────
let bridge = null;
let S = null;                       // état envoyé par Python
let logs = [];
const ui = { view: 'connections', search: '', logLevel: 'all', logSearch: '', editing: null,
             auth: 'password', unseenErr: 0, testing: false };

const $ = id => document.getElementById(id);
const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');

const ICON = {
  play: '<svg viewBox="0 0 24 24"><path d="M6 4l14 8-14 8z"/></svg>',
  stop: '<svg viewBox="0 0 24 24"><path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9"/></svg>',
  folder: '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h4l2 3h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg>',
  edit: '<svg viewBox="0 0 24 24"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4z"/></svg>',
  retry: '<svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 11-3-6.7M21 4v5h-5"/></svg>',
  server: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/><path d="M7 7h.01M7 17h.01"/></svg>',
};

// ── Pont Python ────────────────────────────────────────────────────────────────
function api(method, payload) {
  return new Promise(resolve => {
    bridge.call(method, JSON.stringify(payload || {}), raw => {
      let r; try { r = JSON.parse(raw); } catch (e) { r = { ok: false, error: 'Réponse invalide' }; }
      if (!r.ok) toast(r.error || 'Erreur', 'err');
      resolve(r);
    });
  });
}

function boot() {
  new QWebChannel(qt.webChannelTransport, async channel => {
    bridge = channel.objects.bridge;
    bridge.message.connect(onEvent);
    const [st, lg] = await Promise.all([api('getState'), api('getLogs')]);
    logs = lg.data || [];
    onState(st.data);
    renderLogs();
  });
}

function onEvent(type, raw) {
  const data = JSON.parse(raw);
  if (type === 'state') onState(data);
  else if (type === 'log') onLog(data);
  else if (type === 'test') onTest(data);
  else if (type === 'window') {
    $('app').classList.toggle('max', data.maximized);
    $('rz').classList.toggle('off', data.maximized);
    $('max-ico').innerHTML = data.maximized
      ? '<rect x="1.5" y="3" width="5.5" height="5.5"/><path d="M3 3V1.5h5.5V7H7"/>'
      : '<rect x="1.5" y="1.5" width="7" height="7"/>';
  }
}

// ── Rendu global ───────────────────────────────────────────────────────────────
function onState(state) {
  S = state;
  document.documentElement.setAttribute('data-accent', S.settings.accent || 'violet');
  renderChrome();
  renderConnections();
  renderSettings();
  if (ui.editing) refreshDrawerMeta();
}

function renderChrome() {
  const n = S.sessions.length;
  const mounted = S.sessions.filter(s => s.status === 'mounted').length;
  const busy = S.sessions.some(s => s.status === 'connecting');
  const trouble = S.sessions.filter(s => ['error', 'dead', 'retry'].includes(s.status)).length;
  $('nav-count').textContent = n;
  const tb = $('tb-status');
  tb.querySelector('.dot').className = 'dot ' + (trouble ? 'warn' : busy ? 'busy' : mounted ? 'on' : '');
  tb.querySelector('.txt').textContent = busy ? 'Connexion en cours…'
    : trouble ? `${trouble} connexion${trouble > 1 ? 's' : ''} en difficulté`
    : mounted ? `${mounted} lecteur${mounted > 1 ? 's' : ''} connecté${mounted > 1 ? 's' : ''}` : 'Hors ligne';

  const depsOk = !!S.deps.rclone && S.deps.winfsp;
  const pill = $('side-deps');
  pill.className = 'deps-pill' + (depsOk ? '' : ' bad');
  pill.textContent = depsOk ? 'rclone ' + (S.deps.rcloneVersion || 'prêt') : 'Composants manquants';
  $('side-ver').textContent = 'v' + S.app.version;
  $('side-startup-toggle').checked = !!S.settings.launchAtStartup;
  const auto = S.sessions.filter(s => s.autoConnect).length;
  $('side-startup-sub').textContent = S.settings.launchAtStartup
    ? `${auto} connexion${auto > 1 ? 's' : ''} auto` : 'Désactivé';
  const warn = !depsOk || S.legacyAutostart.length > 0;
  $('nav-warn').hidden = !warn;
}

// ── Connexions ─────────────────────────────────────────────────────────────────
function initials(name) {
  const w = name.replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/).filter(Boolean);
  return ((w[0] || '?')[0] + (w[1] ? w[1][0] : (w[0] || '')[1] || '')).toUpperCase();
}
function hue(name) { let h = 0; for (const c of name) h = (h * 31 + c.charCodeAt(0)) % 360; return h; }
function fmtDur(sec) {
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
  const p = x => String(x).padStart(2, '0');
  return h ? `${h}:${p(m)}:${p(s)}` : `${p(m)}:${p(s)}`;
}

function statusLine(s) {
  switch (s.status) {
    case 'mounted': return ['on', `<span class="dot on"></span><span class="msg">Connecté · <span data-since="${s.since}">${fmtDur(Date.now() / 1000 - s.since)}</span>${s.latency ? ` · ${s.latency} ms` : ''}</span>`];
    case 'connecting': return ['busy', `<span class="spin"></span><span class="msg">Connexion en cours…</span>`];
    case 'retry': return ['warn', `<span class="dot warn"></span><span class="msg">Nouvelle tentative dans <span data-retry="${s.retryAt}">${Math.max(0, Math.ceil(s.retryAt - Date.now() / 1000))}</span> s (${s.attempt}/10)</span>`];
    case 'dead': return ['err', `<span class="dot err"></span><span class="msg">Connexion perdue</span>`];
    case 'error': return ['err', `<span class="dot err"></span><span class="msg" title="${esc(s.error)}">${esc(s.error)}</span>`];
    default: return ['', `<span class="dot"></span><span class="msg">Déconnecté</span>`];
  }
}

function cardActions(s) {
  const edit = `<button class="icon-btn" data-act="editSession" title="Modifier">${ICON.edit}</button>`;
  if (s.status === 'mounted') return `
    <button class="btn ghost" data-act="disconnect">${ICON.stop}Déconnecter</button>
    <button class="icon-btn" data-act="openDrive" title="Ouvrir dans l'Explorateur">${ICON.folder}</button>${edit}`;
  if (s.status === 'connecting' || s.status === 'retry') return `
    <button class="btn ghost" data-act="disconnect">Annuler</button>${edit}`;
  if (s.status === 'error' || s.status === 'dead') return `
    <button class="btn primary" data-act="connect">${ICON.retry}Réessayer</button>${edit}`;
  return `<button class="btn primary" data-act="connect">${ICON.play}Connecter</button>${edit}`;
}

function renderConnections() {
  const all = S.sessions;
  const mounted = all.filter(s => s.status === 'mounted').length;
  const auto = all.filter(s => s.autoConnect).length;
  const trouble = all.filter(s => ['error', 'dead', 'retry'].includes(s.status)).length;
  $('stats').innerHTML = `
    <div class="stat"><div class="k">Sessions</div><div class="v">${all.length}</div></div>
    <div class="stat ${mounted ? 'g' : ''}"><div class="k">Connectées</div><div class="v">${mounted}<small>/ ${all.length}</small></div></div>
    <div class="stat"><div class="k">Connexion auto</div><div class="v">${auto}</div></div>
    <div class="stat ${trouble ? 'r' : ''}"><div class="k">Problèmes</div><div class="v">${trouble}</div></div>`;

  const depsOk = !!S.deps.rclone && S.deps.winfsp;
  const banner = $('deps-banner');
  banner.hidden = depsOk;
  if (!depsOk) {
    const miss = [!S.deps.winfsp && 'WinFsp', !S.deps.rclone && 'rclone'].filter(Boolean).join(' et ');
    banner.innerHTML = `<div class="grow"><b>Composants requis manquants : ${miss}</b><br>
      <span>${S.deps.installing ? esc(S.deps.message || 'Installation…') : 'Ils sont nécessaires pour monter un serveur SFTP comme lecteur Windows.'}</span></div>
      <button class="btn primary" data-act="installDeps" ${S.deps.installing ? 'disabled' : ''}>${S.deps.installing ? 'Installation…' : 'Installer via winget'}</button>`;
  }

  const allOn = all.length && all.every(s => ['mounted', 'connecting'].includes(s.status));
  const btnAll = $('btn-connect-all');
  btnAll.textContent = allOn ? 'Tout déconnecter' : 'Tout connecter';
  btnAll.dataset.act = allOn ? 'disconnectAll' : 'connectAll';
  btnAll.hidden = all.length < 2;

  const q = ui.search.trim().toLowerCase();
  const list = all.filter(s => !q || (s.name + ' ' + s.host + ' ' + s.user).toLowerCase().includes(q));
  const cards = $('cards');
  if (!all.length) {
    cards.innerHTML = `<div class="empty"><div class="big">${ICON.server}</div><h3>Aucune session</h3>
      <div>Ajoutez un serveur SFTP pour le monter comme lecteur Windows.</div>
      <button class="btn primary" data-act="newSession" style="margin-top:10px">Créer ma première session</button></div>`;
    return;
  }
  if (!list.length) { cards.innerHTML = `<div class="empty"><div>Aucun résultat pour « ${esc(ui.search)} »</div></div>`; return; }
  cards.innerHTML = list.map(s => {
    const [cls, line] = statusLine(s);
    const h = hue(s.name);
    return `<div class="card ${s.status}" data-id="${s.id}">
      <div class="card-top">
        <div class="avatar" style="background:linear-gradient(135deg,hsl(${h},60%,48%),hsl(${(h + 40) % 360},65%,38%))">${esc(initials(s.name))}</div>
        <div class="card-id"><div class="card-name">${esc(s.name)}</div>
          <div class="card-host">${esc(s.user || '—')}@${esc(s.host || '—')}:${esc(s.port)}</div></div>
        ${s.mountType === 'folder'
          ? `<div class="drive" title="Dossier ${esc(targetLabel(s))}">${ICON.folder}</div>`
          : `<div class="drive" title="${s.mountType === 'local' ? 'Lecteur local' : 'Lecteur réseau'} ${esc(s.drive)}:">${esc(s.drive)}:</div>`}
      </div>
      <div class="card-meta">
        <span class="tag mono" title="Chemin distant">${esc(s.path)}</span>
        ${s.mountType === 'folder' ? `<span class="tag mono" title="Dossier local">${esc(targetLabel(s))}</span>` : ''}
        ${s.mountType === 'local' ? '<span class="tag">Lecteur local</span>' : ''}
        ${s.autoConnect ? '<span class="tag a">Auto au démarrage</span>' : ''}
        ${s.autoReconnect ? '<span class="tag">Reconnexion</span>' : ''}
        ${s.readOnly ? '<span class="tag">Lecture seule</span>' : ''}
        ${s.protocol && s.protocol !== 'sftp' ? `<span class="tag">${s.protocol.toUpperCase()}</span>` : ''}
        ${s.auth === 'key' ? '<span class="tag">Clé SSH</span>' : ''}
      </div>
      <div class="card-status ${cls}">${line}</div>
      <div class="card-actions">${cardActions(s)}</div>
    </div>`;
  }).join('');
}

setInterval(() => {
  const now = Date.now() / 1000;
  document.querySelectorAll('[data-since]').forEach(el => { el.textContent = fmtDur(now - parseFloat(el.dataset.since)); });
  document.querySelectorAll('[data-retry]').forEach(el => { el.textContent = Math.max(0, Math.ceil(parseFloat(el.dataset.retry) - now)); });
}, 1000);

// ── Paramètres ─────────────────────────────────────────────────────────────────
const ACCENTS = { violet: '#7c3aed', blue: '#2563eb', emerald: '#059669', rose: '#e11d48', amber: '#d97706' };

function toggleRow(key, title, desc) {
  return `<label class="opt"><div><b>${title}</b><span>${desc}</span></div>
    <span class="switch"><input type="checkbox" data-setting="${key}" ${S.settings[key] ? 'checked' : ''}><i></i></span></label>`;
}

function renderSettings() {
  const st = S.settings, d = S.deps;
  const legacy = S.legacyAutostart;
  $('settings').innerHTML = `
    ${legacy.length ? `<div class="panel wide"><h3>Migration</h3>
      <div class="opt"><div><b>${legacy.length} auto-démarrage(s) de l'ancienne version détecté(s)</b>
      <span>${esc(legacy.join(', '))} — ils lancent rclone sans l'application. La migration les remplace par la connexion automatique.</span></div>
      <div class="opt-actions"><button class="btn primary" data-act="migrateLegacy">Migrer</button></div></div></div>` : ''}
    <div class="panel"><h3>Démarrage</h3>
      ${toggleRow('launchAtStartup', 'Lancer au démarrage de Windows', 'L\'application s\'ouvre à l\'ouverture de session et monte les lecteurs en connexion automatique.')}
      ${toggleRow('startMinimized', 'Démarrer en arrière-plan', 'Au démarrage de Windows, reste dans la zone de notification sans ouvrir la fenêtre.')}
      <div class="opt"><div><b>Délai avant connexion automatique</b><span>Laisse le temps au réseau d'être disponible.</span></div>
        <div class="select" style="width:130px"><select data-setting="startupDelay">
          ${[0, 5, 10, 20, 30, 60].map(v => `<option value="${v}" ${+st.startupDelay === v ? 'selected' : ''}>${v ? v + ' secondes' : 'Immédiat'}</option>`).join('')}
        </select></div></div>
    </div>
    <div class="panel"><h3>Comportement</h3>
      ${toggleRow('closeToTray', 'Fermer vers la zone de notification', 'Le bouton ✕ masque la fenêtre ; les lecteurs restent montés.')}
      ${toggleRow('disconnectOnQuit', 'Déconnecter en quittant', 'Démonte tous les lecteurs à la fermeture complète de l\'application.')}
      ${toggleRow('notifications', 'Notifications', 'Prévient lors d\'une connexion ou d\'une perte de connexion.')}
      ${toggleRow('openOnMount', 'Ouvrir l\'Explorateur après connexion', 'Affiche le lecteur dès qu\'il est monté manuellement.')}
    </div>
    <div class="panel"><h3>Apparence</h3>
      <div class="opt"><div><b>Couleur d'accent</b><span>Appliquée à toute l'interface.</span></div>
        <div class="swatches">${Object.keys(ACCENTS).map(k =>
          `<button class="swatch ${st.accent === k ? 'active' : ''}" data-accent="${k}" style="background:${ACCENTS[k]}" title="${k}"></button>`).join('')}</div></div>
    </div>
    <div class="panel"><h3>Composants</h3>
      <div class="opt"><div><b>rclone ${esc(d.rcloneVersion)}</b><span class="mono">${esc(d.rclone || 'Introuvable')}</span></div>
        <span class="state ${d.rclone ? 'g' : 'r'}">${d.rclone ? 'Installé' : 'Manquant'}</span></div>
      <div class="opt"><div><b>WinFsp</b><span>Pilote de système de fichiers utilisé pour les lecteurs.</span></div>
        <span class="state ${d.winfsp ? 'g' : 'r'}">${d.winfsp ? 'Installé' : 'Manquant'}</span></div>
      <div class="opt"><div><b>${d.installing ? esc(d.message || 'Installation…') : 'Maintenance'}</b><span>Installation automatique via winget.</span></div>
        <div class="opt-actions"><button class="btn ghost" data-act="recheckDeps">Revérifier</button>
        <button class="btn ghost" data-act="installDeps" ${d.installing || (d.rclone && d.winfsp) ? 'disabled' : ''}>Installer</button></div></div>
    </div>
    <div class="panel"><h3>Données</h3>
      <div class="opt"><div><b>Dossier de l'application</b><span class="mono">${esc(S.app.dataDir)}</span></div>
        <div class="opt-actions"><button class="btn ghost" data-act="openDataDir">Ouvrir</button></div></div>
      <div class="opt"><div><b>Mots de passe</b><span>Chiffrés avec Windows (DPAPI) — lisibles uniquement depuis votre compte.</span></div>
        <span class="state g">Protégés</span></div>
    </div>
    <div class="panel danger"><h3>Zone de danger</h3>
      <div class="opt"><div><b>Purger les lecteurs réseau</b><span>Arrête tous les processus rclone, supprime tous les lecteurs réseau et redémarre l'Explorateur.</span></div>
        <div class="opt-actions"><button class="btn danger" data-act="purgeAll">Purger</button></div></div>
      <div class="opt"><div><b>Quitter l'application</b><span>Ferme complètement SFTP Explorer (version ${esc(S.app.version)}).</span></div>
        <div class="opt-actions"><button class="btn ghost" data-act="quit">Quitter</button></div></div>
    </div>`;
}

// ── Activité ───────────────────────────────────────────────────────────────────
function logLine(l) {
  const t = new Date(l.ts * 1000).toLocaleTimeString('fr-FR');
  return `<div class="log-line ${l.level}"><span class="ts">${t}</span><span class="lv"></span>${l.session ? `<span class="ss">${esc(l.session)}</span>` : ''}<span class="m">${esc(l.msg)}</span></div>`;
}
function logVisible(l) {
  if (ui.logLevel !== 'all' && l.level !== ui.logLevel) return false;
  const q = ui.logSearch.trim().toLowerCase();
  return !q || (l.msg + ' ' + l.session).toLowerCase().includes(q);
}
function renderLogs() {
  const box = $('log');
  const list = logs.filter(logVisible);
  box.innerHTML = list.length ? list.map(logLine).join('') : '<div class="log-empty">Aucune activité à afficher</div>';
  box.scrollTop = box.scrollHeight;
}
function onLog(l) {
  logs.push(l); if (logs.length > 600) logs.shift();
  if (l.level === 'err') {
    toast((l.session ? l.session + ' — ' : '') + l.msg, 'err');
    if (ui.view !== 'activity') { ui.unseenErr++; const b = $('nav-err'); b.hidden = false; b.textContent = ui.unseenErr; }
  }
  if (!logVisible(l)) return;
  const box = $('log');
  const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  if (box.querySelector('.log-empty')) box.innerHTML = '';
  box.insertAdjacentHTML('beforeend', logLine(l));
  if (stick) box.scrollTop = box.scrollHeight;
}

// ── Navigation ─────────────────────────────────────────────────────────────────
function showView(name) {
  ui.view = name;
  document.querySelectorAll('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.view === name));
  document.querySelectorAll('.view').forEach(v => v.classList.toggle('active', v.id === 'view-' + name));
  if (name === 'activity') { ui.unseenErr = 0; $('nav-err').hidden = true; renderLogs(); }
}

// ── Panneau d'édition ──────────────────────────────────────────────────────────
function setAuth(mode) {
  ui.auth = mode;
  document.querySelectorAll('#f-auth button').forEach(b => b.classList.toggle('active', b.dataset.auth === mode));
  $('fg-key').hidden = mode !== 'key';
  $('l-pwd').textContent = mode === 'key' ? 'Phrase secrète de la clé (optionnel)' : 'Mot de passe';
}

const DEFAULT_PORTS = { sftp: '22', ftp: '21', ftps: '21' };
function setProto(proto, adjustPort) {
  ui.proto = proto;
  document.querySelectorAll('#f-proto button').forEach(b => b.classList.toggle('active', b.dataset.proto === proto));
  // La clé SSH n'existe qu'en SFTP
  $('f-auth').hidden = proto !== 'sftp';
  if (proto !== 'sftp') setAuth('password');
  const port = $('f-port').value.trim();
  if (adjustPort && (!port || ['21', '22', '990', '2022'].includes(port))) $('f-port').value = DEFAULT_PORTS[proto];
  $('f-port').placeholder = DEFAULT_PORTS[proto];
}

const MOUNT_HINTS = {
  network: 'Visible comme un partage réseau (\\\\server\\…). Certains outils refusent ce type de chemin (ex. Claude Code, certains IDE).',
  local: 'Visible comme un disque local ordinaire sur la même lettre : accepté par les outils qui refusent les lecteurs réseau.',
  folder: 'Monté dans un dossier local (ex. C:\\Users\\vous\\SFTP\\Serveur) : un chemin absolu normal, idéal pour Claude Code et les IDE.',
};
function defaultFolder(name) {
  const safe = (name || '').replace(/[<>:"/\\|?*\x00-\x1f]+/g, '_').replace(/^[ .]+|[ .]+$/g, '') || 'SFTP';
  return '%USERPROFILE%\\SFTP\\' + safe;
}
function setMount(mode) {
  ui.mount = mode;
  document.querySelectorAll('#f-mount button').forEach(b => b.classList.toggle('active', b.dataset.mount === mode));
  $('fg-drive').hidden = mode === 'folder';
  $('fg-folder').hidden = mode !== 'folder';
  $('h-mount').textContent = MOUNT_HINTS[mode] || '';
  $('f-folder').placeholder = defaultFolder($('f-name').value.trim());
}
function targetLabel(s) {
  if (s.status === 'mounted' && s.mountedDrive) return s.mountedDrive;
  return s.target || (s.drive + ':');
}

function fillDrives(current) {
  const mine = S.sessions.find(s => s.id === ui.editing.id);
  const md = mine && mine.status === 'mounted' ? mine.mountedDrive || '' : '';
  const own = md.length === 2 && md[1] === ':' ? md[0] : null;
  $('f-drive').innerHTML = 'DEFGHIJKLMNOPQRSTUVWXYZ'.split('').map(d => {
    const used = S.usedDrives.includes(d) && d !== own;
    const other = S.sessions.find(s => s.drive === d && s.id !== ui.editing.id);
    return `<option value="${d}" ${d === current ? 'selected' : ''}>${d}:${used ? ' — utilisé' : other ? ' — ' + esc(other.name) : ''}</option>`;
  }).join('');
}

function refreshDrawerMeta() {
  const keep = $('f-drive').value;
  fillDrives(keep);
}

function openDrawer(id) {
  const s = S.sessions.find(x => x.id === id);
  const taken = S.sessions.map(x => x.drive).concat(S.usedDrives);
  const free = 'PQRSTUVWXYZ'.split('').find(d => !taken.includes(d)) || 'P';
  const v = s || { id: null, name: '', protocol: 'sftp', host: '', port: '2022', user: '', auth: 'password', keyFile: '',
                   drive: free, path: '/', cacheMode: 'off', autoConnect: false, autoReconnect: true,
                   readOnly: false, hasPwd: false, mountType: 'network', folder: '' };
  ui.editing = { id: v.id };
  $('dr-title').textContent = s ? s.name : 'Nouvelle session';
  $('dr-sub').textContent = s ? 'Modifier les paramètres de connexion' : 'Paramètres de connexion SFTP';
  $('f-name').value = v.name; $('f-host').value = v.host; $('f-port').value = v.port;
  $('f-user').value = v.user; $('f-key').value = v.keyFile || ''; $('f-path').value = v.path;
  $('f-pwd').value = ''; $('f-pwd').type = 'password'; $('btn-pwd').textContent = 'Afficher';
  $('f-pwd').placeholder = v.hasPwd ? '••••••••  (inchangé)' : '';
  $('h-pwd').textContent = v.hasPwd ? 'Laissez vide pour conserver le mot de passe enregistré.' : '';
  $('f-cache').value = v.cacheMode; $('f-auto').checked = v.autoConnect;
  $('f-reco').checked = v.autoReconnect; $('f-ro').checked = v.readOnly;
  $('f-folder').value = v.folder || '';
  setAuth(v.auth); setProto(v.protocol || 'sftp', false); fillDrives(v.drive); setMount(v.mountType || 'network');
  $('btn-dup').hidden = !s; $('btn-del').hidden = !s;
  $('test-result').hidden = true;
  document.querySelectorAll('#form .bad').forEach(e => e.classList.remove('bad'));
  $('scrim').classList.add('open'); $('drawer').classList.add('open');
  $('form').scrollTop = 0;
  if (!s) setTimeout(() => $('f-name').focus(), 250);
}

function closeDrawer() {
  ui.editing = null;
  $('scrim').classList.remove('open'); $('drawer').classList.remove('open');
}

function formData() {
  return { id: ui.editing.id, name: $('f-name').value.trim(), protocol: ui.proto, host: $('f-host').value.trim(),
           port: $('f-port').value.trim(), user: $('f-user').value.trim(), auth: ui.auth,
           keyFile: $('f-key').value.trim(), pwd: $('f-pwd').value, drive: $('f-drive').value,
           path: $('f-path').value.trim() || '/', cacheMode: $('f-cache').value,
           autoConnect: $('f-auto').checked, autoReconnect: $('f-reco').checked, readOnly: $('f-ro').checked,
           mountType: ui.mount || 'network', folder: $('f-folder').value.trim() };
}

function validate(d) {
  const bad = [];
  if (!d.name) bad.push('f-name');
  if (!d.host) bad.push('f-host');
  if (!/^\d+$/.test(d.port)) bad.push('f-port');
  if (d.auth === 'key' && !d.keyFile) bad.push('f-key');
  ['f-name', 'f-host', 'f-port', 'f-key'].forEach(id => $(id).classList.toggle('bad', bad.includes(id)));
  if (bad.length) { $(bad[0]).focus(); toast('Complétez les champs en rouge.', 'err'); }
  return !bad.length;
}

function onTest(r) {
  ui.testing = false;
  const btn = $('btn-test'); btn.disabled = false; btn.textContent = 'Tester';
  const box = $('test-result');
  box.hidden = false; box.className = 'test-result ' + (r.ok ? 'ok' : 'err');
  box.innerHTML = `<b>${r.ok ? 'Connexion réussie' : 'Échec du test'}${r.latency ? ` · ${r.latency} ms` : ''}</b>
    <span>${esc(r.message)}${r.banner ? '<br>' + esc(r.banner) : ''}</span>`;
  box.scrollIntoView({ block: 'nearest' });
}

// ── Modale / toasts ────────────────────────────────────────────────────────────
function confirmBox(title, text, okLabel) {
  return new Promise(resolve => {
    $('modal-title').textContent = title; $('modal-text').textContent = text;
    $('modal-ok').textContent = okLabel || 'Confirmer';
    $('modal').hidden = false;
    const done = v => { $('modal').hidden = true; $('modal-ok').onclick = $('modal-cancel').onclick = null; resolve(v); };
    $('modal-ok').onclick = () => done(true);
    $('modal-cancel').onclick = () => done(false);
  });
}

function toast(msg, level) {
  const el = document.createElement('div');
  el.className = 'toast';
  el.innerHTML = `<span class="dot ${level === 'err' ? 'err' : level === 'warn' ? 'warn' : 'on'}"></span><span>${esc(msg)}</span>`;
  $('toasts').appendChild(el);
  while ($('toasts').children.length > 4) $('toasts').firstChild.remove();
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 300); }, level === 'err' ? 6000 : 3000);
}

// ── Actions ────────────────────────────────────────────────────────────────────
const ACTIONS = {
  winMinimize: () => api('winMinimize'),
  winToggleMax: () => api('winToggleMax'),
  winClose: () => api('winClose'),
  quit: () => api('quit'),
  newSession: () => openDrawer(null),
  editSession: id => openDrawer(id),
  closeDrawer,
  connect: id => api('connect', { id }),
  disconnect: id => api('disconnect', { id }),
  openDrive: id => api('openDrive', { id }),
  connectAll: () => api('connectAll'),
  disconnectAll: () => api('disconnectAll'),
  installDeps: () => api('installDeps'),
  recheckDeps: async () => { await api('recheckDeps'); toast('Vérification des composants…'); },
  migrateLegacy: () => api('migrateLegacy'),
  openDataDir: () => api('openDataDir'),
  clearLogs: async () => { await api('clearLogs'); logs = []; renderLogs(); },
  togglePwd: () => {
    const f = $('f-pwd'); const show = f.type === 'password';
    f.type = show ? 'text' : 'password'; $('btn-pwd').textContent = show ? 'Masquer' : 'Afficher';
  },
  pickKey: async () => { const r = await api('pickKeyFile'); if (r.ok && r.data) $('f-key').value = r.data; },
  pickFolder: async () => {
    const r = await api('pickFolder', { name: $('f-name').value.trim() });
    if (r.ok && r.data) $('f-folder').value = r.data;
  },
  saveSession: async () => {
    const d = formData();
    if (!validate(d)) return;
    const r = await api('saveSession', d);
    if (r.ok) { closeDrawer(); toast(`Session « ${d.name} » enregistrée`); }
  },
  testSession: async () => {
    const d = formData();
    if (ui.testing || !validate(d)) return;
    ui.testing = true;
    const btn = $('btn-test'); btn.disabled = true; btn.innerHTML = '<span class="spin"></span>Test…';
    $('test-result').hidden = true;
    const r = await api('testSession', d);
    if (!r.ok) { ui.testing = false; btn.disabled = false; btn.textContent = 'Tester'; }
  },
  duplicateSession: async () => {
    const r = await api('duplicateSession', { id: ui.editing.id });
    if (r.ok && r.data) { toast('Session dupliquée'); openDrawer(r.data); }
  },
  deleteSession: async () => {
    const s = S.sessions.find(x => x.id === ui.editing.id);
    if (!s || !await confirmBox('Supprimer la session ?', `« ${s.name} » sera supprimée et son lecteur déconnecté.`, 'Supprimer')) return;
    await api('deleteSession', { id: s.id }); closeDrawer();
  },
  purgeAll: async () => {
    if (!await confirmBox('Purger tous les lecteurs réseau ?',
      'Cette action va :\n• arrêter tous les processus rclone\n• supprimer tous les lecteurs réseau de Windows\n• redémarrer l\'Explorateur (l\'écran clignote une seconde)', 'Purger')) return;
    api('purgeAll');
  },
};

document.addEventListener('click', e => {
  const nav = e.target.closest('.nav-item');
  if (nav) return showView(nav.dataset.view);
  const sw = e.target.closest('.swatch');
  if (sw) return api('setSettings', { accent: sw.dataset.accent });
  const seg = e.target.closest('#f-auth button');
  if (seg) return setAuth(seg.dataset.auth);
  const pr = e.target.closest('#f-proto button');
  if (pr) return setProto(pr.dataset.proto, true);
  const mt = e.target.closest('#f-mount button');
  if (mt) return setMount(mt.dataset.mount);
  const chip = e.target.closest('#log-chips .chip');
  if (chip) {
    ui.logLevel = chip.dataset.level;
    document.querySelectorAll('#log-chips .chip').forEach(c => c.classList.toggle('active', c === chip));
    return renderLogs();
  }
  const el = e.target.closest('[data-act]');
  if (!el || el.disabled) return;
  const holder = el.closest('[data-id]');
  const fn = ACTIONS[el.dataset.act];
  if (fn) fn(holder ? holder.dataset.id : null);
});

document.addEventListener('change', e => {
  const t = e.target;
  if (t.id === 'side-startup-toggle') return api('setSettings', { launchAtStartup: t.checked });
  if (t.dataset && t.dataset.setting) {
    const v = t.type === 'checkbox' ? t.checked : parseInt(t.value, 10);
    api('setSettings', { [t.dataset.setting]: v });
  }
});

$('search').addEventListener('input', e => { ui.search = e.target.value; renderConnections(); });
$('log-search').addEventListener('input', e => { ui.logSearch = e.target.value; renderLogs(); });
$('scrim').addEventListener('click', closeDrawer);
$('form').addEventListener('submit', e => { e.preventDefault(); ACTIONS.saveSession(); });
$('form').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.tagName === 'INPUT') { e.preventDefault(); ACTIONS.saveSession(); } });

document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    if (!$('modal').hidden) $('modal-cancel').click();
    else if (ui.editing) closeDrawer();
  } else if (e.ctrlKey && e.key.toLowerCase() === 'n') { e.preventDefault(); showView('connections'); openDrawer(null); }
  else if (e.ctrlKey && e.key.toLowerCase() === 'f' && ui.view === 'connections') { e.preventDefault(); $('search').focus(); }
});
document.addEventListener('wheel', e => { if (e.ctrlKey) e.preventDefault(); }, { passive: false });

// ── Fenêtre : déplacement et redimensionnement ─────────────────────────────────
let dragArmed = false;
$('titlebar').addEventListener('mousedown', e => { dragArmed = e.button === 0 && !e.target.closest('button'); });
$('titlebar').addEventListener('dblclick', e => { if (!e.target.closest('button')) api('winToggleMax'); });
document.addEventListener('mouseup', () => { dragArmed = false; });
document.addEventListener('mousemove', e => {
  if (!dragArmed || !(e.buttons & 1)) return;
  dragArmed = false; api('winMove');
});
$('rz').addEventListener('mousedown', e => {
  if (e.button === 0 && e.target.dataset.edge) api('winResize', { edge: e.target.dataset.edge });
});

boot();
