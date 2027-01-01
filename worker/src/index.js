// Starts the "Align photos" workflow when someone searches an address on the site, and reports progress.
// The GitHub token stays here. It only needs "Actions: read and write" on this one repository.
// Places are rounded to about 100 m, because workflow names on a public repository are public.
const API = 'https://api.github.com/repos/';
const json = (env, body, status = 200) => new Response(JSON.stringify(body), { status, headers: {
  'content-type': 'application/json', 'cache-control': 'no-store', vary: 'Origin',
  'access-control-allow-origin': env.SITE_ORIGIN, 'access-control-allow-headers': 'content-type' } });

async function github(env, path, init) {
  const r = await fetch(API + env.REPO + path, { ...init, headers: {
    authorization: `Bearer ${env.GITHUB_TOKEN}`, accept: 'application/vnd.github+json',
    'x-github-api-version': '2022-11-28', 'user-agent': 'nzgeo-align' } });
  if (!r.ok) throw new Error(`GitHub ${r.status}`);
  return r.status === 204 ? null : r.json();
}

// Recent runs, kept for 20 seconds so many visitors do not mean many calls to GitHub
let memo = { at: 0, runs: [] };
async function recent(env, fresh) {
  if (!fresh && Date.now() - memo.at < 20000) return memo.runs;
  const d = await github(env, '/actions/workflows/align.yml/runs?event=workflow_dispatch&per_page=40');
  memo = { at: Date.now(), runs: d.workflow_runs.map(r => ({ id: r.id, title: r.display_title, status: r.status, conclusion: r.conclusion, at: Date.parse(r.created_at) })) };
  return memo.runs;
}

export function spot(lat, lng) {
  lat = Number(lat); lng = Number(lng);
  if (!Number.isFinite(lat) || !Number.isFinite(lng) || lat < -47.6 || lat > -34 || lng < 166 || lng > 179) return null;
  return lat.toFixed(3) + ',' + lng.toFixed(3);
}

async function progress(env, run) {
  if (run.status !== 'completed') {
    const { jobs } = await github(env, `/actions/runs/${run.id}/jobs?per_page=20`);
    const done = jobs.filter(j => j.status === 'completed').length, busy = jobs.some(j => j.status === 'in_progress');
    return { state: done || busy ? 'running' : 'waiting', percent: Math.min(95, Math.round(done / 9 * 100)), run: run.id };
  }
  return { state: run.conclusion === 'success' ? 'done' : 'failed', run: run.id };
}

// ---------- our own copies of the lined-up Retrolens photos ----------
// Kept in Workers KV, which on the free plan needs no payment card: past 1 GB, or the daily limits, calls fail instead of
// being billed. Every failure here falls back to sending the browser to Retrolens.
// Only photos in the site's own list can be stored, so this cannot be used to copy anything else.
let list = { at: 0, names: new Set() };
async function listed(env, stem) {
  if (!list.names.has(stem) && Date.now() - list.at > 30000) {
    const r = await fetch(`${env.SITE_URL}aligned/index.json`, { headers: { 'user-agent': 'nzgeo-align' } });
    if (r.ok) list = { at: Date.now(), names: new Set(Object.keys((await r.json()).photos || {})) };
  }
  return list.names.has(stem);
}

async function photo(req, env, ctx, stem) {
  const parts = stem.match(/^[A-Za-z]{2,8}_([0-9A-Za-z]{1,10})_[0-9A-Za-z-]{1,12}_[0-9A-Za-z-]{1,12}$/);
  if (!parts) return new Response('Not found', { status: 404 });
  const source = `https://files.interpret.co.nz/Retrolens/Imagery/SN${parts[1]}/${stem}/Med.jpg`, key = `${stem}.jpg`;
  const headers = { 'content-type': 'image/jpeg', 'cache-control': 'public, max-age=31536000, immutable', 'access-control-allow-origin': '*',
    'x-credit': 'Sourced from retrolens.nz and licensed by LINZ CC BY 3.0' };
  const head = req.method === 'HEAD';
  if (env.PHOTOS) {
    try {
      const { value } = await env.PHOTOS.getWithMetadata(key, 'stream');
      if (value && head) await value.cancel();
      if (value) return new Response(head ? null : value, { headers: { ...headers, 'x-copy': 'stored' } });
    } catch (e) { console.log('read', String(e)); return Response.redirect(source, 302); }
  }
  if (!env.PHOTOS || !await listed(env, stem)) return Response.redirect(source, 302);
  const r = await fetch(source, { headers: { 'user-agent': 'nzgeo photo copy (github.com/achubu/nzgeo)' } });
  if (!r.ok || !/^image\/jpe?g/.test(r.headers.get('content-type') || '')) return new Response('Not found', { status: 404 });
  const data = await r.arrayBuffer(); let copy = 'not kept';
  if (data.byteLength <= Number(env.MAX_BYTES) && list.names.size <= Number(env.MAX_PHOTOS)) {
    const put = env.PHOTOS.put(key, data, { metadata: { source, licence: 'CC BY 3.0, LINZ, via retrolens.nz' } }).then(() => 'new', e => { console.log('write', String(e)); return 'not kept'; });
    if (head) copy = await put; else { copy = 'new'; ctx.waitUntil(put); }
  }
  return new Response(head ? null : data, { headers: { ...headers, 'x-copy': copy } });
}

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    if (req.method === 'OPTIONS') return json(env, {});
    if (url.pathname === '/') return json(env, { ok: true, token: !!env.GITHUB_TOKEN, storage: !!env.PHOTOS });
    if (url.pathname.startsWith('/photo/') && ['GET', 'HEAD'].includes(req.method)) {
      try { return await photo(req, env, ctx, url.pathname.slice(7)); } catch (e) { console.log(String(e)); return new Response('Unavailable', { status: 502 }); }
    }
    if (url.pathname !== '/align' || !['GET', 'POST'].includes(req.method)) return json(env, { error: 'not found' }, 404);
    if (req.headers.get('origin') !== env.SITE_ORIGIN) return json(env, { error: 'not allowed' }, 403);
    const place = spot(url.searchParams.get('lat'), url.searchParams.get('lng'));
    if (!place) return json(env, { error: 'outside New Zealand' }, 400);
    try {
      const mine = l => l.find(r => r.title === `Align ${place}`), day = Date.now() - 864e5;
      let runs = await recent(env, req.method === 'POST'), run = mine(runs);
      // a failed run can be tried again after an hour
      const again = run && run.status === 'completed' && run.conclusion !== 'success' && Date.now() - run.at > 36e5;
      if (run && !again) return json(env, await progress(env, run));
      if (req.method === 'GET') return json(env, { state: Date.now() - Number(url.searchParams.get('since') || 0) < 12e4 ? 'waiting' : 'none' });
      if (runs.filter(r => r.at > day).length >= Number(env.DAILY_LIMIT)) return json(env, { state: 'full' });
      if (runs.filter(r => r.status !== 'completed').length >= Number(env.QUEUE_LIMIT)) return json(env, { state: 'busy' });
      await github(env, '/actions/workflows/align.yml/dispatches', { method: 'POST', body: JSON.stringify({ ref: 'main', inputs: { place } }) });
      memo.at = 0;
      return json(env, { state: 'waiting', percent: 0 });
    } catch (e) {
      console.log(String(e));
      return json(env, { state: 'error', error: /40[134]/.test(e.message) ? 'GitHub did not accept the token' : 'GitHub could not be reached' }, 502);
    }
  },
};
