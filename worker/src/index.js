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
// Each copy is deleted KEEP_DAYS after it was made, and made again if someone looks at that photo later. When the total
// passes MAX_TOTAL, whole addresses are cleared, the one copied longest ago first. The lined-up positions are in the repository and are never deleted.
// Only photos in the site's own list can be stored, so this cannot be used to copy anything else.
const NAME = /^[A-Za-z]{2,8}_[0-9A-Za-z]{1,10}_[0-9A-Za-z-]{1,12}_[0-9A-Za-z-]{1,12}$/, LICENCE = 'CC BY 3.0, LINZ, via retrolens.nz';
const sourceOf = stem => `https://files.interpret.co.nz/Retrolens/Imagery/SN${stem.split('_')[1]}/${stem}/Med.jpg`;
let list = { at: 0, names: new Set() };
async function listed(env, stem) {
  if (!list.names.has(stem) && Date.now() - list.at > 30000) {
    const r = await fetch(`${env.SITE_URL}aligned/index.json`, { headers: { 'user-agent': 'nzgeo-align' } });
    if (r.ok) list = { at: Date.now(), names: new Set(Object.keys((await r.json()).photos || {})) };
  }
  return list.names.has(stem);
}

const expiry = (env, at) => Math.max(Math.round(at / 1000) + Number(env.KEEP_DAYS) * 86400, Math.round(Date.now() / 1000) + 3600);
function store(env, stem, data, more = {}) {
  const at = more.at || Date.now();
  return env.PHOTOS.put(`${stem}.jpg`, data, { expiration: expiry(env, at), metadata: { source: sourceOf(stem), licence: LICENCE, set: '', size: data.byteLength, ...more, at } });
}

// List the copies. If they take too much room, clear them an address at a time, oldest address first. Copies with no recorded size count as 1 MB.
async function tidy(env, goal = Number(env.MAX_TOTAL)) {
  const all = []; let cursor;
  do { const l = await env.PHOTOS.list({ limit: 1000, cursor }); all.push(...l.keys); cursor = l.list_complete ? null : l.cursor; } while (cursor);
  const size = k => (k.metadata && k.metadata.size) || 1e6, made = k => (k.metadata && k.metadata.at) || 0;
  const sets = new Map(); let total = 0, gone = 0, cleared = 0;
  for (const k of all) { // a photo with no address recorded is a set of its own
    const id = (k.metadata && k.metadata.set) || k.name, s = sets.get(id) || { at: Infinity, keys: [] };
    s.at = Math.min(s.at, made(k)); s.keys.push(k); sets.set(id, s); total += size(k);
  }
  const old = [...sets.entries()].sort((a, b) => a[1].at - b[1].at);
  if (total > goal) while (old.length && total > goal * .85 && gone < 300) {
    const [, s] = old.shift(); cleared++;
    for (const k of s.keys) { await env.PHOTOS.delete(k.name); total -= size(k); gone++; }
  }
  return { photos: all.length - gone, bytes: total, removed: gone, cleared, todo: old.flatMap(([, s]) => s.keys).filter(k => !(k.metadata && k.metadata.packed && k.metadata.at && k.metadata.set !== undefined)).map(k => k.name.replace(/\.jpg$/, '')) };
}

