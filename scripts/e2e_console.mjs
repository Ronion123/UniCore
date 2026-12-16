#!/usr/bin/env node
/*
 * 控制台交互级 E2E（Chrome CDP，无 npm 依赖）
 *
 * 前置：
 *   1) 控制面 + PG + Agent 已启动（见 docs/runbooks/003）
 *   2) 静态服务：python -m http.server 18080 --directory prototype
 *   3) 已用 seed 数据（模板 ros2-jazzy-basic / alpine-headless，会话 S...）
 *
 * 用法：
 *   node scripts/e2e_console.mjs
 * 环境变量：
 *   UNICORE_CONSOLE_URL  默认 http://127.0.0.1:18080/console-live.html
 *   UNICORE_API_BASE     默认 http://127.0.0.1:18000
 *   UNICORE_ADMIN_TOKEN  默认 unicore-demo-admin-token
 *   UNICORE_SEED_FILE    默认 .tmp/console_seed.json（需要 desktop_session / desktop_instance / desktop_url）
 *   UNICORE_CHROME       默认自动探测 Chrome / Edge
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const CONSOLE_URL = process.env.UNICORE_CONSOLE_URL || 'http://127.0.0.1:18080/console-live.html';
const API = (process.env.UNICORE_API_BASE || 'http://127.0.0.1:18000').replace(/\/$/, '');
const TOKEN = process.env.UNICORE_ADMIN_TOKEN || 'unicore-demo-admin-token';
const SEED_FILE = process.env.UNICORE_SEED_FILE || '.tmp/console_seed.json';
const DEBUG_PORT = 9333;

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
const baseUrl = `${CONSOLE_URL}?token=${encodeURIComponent(TOKEN)}&api=${encodeURIComponent(API)}`;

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
  if (r.exceptionDetails) throw new Error('JS 异常：' + JSON.stringify(r.exceptionDetails).slice(0, 300));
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

async function api(pathname) {
  const r = await fetch(API + pathname, { headers: { 'X-UniCore-Admin-Token': TOKEN } });
  return r.json();
}

try {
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

  // ---------- 1. 总览 ----------
  try {
    await waitFor(`document.querySelectorAll('.uc-nav').length >= 7 && document.querySelectorAll('.live-card').length === 4`, 20000, '总览渲染');
  } catch (e) {
    console.log('  DEBUG url=' + (await evalJs(`location.href`)));
    console.log('  DEBUG title=' + (await evalJs(`document.title`)));
    console.log('  DEBUG body=' + String(await evalJs(`document.body ? document.body.innerText.slice(0, 240) : 'no body'`)).replace(/\n/g, ' / '));
    console.log('  DEBUG errors=' + errors.slice(0, 3).join(' | '));
    throw e;
  }
  check('总览：4 个指标卡', true);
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
    return { inst: tr.dataset.instance, sess: tr.dataset.session, text: tr.textContent.replace(/\\s+/g, ' ').trim() };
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

  // ---------- 3. 详情 / 日志 / 无头提示 ----------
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

  // ---------- 4. 释放会话（删除确认） ----------
  await evalJs(`document.querySelector('[data-detail-tab="info"]').click()`);
  await waitFor(`document.querySelector('[data-act="delete"]')`, 5000, '释放按钮');
  await evalJs(`document.querySelector('[data-act="delete"]').click()`);
  await waitFor(`!document.getElementById('del-modal').hidden`, 5000, '删除确认弹窗');
  await evalJs(`(() => { const i = document.getElementById('del-input'); i.value = 'wrong-name'; i.dispatchEvent(new Event('input')); })()`);
  const disabledWrong = await evalJs(`document.getElementById('del-ok').disabled`);
  check('释放：输入不匹配时按钮禁用', disabledWrong === true, '');
  await evalJs(`(() => { const i = document.getElementById('del-input'); i.value = ${JSON.stringify(row.inst)}; i.dispatchEvent(new Event('input')); })()`);
  const enabledRight = await evalJs(`document.getElementById('del-ok').disabled === false`);
  check('释放：输入实例号后按钮可用', enabledRight, '');
  await evalJs(`document.getElementById('del-ok').click()`);
  await waitFor(`document.getElementById('del-modal').hidden`, 10000, '释放完成');
  await waitFor(`document.querySelectorAll('tr[data-instance]').length === ${afterCount - 1}`, 10000, '列表刷新');
  const after = await api('/api/admin/v1/runtime/sessions/' + row.sess);
  check('释放：会话 CLOSED 且实例清空', after.status === 'closed' && after.instances.length === 0, `${after.status}/${after.instances.length}`);

  // ---------- 5. 桌面入口（真实桌面会话） ----------
  if (seed.desktop_session && seed.desktop_instance) {
    await send('Page.navigate', { url: `${baseUrl}&view=detail&session=${encodeURIComponent(seed.desktop_session)}&instance=${encodeURIComponent(seed.desktop_instance)}` });
    await waitFor(`document.querySelectorAll('.uc-tab').length === 3 && document.querySelector('.uc-head h1')`, 15000, '桌面实例详情');
    await waitFor(`document.querySelector('.uc-head h1').textContent.includes('${seed.desktop_instance}')`, 10000, '桌面实例标题');
    await evalJs(`document.querySelector('[data-detail-tab="desktop"]').click()`);
    await waitFor(`document.querySelector('[data-act="access"]')`, 5000, '获取入口按钮');
    await evalJs(`document.querySelector('[data-act="access"]').click()`);
    try {
      await waitFor(`(document.querySelector('.live-url') || {}).textContent && document.querySelector('.live-url').textContent.includes('/runtime/')`, 10000, '桌面 URL 回显');
    } catch (e) {
      console.log('  DEBUG panel=' + String(await evalJs(`(document.querySelector('.uc-body') || document.body).innerText`)).replace(/\n/g, ' / ').slice(0, 500));
      console.log('  DEBUG errors=' + errors.slice(0, 3).join(' | '));
      throw e;
    }
    const liveUrl = await evalJs(`document.querySelector('.live-url').textContent.trim()`);
    check('桌面：拿到票据入口地址', liveUrl.startsWith('http') && liveUrl.includes('/runtime/'), liveUrl.slice(0, 72) + '…');
    await sleep(1200);
    const targets = await (await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/list`)).json();
    check('桌面：新窗口打开 Agent VNC 入口', targets.some((t) => (t.url || '').includes(':18100/runtime/')), targets.map((t) => t.url).find((u) => u && u.includes('/runtime/'))?.slice(0, 64) || '');
  } else {
    console.log('  SKIP 桌面入口（缺少 .tmp/console_seed.json）');
  }

  // ---------- 6. 控制台报错 ----------
  check('浏览器无 JS 异常 / console error', errors.length === 0, errors.slice(0, 2).join(' | '));
} catch (err) {
  fail++;
  console.log('  FAIL 脚本异常：' + (err && err.message ? err.message : err));
} finally {
  try { if (ws) ws.close(); } catch { /* ignore */ }
  try { chrome.kill(); } catch { /* ignore */ }
  console.log(`\n===== CONSOLE E2E: PASS ${ok} / FAIL ${fail} =====`);
  process.exit(fail === 0 ? 0 : 1);
}
