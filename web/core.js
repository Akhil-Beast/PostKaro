// Shared API, DOM, formatting, account, and toast helpers for PostKaro UI.
'use strict';

const KEY = document.querySelector('meta[name=pk-key]').content;
const PLATS = ['youtube', 'instagram', 'facebook'];
const NAMES = {youtube: 'YouTube', instagram: 'Instagram', facebook: 'Facebook'};
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
let S = null;            // /api/state
let timer = null;        // the current page's refresh timer

function esc(t) {
  return String(t ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}
async function api(path, method = 'GET', body) {
  const r = await fetch('/api' + path, {method, headers: {'X-PostKaro': KEY, 'Content-Type': 'application/json'},
                                        body: body === undefined ? undefined : JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `${r.status} ${r.statusText}`);
  return j;
}
function debounce(fn, ms) {
  let h;
  return (...a) => { clearTimeout(h); h = setTimeout(() => fn(...a), ms); };
}
function acc(platform) {
  return (S?.accounts || []).find(a => a.platform === platform && a.active);
}
function accountsOf(platform) {
  return (S?.accounts || []).filter(a => a.platform === platform);
}
function postAcc(p) {
  return p.account ? accountsOf(p.platform).find(a => a.account_id === p.account) : acc(p.platform);
}
function accountLine(p, draft) {
  const list = accountsOf(p.platform), a = postAcc(p);
  if (!list.length) return `Not connected. <a class="link" href="#/accounts">Connect</a>`;
  if (p.account && !a) return `<span class="to-gone">The account picked for it is no longer connected.</span>`;
  if (list.length < 2 || !draft) return `to <b>${esc(a ? a.name : '')}</b>`;
  const pick = a ? a.account_id : '';
  return `<label class="to-pick"><span>to</span>
    <select class="select select-sm" data-f="account" aria-label="${NAMES[p.platform]} account for this post">
      ${list.map(x => `<option value="${esc(x.account_id)}" ${x.account_id === pick ? 'selected' : ''}>${esc(x.name)}${
        x.active ? ' (default)' : ''}${x.status === 'broken' ? ' (login failed)' : ''}</option>`).join('')}
    </select></label>`;
}
function pf(platform, size = 15) {
  return `<span class="pf ${platform}">${icon(platform, size)}${NAMES[platform]}</span>`;
}
function fmtDur(s) {
  s = Math.round(s || 0);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
function addDays(day, n) {
  const x = new Date(day + 'T12:00:00Z');
  x.setUTCDate(x.getUTCDate() + n);
  return x.toISOString().slice(0, 10);
}
function dayLabel(local) {
  const d = local.slice(0, 10), today = (S?.now || '').slice(0, 10);
  if (d === today) return 'Today';
  if (d === addDays(today, 1)) return 'Tomorrow';
  if (d === addDays(today, -1)) return 'Yesterday';
  return new Date(d + 'T12:00:00').toLocaleDateString(undefined, {weekday: 'short', day: 'numeric', month: 'short'});
}
function whenText(local) {
  return local ? `${dayLabel(local)} ${local.slice(11, 16)}` : 'Now';
}
function fromNow(local) {
  const mins = (Date.parse(local.slice(0, 16) + ':00Z') - Date.parse((S?.now || '').slice(0, 16) + ':00Z')) / 60000;
  if (!isFinite(mins)) return {text: '', late: false};
  if (mins < 0) return {text: 'This time has passed. Pick a later one, or clear it to post at once.', late: true};
  if (mins < 60) return {text: 'Goes live in under 1 hour', late: false};
  const h = Math.round(mins / 60);
  if (h < 48) return {text: `Goes live in about ${h} hour${h === 1 ? '' : 's'}`, late: false};
  return {text: `Goes live in about ${Math.round(mins / 1440)} days`, late: false};
}
function whenHint(state, when) {
  if (['live', 'cancelled', 'failed'].includes(state)) return {text: '', late: false};
  if (!when) return {text: state === 'draft' ? 'No time: goes live as soon as you press Schedule' : '', late: false};
  return fromNow(when);
}
function dayLabelUtc(iso) {
  const d = new Date(iso);
  return dayLabel(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T00:00`);
}
function ago(iso) {
  if (!iso) return 'never';
  const m = Math.round((Date.now() - Date.parse(iso)) / 60000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m} min ago`;
  if (m < 60 * 24) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} days ago`;
}
function initials(name) {
  const w = String(name || '?').replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/);
  return ((w[0] || '?')[0] + (w.length > 1 ? w[1][0] : '')).toUpperCase();
}
function thumb(src) {
  return `<img class="thumb" src="${esc(src)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">`;
}
function tagCount(text) {
  return (String(text || '').match(/(^|[^\w#])#[^\s#.,!?;:()\[\]{}"'।]+/g) || []).length;
}
function toast(text, kind = 'info', ms) {
  const box = $('#toasts');
  const t = document.createElement('div');
  t.className = `toast ${kind}`;
  t.innerHTML = `${icon({ok: 'circle-check', bad: 'circle-alert'}[kind] || 'info', 16)}<div class="grow"></div>
                 <button aria-label="Dismiss">${icon('x', 14)}</button>`;
  $('.grow', t).textContent = text;
  $('button', t).onclick = () => t.remove();
  box.append(t);
  while (box.children.length > 3) box.firstElementChild.remove();
  setTimeout(() => t.remove(), ms || (kind === 'bad' ? 9000 : 4500));
}
async function busy(btn, fn) {
  if (!btn) return fn();
  const html = btn.innerHTML;
  btn.classList.add('is-loading');
  btn.disabled = true;
  btn.innerHTML = icon('loader-circle', 15) + `<span>${esc(btn.textContent.trim())}</span>`;
  try { return await fn(); } finally {
    if (btn.isConnected) { btn.innerHTML = html; btn.disabled = false; btn.classList.remove('is-loading'); }
  }
}