// Smaller, pixel-identical versions come from this repository's own publish workflow. It proves who it is with a
// short-lived token signed by GitHub, so there is no shared password to keep.
let keys = { at: 0, list: [] };
const b64 = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
async function fromOurWorkflow(req, env) {
  try {
    const [h, p, s] = (req.headers.get('authorization') || '').replace(/^Bearer /, '').split('.'), text = x => JSON.parse(new TextDecoder().decode(b64(x)));
    const head = text(h), c = text(p), now = Date.now() / 1000;
    if (head.alg !== 'RS256' || c.iss !== 'https://token.actions.githubusercontent.com' || c.aud !== 'nzgeo-photos' || !(c.exp > now) || !(c.nbf <= now + 60)) return false;
    if (c.repository !== env.REPO || c.ref !== 'refs/heads/main' || c.workflow_ref !== `${env.REPO}/.github/workflows/pages.yml@refs/heads/main`) return false;
    if (Date.now() - keys.at > 36e5 || !keys.list.some(k => k.kid === head.kid)) keys = { at: Date.now(), list: (await (await fetch('https://token.actions.githubusercontent.com/.well-known/jwks')).json()).keys };
    const jwk = keys.list.find(k => k.kid === head.kid); if (!jwk) return false;
    const key = await crypto.subtle.importKey('jwk', { kty: jwk.kty, n: jwk.n, e: jwk.e }, { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify']);
    return await crypto.subtle.verify('RSASSA-PKCS1-v1_5', key, b64(s), new TextEncoder().encode(`${h}.${p}`));
  } catch { return false; }
}

// The address, to about 100 m, that a copy was made for
const placeOf = req => spot(...(new URL(req.url).searchParams.get('at') || '').split(',')) || '';

async function repack(req, env, stem) {
  if (!env.PHOTOS || !await fromOurWorkflow(req, env)) return new Response('Not allowed', { status: 403 });
  if (!NAME.test(stem) || !await listed(env, stem)) return new Response('Not found', { status: 404 });
  const data = await req.arrayBuffer(), b = new Uint8Array(data), n = b.length;
  if (n < 10000 || n > Number(env.MAX_BYTES) || b[0] !== 255 || b[1] !== 216 || b[n - 2] !== 255 || b[n - 1] !== 217) return new Response('Not a photo', { status: 400 });
  const old = await env.PHOTOS.getWithMetadata(`${stem}.jpg`, 'stream'); if (old.value) await old.value.cancel();
  const was = old.metadata || {};
  await store(env, stem, data, { packed: 1, at: was.at, set: was.set || placeOf(req) }); // repacking does not restart the 30 days
  return new Response('ok');
}

let cleared = 0;
async function photo(req, env, ctx, stem) {
  if (!NAME.test(stem)) return new Response('Not found', { status: 404 });
  const source = sourceOf(stem), key = `${stem}.jpg`;
  const headers = { 'content-type': 'image/jpeg', 'cache-control': 'public, max-age=31536000, immutable', 'access-control-allow-origin': '*',
    'x-credit': 'Sourced from retrolens.nz and licensed by LINZ CC BY 3.0' };
  const head = req.method === 'HEAD';
  if (env.PHOTOS) {
    try {
      const { value, metadata } = await env.PHOTOS.getWithMetadata(key, 'stream');
      if (value && head) await value.cancel();
      if (value) return new Response(head ? null : value, { headers: { ...headers, 'x-copy': metadata && metadata.packed ? 'packed' : 'stored' } });
    } catch (e) { console.log('read', String(e)); return Response.redirect(source, 302); }
  }
  if (head) return new Response(null, { status: 404, headers: { 'x-copy': 'none' } });
  if (!env.PHOTOS || !await listed(env, stem)) return Response.redirect(source, 302);
  const r = await fetch(source, { headers: { 'user-agent': 'nzgeo photo copy (github.com/achubu/nzgeo)' } });
  if (!r.ok || !/^image\/jpe?g/.test(r.headers.get('content-type') || '')) return new Response('Not found', { status: 404 });
  const data = await r.arrayBuffer(), keep = data.byteLength <= Number(env.MAX_BYTES);
  if (keep) ctx.waitUntil(store(env, stem, data, { set: placeOf(req) }).catch(async e => { // full: clear the oldest and try once more
    console.log('write', String(e)); if (Date.now() - cleared < 6e5) return; cleared = Date.now();
    await tidy(env, Number(env.MAX_TOTAL) * .8); await store(env, stem, data, { set: placeOf(req) });
  }).catch(e => console.log('not kept', String(e))));
  return new Response(data, { headers: { ...headers, 'x-copy': keep ? 'new' : 'not kept' } });
}

export default {
  // once a day
  async scheduled(event, env) { const { todo, ...r } = await tidy(env); console.log('tidy', JSON.stringify(r)); },
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    if (req.method === 'OPTIONS') return json(env, {});
    if (url.pathname === '/') return json(env, { ok: true, token: !!env.GITHUB_TOKEN, storage: !!env.PHOTOS });
    if (url.pathname === '/tidy' && req.method === 'POST') return await fromOurWorkflow(req, env) ? json(env, await tidy(env)) : json(env, { error: 'not allowed' }, 403);
    if (url.pathname.startsWith('/photo/') && req.method === 'PUT') return repack(req, env, url.pathname.slice(7));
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
