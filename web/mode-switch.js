/* Shared mode selector; works only with run_modes.py. */
(() => {
  'use strict';
  let current = null, busy = false, select, apply, message;
  const controls = location.pathname === '/controls';
  async function request(body) {
    const response = await fetch('/api/mode', body === undefined ? {cache:'no-store'} : {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
    });
    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try { const result = await response.json(); if (typeof result.detail === 'string') detail = result.detail; } catch (_) {}
      throw new Error(detail);
    }
    return response.json();
  }
  function create(mode) {
    const panel = document.createElement('section');
    panel.innerHTML = '<h2>Operating mode</h2><p>Choose recorded measurements or synthetic testing. Switching stops playback; start the new source when ready. Each mode has its own history.</p><div class="session-actions"><label for="sourceMode">Data source</label><select id="sourceMode"><option value="replay">Recorded replay</option><option value="simulation">Simulation</option></select><button id="applyMode" type="button">Switch mode</button></div><p id="modeMessage" role="status"></p>';
    const main = document.querySelector('main');
    if (!main) return;
    const first = main.querySelector('section');
    if (first) first.before(panel); else main.append(panel);
    select = panel.querySelector('#sourceMode');
    apply = panel.querySelector('#applyMode');
    message = panel.querySelector('#modeMessage');
    select.value = mode;
    apply.disabled = true;
    select.addEventListener('change', () => { apply.disabled = busy || select.value === current; });
    apply.addEventListener('click', async () => {
      if (busy || select.value === current) return;
      busy = true; apply.disabled = true; select.disabled = true;
      message.textContent = 'Switching data source…';
      try {
        await request({mode:select.value});
        location.reload();
      } catch (error) {
        message.textContent = error.message;
        busy = false; select.disabled = false; apply.disabled = select.value === current;
      }
    });
  }
  async function check() {
    if (busy) return;
    try {
      const result = await request();
      if (current !== null && current !== result.mode) { location.reload(); return; }
      if (current === null) { current = result.mode; if (controls) create(current); }
    } catch (_) { /* Older entry points do not expose mode switching. */ }
  }
  check(); setInterval(check, 2000);
})();
