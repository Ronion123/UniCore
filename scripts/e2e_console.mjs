#!/usr/bin/env node
/*
 * 控制台交互级 E2E（Chrome CDP，无 npm 依赖）
 *
 * 前置：
 *   1) 控制面 + PG + Agent 已启动（见 docs/runbooks/003）
 *   2) 静态服务：python -m http.server 18080 --directory prototype
 *   3) seed 数据：至少一个已发布模板（ros2-jazzy-basic / alpine-headless）、一个桌面会话
 *
 * 用法：
 *   node scripts/e2e_console.mjs
 * 环境变量：
 *   UNICORE_CONSOLE_URL  默认 http://127.0.0.1:18080/console-live.html
 *   UNICORE_API_BASE     默认 http://127.0.0.1:18000
 *   UNICORE_ADMIN_TOKEN  默认空（控制台免登录；仅当后端显式设置了 RUNTIME_ADMIN_TOKEN 时才需要）
 *   UNICORE_SEED_FILE    默认 .tmp/console_seed.json（desktop_session / desktop_instance）
 *   UNICORE_CHROME       默认自动探测 Chrome / Edge
 */

import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const CONSOLE_URL = process.env.UNICORE_CONSOLE_URL || 'http://127.0.0.1:18080/console-live.html';
const API = (process.env.UNICORE_API_BASE || 'http://127.0.0.1:18000').replace(/\/$/, '');
const TOKEN = process.env.UNICORE_ADMIN_TOKEN || '';
const SEED_FILE = process.env.UNICORE_SEED_FILE || '.tmp/console_seed.json';
const DEBUG_PORT = 9333;
const E2E_TEMPLATE = 'console-e2e';
const E2E_PLATFORM = 'console-e2e';

function findChrome() {
  const candidates = [
    process.env.UNICORE_CHROME,
    process.env.CHROME_PATH,
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA, 'Google/Chrome/Application/chrome.exe') : null,
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
  ].filter(Boolean);
  for (const c of candidates) if (fs.existsSync(c)) return c;
  throw new Error('找不到 Chrome / Edge，请设置 UNICORE_CHROME');
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let ok = 0;
let fail = 0;
function check(name, cond, detail = '') {
  if (cond) { ok++; console.log(`  PASS ${name} ${detail}`.trimEnd()); }
  else { fail++; console.log(`  FAIL ${name} ${detail}`.trimEnd()); }
}

let seed = {};
try { seed = JSON.parse(fs.readFileSync(SEED_FILE, 'utf8')); } catch { /* optional */ }
let priorDefaultProfileId = null; // 创建测试规格前的默认规格，清理时恢复
let baseUrl = `${CONSOLE_URL}?api=${encodeURIComponent(API)}`;
if (TOKEN) baseUrl += `&token=${encodeURIComponent(TOKEN)}`;

const chrome = spawn(
  findChrome(),
  [
    '--headless=new',
    `--remote-debugging-port=${DEBUG_PORT}`,
    `--user-data-dir=${path.join(os.tmpdir(), 'unicore-console-e2e-' + process.pid)}`,
    '--window-size=1440,900',
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-gpu',
    '--disable-popup-blocking',
    'about:blank',
  ],
  { stdio: 'ignore' },
);

let ws;
let seq = 0;
const pending = new Map();
const errors = [];

async function waitChrome() {
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/version`);
      if (r.ok) return;
    } catch { /* not up yet */ }
    await sleep(300);
  }
  throw new Error('Chrome 调试端口未就绪');
}

function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evalJs(expression) {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Error('JS 异常：' + JSON.stringify(r.exceptionDetails).slice(0, 400));
  return r.result.value;
}

async function waitFor(expression, timeout = 15000, label = '') {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    try { if (await evalJs(expression)) return true; } catch { /* retry */ }
    await sleep(200);
  }
  throw new Error('等待超时：' + (label || expression));
}

async function waitUntil(fn, timeout = 15000, label = '') {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    try { if (await fn()) return true; } catch { /* retry */ }
    await sleep(300);
  }
  throw new Error('等待超时：' + label);
}

async function api(pathname, opts = {}) {
  const headers = {};
  if (TOKEN) headers['X-UniCore-Admin-Token'] = TOKEN;
  if (opts.body) headers['Content-Type'] = 'application/json';
  const r = await fetch(API + pathname, { method: opts.method || 'GET', headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (r.status === 204) return null;
  const text = await r.text();
  try { return JSON.parse(text); } catch { return { status: r.status, text }; }
}

async function cleanupE2E() {
  try {
    const tpls = (await api('/api/admin/v1/runtime/templates')).items || [];
    for (const t of tpls.filter((x) => x.code === E2E_TEMPLATE)) {
      for (const r of t.releases || []) {
        if (r.status === 'published') await api(`/api/admin/v1/runtime/releases/${r.id}/disable`, { method: 'POST' });
      }
      await api(`/api/admin/v1/runtime/templates/${t.id}`, { method: 'DELETE' });
    }
  } catch { /* best effort */ }
  try {
    const plats = (await api('/api/admin/v1/runtime/platforms')).items || [];
    for (const p of plats.filter((x) => x.code === E2E_PLATFORM)) {
      await api(`/api/admin/v1/runtime/platforms/${p.id}`, { method: 'DELETE' });
    }
  } catch { /* best effort */ }
  try {
    const imgs = (await api('/api/admin/v1/runtime/images')).items || [];
    for (const img of imgs.filter((x) => (x.name || '').includes('控制台 E2E'))) {
      for (const v of img.versions || []) {
        if (v.status === 'published') await api(`/api/admin/v1/runtime/versions/${v.id}/disable`, { method: 'POST' });
      }
      await api(`/api/admin/v1/runtime/images/${img.id}`, { method: 'DELETE' });
    }
  } catch { /* best effort */ }
  try {
    const profs = (await api('/api/admin/v1/runtime/resource-profiles')).items || [];
    for (const p of profs.filter((x) => (x.name || '').includes('控制台 E2E'))) {
      await api(`/api/admin/v1/runtime/resource-profiles/${p.id}`, { method: 'DELETE' });
    }
    // E2E 期间把默认规格指向了测试规格；清理后恢复原来的默认（若已不存在则退而取第一个启用的）
    const rest = (await api('/api/admin/v1/runtime/resource-profiles')).items || [];
    if (rest.length && !rest.some((x) => x.is_default)) {
      const restore = (priorDefaultProfileId && rest.find((x) => x.id === priorDefaultProfileId)) || rest.find((x) => x.enabled) || rest[0];
      await api(`/api/admin/v1/runtime/resource-profiles/${restore.id}`, { method: 'PATCH', body: { is_default: true } });
    }
  } catch { /* best effort */ }
}

async function openPanelFor(text) {
  return evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes(${JSON.stringify(text)}));
    return !!panel;
  })()`);
}

try {
  await cleanupE2E(); // 清掉上次失败残留
  await waitChrome();
  const target = await (await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/new?${encodeURIComponent(baseUrl)}`, { method: 'PUT' })).json();
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.addEventListener('open', res); ws.addEventListener('error', rej); });
  ws.addEventListener('message', (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(JSON.stringify(msg.error))); else resolve(msg.result);
      return;
    }
    if (msg.method === 'Runtime.exceptionThrown') errors.push('exception: ' + JSON.stringify(msg.params.exceptionDetails).slice(0, 300));
    if (msg.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(msg.params.type)) {
      errors.push(`console.${msg.params.type}: ` + msg.params.args.map((a) => a.value || a.description || '').join(' ').slice(0, 300));
    }
  });

  await send('Runtime.enable');
  await send('Page.enable');
  await send('Page.navigate', { url: baseUrl });
  await sleep(600);

  // ---------- 1. 打开即进（无登录门）+ 总览 ----------
  try {
    await waitFor(`document.querySelectorAll('.uc-nav').length >= 7 && document.querySelectorAll('.live-card').length === 4`, 20000, '总览渲染');
  } catch (e) {
    console.log('  DEBUG body=' + String(await evalJs(`document.body ? document.body.innerText.slice(0, 300) : 'no body'`)).replace(/\n/g, ' / '));
    throw e;
  }
  const gateHidden = await evalJs(`!document.getElementById('gate') && document.querySelectorAll('.live-modal:not([hidden])').length === 0`);
  check('打开即进：无登录门 / 无弹窗', gateHidden, '');
  const conn = await evalJs(`document.getElementById('connText').textContent`);
  check('总览：连接状态已连接', conn.includes('已连接'), conn);
  const overviewEvents = await evalJs(`document.querySelectorAll('.uc-list li').length`);
  check('总览：最近事件有内容', overviewEvents >= 1, String(overviewEvents));

  // ---------- 2. 实例列表 + 新建会话 ----------
  await evalJs(`document.querySelector('.uc-nav[data-go="instances"]').click()`);
  await waitFor(`document.querySelectorAll('tr[data-instance]').length >= 1`, 10000, '实例列表');
  const beforeCount = await evalJs(`document.querySelectorAll('tr[data-instance]').length`);

  await evalJs(`document.querySelector('.uc-bar [data-act="new-session"]').click()`);
  await waitFor(`!document.getElementById('new-modal').hidden`, 5000, '新建会话弹窗');
  const tplOptions = await evalJs(`Array.from(document.querySelectorAll('#new-template option')).map((o) => o.value)`);
  check('新建会话：模板下拉来自接口', tplOptions.includes('alpine-headless'), JSON.stringify(tplOptions));
  await evalJs(`(() => {
    const s = document.getElementById('new-template');
    s.value = 'alpine-headless'; s.dispatchEvent(new Event('change'));
    document.getElementById('new-user').value = 'student_e2e';
    document.getElementById('new-ttl').value = '15';
    document.getElementById('new-name').value = '控制台 E2E';
  })()`);
  await evalJs(`document.querySelector('[data-act="new-submit"]').click()`);
  await waitFor(`document.getElementById('new-modal').hidden`, 10000, '提交后关闭弹窗');
  await waitFor(`Array.from(document.querySelectorAll('tr[data-instance]')).some((tr) => tr.textContent.includes('控制台 E2E'))`, 20000, '新实例行出现');
  const row = await evalJs(`(() => {
    const tr = Array.from(document.querySelectorAll('tr[data-instance]')).find((t) => t.textContent.includes('控制台 E2E'));
    return { inst: tr.dataset.instance, sess: tr.dataset.session };
  })()`);
  check('新建会话：实例出现在列表', !!row.inst, row.inst || '');
  const afterCount = await evalJs(`document.querySelectorAll('tr[data-instance]').length`);
  check('新建会话：列表数量 +1', afterCount === beforeCount + 1, `${beforeCount} -> ${afterCount}`);

  let sess;
  for (let i = 0; i < 35; i++) {
    sess = await api('/api/admin/v1/runtime/sessions/' + row.sess);
    if (sess.instances?.[0]?.status === 'running') break;
    await sleep(800);
  }
  check('新建会话：实例运行中（模板默认 headless）', sess.instances?.[0]?.status === 'running', `${sess.status}/${sess.instances?.[0]?.status}`);

  // ---------- 3. 详情 / 日志 / 无头提示 / 释放 ----------
  await evalJs(`document.querySelector('tr[data-instance="${row.inst}"]').click()`);
  await waitFor(`document.querySelectorAll('.uc-tab').length === 3 && document.querySelector('.uc-head h1')`, 10000, '详情页');
  const h1 = await evalJs(`document.querySelector('.uc-head h1').textContent`);
  check('详情：标题含实例号', h1.includes(row.inst), h1);
  const dlText = await evalJs(`document.querySelector('.uc-dl').textContent`);
  check('详情：配置含运行时与模板', dlText.includes('headless') && dlText.includes('alpine-headless'), '');
  check('详情：创建时间已展示', !/创建时间\s*—/.test(dlText.replace(/\s+/g, ' ')), '');

  await evalJs(`document.querySelector('[data-detail-tab="logs"]').click()`);
  await waitFor(`document.querySelector('.live-log .uc-term__body p') || document.querySelector('.live-empty-hint')`, 10000, '日志内容');
  await sleep(600);
  const logText = await evalJs(`(document.querySelector('.live-log .uc-term__body p') || {}).textContent || ''`);
  check('日志：读取到容器日志', logText.length > 0, `${logText.length} 字符`);

  await evalJs(`document.querySelector('[data-detail-tab="desktop"]').click()`);
  await waitFor(`document.querySelector('[data-detail-tab="desktop"].is-on')`, 5000, '桌面 tab');
  const deskTab = await evalJs(`document.querySelector('.uc-tabs').parentElement.textContent`);
  check('桌面：无头实例无桌面入口提示', deskTab.includes('无头实例没有桌面入口'), '');

  await evalJs(`document.querySelector('[data-detail-tab="info"]').click()`);
  await waitFor(`document.querySelector('[data-act="delete"]')`, 5000, '释放按钮');
  await evalJs(`document.querySelector('[data-act="delete"]').click()`);
  await waitFor(`!document.getElementById('del-modal').hidden`, 5000, '删除确认弹窗');
  await evalJs(`(() => { const i = document.getElementById('del-input'); i.value = 'wrong-name'; i.dispatchEvent(new Event('input')); })()`);
  check('释放：输入不匹配时按钮禁用', (await evalJs(`document.getElementById('del-ok').disabled`)) === true, '');
  await evalJs(`(() => { const i = document.getElementById('del-input'); i.value = ${JSON.stringify(row.inst)}; i.dispatchEvent(new Event('input')); })()`);
  check('释放：输入实例号后按钮可用', (await evalJs(`document.getElementById('del-ok').disabled === false`)), '');
  await evalJs(`document.getElementById('del-ok').click()`);
  await waitFor(`document.getElementById('del-modal').hidden`, 10000, '释放完成');
  await waitFor(`document.querySelectorAll('tr[data-instance]').length === ${afterCount - 1}`, 10000, '列表刷新');
  const after = await api('/api/admin/v1/runtime/sessions/' + row.sess);
  check('释放：会话 CLOSED 且实例清空', after.status === 'closed' && after.instances.length === 0, `${after.status}/${after.instances.length}`);

  // ---------- 4. 桌面入口（真实桌面会话） ----------
  if (seed.desktop_session && seed.desktop_instance) {
    await send('Page.navigate', { url: `${baseUrl}&view=detail&session=${encodeURIComponent(seed.desktop_session)}&instance=${encodeURIComponent(seed.desktop_instance)}` });
    await waitFor(`document.querySelectorAll('.uc-tab').length === 3 && document.querySelector('.uc-head h1')`, 15000, '桌面实例详情');
    await waitFor(`document.querySelector('.uc-head h1').textContent.includes('${seed.desktop_instance}')`, 10000, '桌面实例标题');
    await evalJs(`document.querySelector('[data-detail-tab="desktop"]').click()`);
    await waitFor(`document.querySelector('[data-act="access"]')`, 5000, '获取入口按钮');
    await evalJs(`document.querySelector('[data-act="access"]').click()`);
    await waitFor(`(document.querySelector('.live-url') || {}).textContent && document.querySelector('.live-url').textContent.includes('/runtime/')`, 10000, '桌面 URL 回显');
    const liveUrl = await evalJs(`document.querySelector('.live-url').textContent.trim()`);
    check('桌面：拿到票据入口地址', liveUrl.startsWith('http') && liveUrl.includes('/runtime/'), liveUrl.slice(0, 64) + '…');
    await sleep(1200);
    const targets = await (await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/list`)).json();
    check('桌面：新窗口打开 Agent VNC 入口', targets.some((t) => (t.url || '').includes(':18100/runtime/')), targets.map((t) => t.url).find((u) => u && u.includes('/runtime/'))?.slice(0, 60) || '');
  } else {
    console.log('  SKIP 桌面入口（缺少 .tmp/console_seed.json）');
  }

  // ---------- 5. 模板表单 ----------
  await evalJs(`document.querySelector('.uc-nav[data-go="templates"]').click()`);
  await waitFor(`document.querySelector('[data-act="new-template"]')`, 10000, '模板页');
  await evalJs(`document.querySelector('.uc-head__act [data-act="new-template"]').click()`);
  await waitFor(`!document.getElementById('tpl-modal').hidden`, 5000, '新建模板弹窗');
  await evalJs(`(() => {
    document.getElementById('tpl-code').value = '${E2E_TEMPLATE}';
    document.getElementById('tpl-name').value = '控制台 E2E 模板';
    document.getElementById('tpl-desc').value = '由 e2e_console.mjs 创建';
  })()`);
  await evalJs(`document.querySelector('[data-act="tpl-submit"]').click()`);
  await waitFor(`document.getElementById('tpl-modal').hidden`, 10000, '模板创建后关闭');
  await waitFor(`${await openPanelForExpr(E2E_TEMPLATE)}`, 10000, '模板面板出现');
  const tplApi = (await api('/api/admin/v1/runtime/templates')).items.find((t) => t.code === E2E_TEMPLATE);
  check('模板：新建模板成功', !!tplApi && tplApi.status === 'draft', tplApi ? tplApi.id.slice(0, 8) : '');

  // 新建版本（选 alpine 镜像，headless）
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('${E2E_TEMPLATE}'));
    panel.querySelector('[data-act="open-rel"]').click();
  })()`);
  await waitFor(`!document.getElementById('rel-modal').hidden`, 5000, '新建版本弹窗');
  const imageOpt = await evalJs(`(() => {
    const opts = Array.from(document.querySelectorAll('#rel-image option'));
    const hit = opts.find((o) => o.textContent.includes('alpine:latest')) || opts[0];
    return hit ? hit.value : '';
  })()`);
  check('模板：镜像版本下拉来自接口（含已发布 alpine）', !!imageOpt, imageOpt ? 'ok' : '无可用镜像版本');
  await evalJs(`(() => {
    document.getElementById('rel-version').value = '1.0.0';
    document.getElementById('rel-image').value = ${JSON.stringify(imageOpt)};
    document.getElementById('rel-cpu').value = '1';
    document.getElementById('rel-mem').value = '1024';
    document.getElementById('rel-class').value = 'headless';
    document.getElementById('rel-notes').value = 'console e2e';
  })()`);
  await evalJs(`document.querySelector('[data-act="rel-submit"]').click()`);
  await waitFor(`document.getElementById('rel-modal').hidden`, 10000, '版本创建后关闭');
  await waitFor(`document.body.innerText.includes('v1.0.0')`, 10000, '版本行出现');
  let tplNow = (await api('/api/admin/v1/runtime/templates')).items.find((t) => t.code === E2E_TEMPLATE);
  check('模板：新建版本成功（草稿）', tplNow?.releases?.some((r) => r.version === '1.0.0' && r.status === 'draft' && r.runtime_class === 'headless'), '');

  // 发布版本
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('${E2E_TEMPLATE}'));
    panel.querySelector('[data-act="publish-release"]').click();
  })()`);
  await waitUntil(async () => {
    const t = (await api('/api/admin/v1/runtime/templates')).items.find((x) => x.code === E2E_TEMPLATE);
    return t?.status === 'published' && t.releases?.some((r) => r.version === '1.0.0' && r.status === 'published');
  }, 12000, '模板版本发布');
  check('模板：发布版本成功', true, 'published');

  // 授权平台
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('${E2E_TEMPLATE}'));
    panel.querySelector('[data-act="open-auth"]').click();
  })()`);
  await waitFor(`!document.getElementById('auth-modal').hidden`, 5000, '授权弹窗');
  const authOpt = await evalJs(`(() => {
    const opts = Array.from(document.querySelectorAll('#auth-platform option'));
    const hit = opts.find((o) => o.textContent.includes('teachos')) || opts[0];
    return hit ? hit.value : '';
  })()`);
  check('模板：授权平台下拉有 teachos', !!authOpt, authOpt ? 'ok' : '');
  await evalJs(`document.getElementById('auth-platform').value = ${JSON.stringify(authOpt)}`);
  await evalJs(`document.querySelector('[data-act="auth-submit"]').click()`);
  await waitFor(`document.getElementById('auth-modal').hidden`, 10000, '授权后关闭');
  await waitUntil(async () => {
    const t = (await api('/api/admin/v1/runtime/templates')).items.find((x) => x.code === E2E_TEMPLATE);
    return t?.authorized_platform_ids?.length === 1;
  }, 10000, '模板授权生效');
  check('模板：授权平台成功', true, 'teachos');
  const authChipShown = await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('${E2E_TEMPLATE}'));
    return panel ? panel.textContent.includes('teachos') : false;
  })()`);
  check('模板：授权结果回显在模板卡片', authChipShown, '');

  // 停用版本 → 删除模板
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('${E2E_TEMPLATE}'));
    panel.querySelector('[data-act="disable-release"]').click();
  })()`);
  await waitUntil(async () => {
    const t = (await api('/api/admin/v1/runtime/templates')).items.find((x) => x.code === E2E_TEMPLATE);
    return t && t.releases?.every((r) => r.status !== 'published');
  }, 10000, '版本停用');
  await waitFor(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('${E2E_TEMPLATE}'));
    return !!(panel && panel.querySelector('[data-act="delete-template"]'));
  })()`, 10000, '删除按钮出现');
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('${E2E_TEMPLATE}'));
    panel.querySelector('[data-act="delete-template"]').click();
  })()`);
  await waitFor(`!document.getElementById('confirm-modal').hidden`, 5000, '删除模板确认');
  await evalJs(`document.getElementById('confirm-ok').click()`);
  await waitUntil(async () => {
    const t = (await api('/api/admin/v1/runtime/templates')).items.find((x) => x.code === E2E_TEMPLATE);
    return !t;
  }, 10000, '模板删除');
  check('模板：停用版本并删除草稿模板', true, '');

  // ---------- 6. 平台表单 ----------
  await evalJs(`document.querySelector('.uc-nav[data-go="platforms"]').click()`);
  await waitFor(`document.querySelector('[data-act="new-platform"]')`, 10000, '平台页');
  await evalJs(`document.querySelector('.uc-head__act [data-act="new-platform"]').click()`);
  await waitFor(`!document.getElementById('plat-modal').hidden`, 5000, '接入平台弹窗');
  await evalJs(`(() => {
    document.getElementById('pnew-code').value = '${E2E_PLATFORM}';
    document.getElementById('pnew-name').value = '控制台 E2E 平台';
  })()`);
  await evalJs(`document.querySelector('[data-act="plat-submit"]').click()`);
  await waitFor(`!document.getElementById('secret-modal').hidden`, 10000, '回调密钥弹窗');
  const secret1 = await evalJs(`document.getElementById('secret-value').textContent`);
  check('平台：接入平台并展示回调密钥（一次）', secret1.startsWith('whsec_'), secret1.slice(0, 10) + '…');
  await evalJs(`document.querySelector('[data-act="secret-close"]').click()`);
  await waitFor(`!document.getElementById('secret-modal').hidden === false`, 3000, '密钥弹窗关闭');
  await waitFor(`document.body.innerText.includes('${E2E_PLATFORM}')`, 10000, '平台行出现');
  const platApi = (await api('/api/admin/v1/runtime/platforms')).items.find((p) => p.code === E2E_PLATFORM);
  check('平台：平台创建成功', !!platApi, platApi ? platApi.id.slice(0, 8) : '');

  // 管理弹窗：公钥 / 配额 / 基本信息 / 轮换 / 吊销 / 删除
  await evalJs(`(() => {
    const tr = Array.from(document.querySelectorAll('tr')).find((x) => x.textContent.includes('${E2E_PLATFORM}'));
    tr.querySelector('[data-act="open-platform"]').click();
  })()`);
  await waitFor(`!document.getElementById('plat-detail-modal').hidden`, 5000, '平台管理弹窗');

  const { publicKey } = crypto.generateKeyPairSync('rsa', { modulusLength: 2048 });
  const pem = publicKey.export({ type: 'spki', format: 'pem' });
  await evalJs(`(() => {
    document.getElementById('cred-kid').value = 'e2e-k1';
    document.getElementById('cred-pem').value = ${JSON.stringify(pem)};
  })()`);
  await evalJs(`document.querySelector('[data-act="cred-add"]').click()`);
  await waitFor(`document.getElementById('pd-body').textContent.includes('e2e-k1')`, 10000, '公钥登记回显');
  let detail = await api('/api/admin/v1/runtime/platforms/' + platApi.id);
  check('平台：登记 RS256 公钥', detail.credentials?.some((c) => c.kid === 'e2e-k1' && c.status === 'active'), '');

  await evalJs(`(() => {
    document.getElementById('q-sessions').value = '7';
    document.getElementById('q-desktops').value = '3';
    document.getElementById('q-headless').value = '9';
  })()`);
  await evalJs(`document.querySelector('[data-act="quota-save"]').click()`);
  await waitUntil(async () => {
    const d = await api('/api/admin/v1/runtime/platforms/' + platApi.id);
    return d.quota?.max_sessions === 7 && d.quota?.max_desktops === 3 && d.quota?.max_headless === 9;
  }, 10000, '保存配额');
  check('平台：保存配额', true, '7 / 3 / 9');

  await evalJs(`(() => {
    document.getElementById('pd-name').value = '控制台 E2E 平台（改）';
    document.getElementById('pd-cb').value = 'http://127.0.0.1:19999/hook';
  })()`);
  await evalJs(`document.querySelector('[data-act="pd-save"]').click()`);
  await waitUntil(async () => {
    const d = await api('/api/admin/v1/runtime/platforms/' + platApi.id);
    return d.platform?.name === '控制台 E2E 平台（改）' && d.platform?.callback_url === 'http://127.0.0.1:19999/hook';
  }, 10000, '保存基本信息');
  check('平台：保存基本信息（名称/回调地址）', true, '');

  await evalJs(`document.querySelector('[data-act="rotate-secret"]').click()`);
  await waitFor(`!document.getElementById('confirm-modal').hidden`, 5000, '轮换确认');
  await evalJs(`document.getElementById('confirm-ok').click()`);
  await waitFor(`!document.getElementById('secret-modal').hidden`, 10000, '轮换后密钥弹窗');
  const secret2 = await evalJs(`document.getElementById('secret-value').textContent`);
  check('平台：轮换回调密钥（新密钥展示一次）', secret2.startsWith('whsec_') && secret2 !== secret1, secret2.slice(0, 10) + '…');
  await evalJs(`document.querySelector('[data-act="secret-close"]').click()`);

  await evalJs(`(() => {
    const c = document.querySelector('#pd-body [data-act="cred-revoke"]');
    c.click();
  })()`);
  await waitFor(`!document.getElementById('confirm-modal').hidden`, 5000, '吊销确认');
  await evalJs(`document.getElementById('confirm-ok').click()`);
  await waitUntil(async () => {
    const d = await api('/api/admin/v1/runtime/platforms/' + platApi.id);
    return d.credentials?.every((c) => c.status === 'revoked');
  }, 10000, '吊销公钥');
  check('平台：吊销公钥', true, '');

  await evalJs(`document.querySelector('[data-act="delete-platform"]').click()`);
  await waitFor(`!document.getElementById('confirm-modal').hidden`, 5000, '删除平台确认');
  await evalJs(`document.getElementById('confirm-ok').click()`);
  await waitUntil(async () => {
    const plats = (await api('/api/admin/v1/runtime/platforms')).items;
    return !plats.some((p) => p.code === E2E_PLATFORM);
  }, 10000, '删除平台');
  check('平台：删除平台', true, '');
  await sleep(400);
  // 注意排除 toast（提示文字里也含平台 code）
  const platRowGone = await evalJs(`!document.getElementById('view').innerText.includes('${E2E_PLATFORM}')`);
  check('平台：列表刷新后行消失', platRowGone, '');

  // ---------- 7. 镜像表单 ----------
  await evalJs(`document.querySelector('.uc-nav[data-go="images"]').click()`);
  await waitFor(`document.querySelector('[data-act="new-image"]')`, 10000, '镜像页');
  await evalJs(`document.querySelector('.uc-head__act [data-act="new-image"]').click()`);
  await waitFor(`!document.getElementById('img-modal').hidden`, 5000, '登记镜像弹窗');
  await evalJs(`(() => {
    document.getElementById('img-name').value = '控制台 E2E 镜像';
    document.getElementById('img-desc').value = '由 e2e_console.mjs 创建';
    document.getElementById('img-baseos').value = 'ubuntu-22.04';
    document.getElementById('img-desktop').value = 'kasmvnc';
  })()`);
  await evalJs(`document.querySelector('[data-act="img-submit"]').click()`);
  await waitFor(`document.getElementById('img-modal').hidden`, 10000, '镜像创建后关闭');
  await waitFor(`Array.from(document.querySelectorAll('.uc-panel')).some((p) => p.textContent.includes('控制台 E2E 镜像'))`, 10000, '镜像面板出现');
  const imgApi = (await api('/api/admin/v1/runtime/images')).items.find((x) => x.name === '控制台 E2E 镜像');
  check('镜像：登记镜像成功', !!imgApi && imgApi.status === 'draft' && imgApi.desktop === 'kasmvnc', imgApi ? imgApi.id.slice(0, 8) : '');

  // 编辑镜像
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('控制台 E2E 镜像'));
    panel.querySelector('[data-act="edit-image"]').click();
  })()`);
  await waitFor(`!document.getElementById('img-modal').hidden`, 5000, '编辑镜像弹窗');
  const editPrefill = await evalJs(`document.getElementById('img-name').value`);
  check('镜像：编辑弹窗回填名称', editPrefill === '控制台 E2E 镜像', editPrefill);
  await evalJs(`(() => {
    document.getElementById('img-name').value = '控制台 E2E 镜像（改）';
    document.getElementById('img-desc').value = '改名后的描述';
  })()`);
  await evalJs(`document.querySelector('[data-act="img-submit"]').click()`);
  await waitUntil(async () => {
    const imgs = (await api('/api/admin/v1/runtime/images')).items;
    return imgs.some((x) => x.name === '控制台 E2E 镜像（改）') && !imgs.some((x) => x.name === '控制台 E2E 镜像');
  }, 10000, '镜像编辑保存');
  check('镜像：编辑镜像名称/描述', true, '');

  // 新增版本
  await waitFor(`Array.from(document.querySelectorAll('.uc-panel')).some((p) => p.textContent.includes('控制台 E2E 镜像（改）'))`, 10000, '改名后面板');
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('控制台 E2E 镜像（改）'));
    panel.querySelector('[data-act="open-imgver"]').click();
  })()`);
  await waitFor(`!document.getElementById('imgver-modal').hidden`, 5000, '新增镜像版本弹窗');
  await evalJs(`(() => {
    document.getElementById('imgver-version').value = '1.0.0';
    document.getElementById('imgver-ref').value = 'alpine:latest';
    document.getElementById('imgver-digest').value = 'sha256:console-e2e';
    document.getElementById('imgver-size').value = '0.5';
    document.getElementById('imgver-os').value = 'alpine 3.20';
    document.getElementById('imgver-user').value = 'kasm-user';
    document.getElementById('imgver-notes').value = 'console e2e';
  })()`);
  await evalJs(`document.querySelector('[data-act="imgver-submit"]').click()`);
  await waitFor(`document.getElementById('imgver-modal').hidden`, 10000, '版本创建后关闭');
  await waitUntil(async () => {
    const imgs = (await api('/api/admin/v1/runtime/images')).items;
    const img = imgs.find((x) => x.name === '控制台 E2E 镜像（改）');
    return img && img.versions?.some((v) => v.version === '1.0.0' && v.status === 'draft' && v.image_ref === 'alpine:latest' && v.size_bytes === 500000000);
  }, 10000, '镜像版本创建');
  check('镜像：新增版本成功（草稿 / 大小换算 / 元数据）', true, '1.0.0');

  // 编辑草稿版本
  await waitFor(`Array.from(document.querySelectorAll('.uc-panel')).some((p) => p.textContent.includes('控制台 E2E 镜像（改）'))`, 10000, '镜像面板（草稿）');
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('控制台 E2E 镜像（改）'));
    panel.querySelector('[data-act="edit-imgver"]').click();
  })()`);
  await waitFor(`!document.getElementById('imgver-modal').hidden`, 5000, '编辑草稿版本弹窗');
  const verEdit = await evalJs(`({
    title: document.getElementById('imgver-h').textContent,
    ver: document.getElementById('imgver-version').value,
    disabled: document.getElementById('imgver-version').disabled,
    ref: document.getElementById('imgver-ref').value,
    size: document.getElementById('imgver-size').value,
    btn: document.getElementById('imgver-submit').textContent
  })`);
  check('镜像：草稿版本编辑弹窗回填（版本号锁定）',
    verEdit.title.includes('编辑镜像版本 v1.0.0') && verEdit.ver === '1.0.0' && verEdit.disabled === true &&
    verEdit.ref === 'alpine:latest' && verEdit.size === '0.5' && verEdit.btn === '保存',
    JSON.stringify(verEdit));
  await evalJs(`(() => {
    document.getElementById('imgver-ref').value = 'alpine:3.20';
    document.getElementById('imgver-digest').value = 'sha256:console-e2e-v2';
    document.getElementById('imgver-size').value = '0.6';
    document.getElementById('imgver-notes').value = '草稿已编辑';
  })()`);
  await evalJs(`document.getElementById('imgver-submit').click()`);
  await waitFor(`document.getElementById('imgver-modal').hidden`, 10000, '草稿版本保存后关闭');
  await waitUntil(async () => {
    const img = (await api('/api/admin/v1/runtime/images')).items.find((x) => x.name === '控制台 E2E 镜像（改）');
    const v = img?.versions?.find((x) => x.version === '1.0.0');
    return v && v.status === 'draft' && v.image_ref === 'alpine:3.20' && v.digest === 'sha256:console-e2e-v2' && v.size_bytes === 600000000 && v.notes === '草稿已编辑';
  }, 10000, '草稿版本保存');
  check('镜像：编辑草稿版本（image_ref/digest/大小/备注）', true, '');

  // 发布版本
  await waitFor(`Array.from(document.querySelectorAll('.uc-panel')).some((p) => p.textContent.includes('控制台 E2E 镜像（改）'))`, 10000, '镜像面板刷新');
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('控制台 E2E 镜像（改）'));
    panel.querySelector('[data-act="publish-version"]').click();
  })()`);
  await waitUntil(async () => {
    const img = (await api('/api/admin/v1/runtime/images')).items.find((x) => x.name === '控制台 E2E 镜像（改）');
    return img?.status === 'published' && img.versions?.some((v) => v.status === 'published');
  }, 12000, '发布镜像版本');
  check('镜像：发布版本成功', true, 'published');

  // 发布后不再提供编辑（只有草稿可改）
  await waitFor(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('控制台 E2E 镜像（改）'));
    return !!(panel && panel.querySelector('[data-act="disable-version"]') && !panel.querySelector('[data-act="edit-imgver"]'));
  })()`, 10000, '发布后编辑按钮消失');
  check('镜像：已发布版本不可编辑（无编辑按钮）', true, '');

  // 停用版本（取消发布后才能删除镜像）
  await waitFor(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('控制台 E2E 镜像（改）'));
    return !!(panel && panel.querySelector('[data-act="disable-version"]'));
  })()`, 10000, '停用按钮出现');
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('控制台 E2E 镜像（改）'));
    panel.querySelector('[data-act="disable-version"]').click();
  })()`);
  await waitUntil(async () => {
    const img = (await api('/api/admin/v1/runtime/images')).items.find((x) => x.name === '控制台 E2E 镜像（改）');
    return img && img.versions?.every((v) => v.status !== 'published');
  }, 10000, '停用镜像版本');
  check('镜像：停用版本成功', true, '');

  // 删除镜像
  await waitFor(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('控制台 E2E 镜像（改）'));
    return !!(panel && panel.querySelector('[data-act="delete-image"]'));
  })()`, 10000, '删除镜像按钮出现');
  await evalJs(`(() => {
    const panel = Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes('控制台 E2E 镜像（改）'));
    panel.querySelector('[data-act="delete-image"]').click();
  })()`);
  await waitFor(`!document.getElementById('confirm-modal').hidden`, 5000, '删除镜像确认');
  await evalJs(`document.getElementById('confirm-ok').click()`);
  await waitUntil(async () => {
    const imgs = (await api('/api/admin/v1/runtime/images')).items;
    return !imgs.some((x) => x.name.includes('控制台 E2E'));
  }, 10000, '删除镜像');
  check('镜像：删除镜像', true, '');
  await sleep(400);
  const imgGone = await evalJs(`!document.getElementById('view').innerText.includes('控制台 E2E')`);
  check('镜像：列表刷新后行消失', imgGone, '');

  // ---------- 8. 资源规格表单 ----------
  priorDefaultProfileId = ((await api('/api/admin/v1/runtime/resource-profiles')).items.find((p) => p.is_default) || {}).id || null;
  await evalJs(`document.querySelector('.uc-nav[data-go="profiles"]').click()`);
  await waitFor(`document.querySelector('[data-act="new-profile"]')`, 10000, '资源规格页');
  await evalJs(`document.querySelector('.uc-head__act [data-act="new-profile"]').click()`);
  await waitFor(`!document.getElementById('prof-modal').hidden`, 5000, '新建规格弹窗');
  await evalJs(`(() => {
    document.getElementById('prof-name').value = '控制台 E2E 规格';
    document.getElementById('prof-desc').value = '由 e2e_console.mjs 创建';
    document.getElementById('prof-cpu').value = '2';
    document.getElementById('prof-mem').value = '2048';
    document.getElementById('prof-sort').value = '10';
    document.getElementById('prof-enabled').checked = true;
    document.getElementById('prof-default').checked = true;
  })()`);
  await evalJs(`document.querySelector('[data-act="prof-submit"]').click()`);
  await waitFor(`document.getElementById('prof-modal').hidden`, 10000, '规格创建后关闭');
  await waitFor(`document.getElementById('view').innerText.includes('控制台 E2E 规格')`, 10000, '规格行出现');
  let profApi = (await api('/api/admin/v1/runtime/resource-profiles')).items.find((p) => p.name === '控制台 E2E 规格');
  check('规格：新建资源规格（默认/启用）', !!profApi && profApi.cpu === 2 && profApi.memory_mb === 2048 && profApi.is_default === true && profApi.enabled === true, profApi ? profApi.id.slice(0, 8) : '');

  // 编辑规格
  await evalJs(`(() => {
    const tr = Array.from(document.querySelectorAll('#view tr')).find((x) => x.textContent.includes('控制台 E2E 规格'));
    tr.querySelector('[data-act="edit-profile"]').click();
  })()`);
  await waitFor(`!document.getElementById('prof-modal').hidden`, 5000, '编辑规格弹窗');
  const profPrefill = await evalJs(`document.getElementById('prof-name').value + '|' + document.getElementById('prof-cpu').value`);
  check('规格：编辑弹窗回填', profPrefill === '控制台 E2E 规格|2', profPrefill);
  await evalJs(`(() => {
    document.getElementById('prof-name').value = '控制台 E2E 规格（改）';
    document.getElementById('prof-cpu').value = '4';
    document.getElementById('prof-mem').value = '4096';
    document.getElementById('prof-default').checked = false;
  })()`);
  await evalJs(`document.querySelector('[data-act="prof-submit"]').click()`);
  await waitUntil(async () => {
    const profs = (await api('/api/admin/v1/runtime/resource-profiles')).items;
    const p = profs.find((x) => x.name === '控制台 E2E 规格（改）');
    return p && p.cpu === 4 && p.memory_mb === 4096 && p.is_default === false;
  }, 10000, '规格编辑保存');
  check('规格：编辑名称/CPU/内存/默认', true, '');

  // 设为默认
  await waitFor(`Array.from(document.querySelectorAll('#view tr')).some((x) => x.textContent.includes('控制台 E2E 规格（改）'))`, 10000, '规格行刷新');
  await evalJs(`(() => {
    const tr = Array.from(document.querySelectorAll('#view tr')).find((x) => x.textContent.includes('控制台 E2E 规格（改）'));
    tr.querySelector('[data-act="profile-default"]').click();
  })()`);
  await waitFor(`!document.getElementById('confirm-modal').hidden`, 5000, '设为默认确认');
  await evalJs(`document.getElementById('confirm-ok').click()`);
  await waitUntil(async () => {
    const p = (await api('/api/admin/v1/runtime/resource-profiles')).items.find((x) => x.name === '控制台 E2E 规格（改）');
    return p?.is_default === true;
  }, 10000, '设为默认');
  check('规格：设为默认', true, '');

  // 新建会话弹窗可选到该规格
  await waitFor(`Array.from(document.querySelectorAll('#view tr')).some((x) => x.textContent.includes('控制台 E2E 规格（改）'))`, 10000, '规格行刷新（默认）');
  await evalJs(`document.querySelector('.uc-bar [data-act="new-session"]').click()`);
  await waitFor(`!document.getElementById('new-modal').hidden`, 5000, '新建会话弹窗（规格联动）');
  const profOptions = await evalJs(`Array.from(document.querySelectorAll('#new-profile option')).map((o) => o.textContent)`);
  check('规格：新建会话弹窗可选用（含该规格）', profOptions.some((t) => t.includes('控制台 E2E 规格（改）')), JSON.stringify(profOptions));
  await evalJs(`document.querySelector('[data-act="new-cancel"]').click()`);
  await waitFor(`document.getElementById('new-modal').hidden`, 5000, '关闭新建会话弹窗');

  // 删除规格（回到规格页）
  await evalJs(`document.querySelector('.uc-nav[data-go="profiles"]').click()`);
  await waitFor(`document.getElementById('view').innerText.includes('控制台 E2E 规格（改）')`, 10000, '规格页刷新');
  await evalJs(`(() => {
    const tr = Array.from(document.querySelectorAll('#view tr')).find((x) => x.textContent.includes('控制台 E2E 规格（改）'));
    tr.querySelector('[data-act="delete-profile"]').click();
  })()`);
  await waitFor(`!document.getElementById('confirm-modal').hidden`, 5000, '删除规格确认');
  await evalJs(`document.getElementById('confirm-ok').click()`);
  await waitUntil(async () => {
    const profs = (await api('/api/admin/v1/runtime/resource-profiles')).items;
    return !profs.some((x) => (x.name || '').includes('控制台 E2E'));
  }, 10000, '删除规格');
  check('规格：删除资源规格', true, '');
  await sleep(400);
  const profGone = await evalJs(`!document.getElementById('view').innerText.includes('控制台 E2E')`);
  check('规格：列表刷新后行消失', profGone, '');

  // ---------- 9. 控制台报错 ----------
  check('浏览器无 JS 异常 / console error', errors.length === 0, errors.slice(0, 2).join(' | '));
} catch (err) {
  fail++;
  console.log('  FAIL 脚本异常：' + (err && err.message ? err.message : err));
} finally {
  try { if (ws) ws.close(); } catch { /* ignore */ }
  try { chrome.kill(); } catch { /* ignore */ }
  await cleanupE2E();
  console.log(`\n===== CONSOLE E2E: PASS ${ok} / FAIL ${fail} =====`);
  process.exit(fail === 0 ? 0 : 1);
}

// 生成用于等待模板面板出现的 JS 表达式（供 waitFor 使用）
function openPanelForExpr(text) {
  return `!!Array.from(document.querySelectorAll('.uc-panel')).find((p) => p.textContent.includes(${JSON.stringify(text)}))`;
}
