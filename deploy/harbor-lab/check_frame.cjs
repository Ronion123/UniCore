// Pipe one signed /access URL via stdin. Never pass a ticket on the command line.
const fs = require('node:fs');
const tls = require('node:tls');
const crypto = require('node:crypto');
const { chromium } = require('@playwright/test');
const host = '192.168.22.244';
const origin = 'https://' + host + ':18445';

async function check(link) {
  if (!link.startsWith('https://' + host + ':18444/runtime/')) throw Error('Unexpected gateway');
  const pin = await new Promise((resolve, reject) => {
    const s = tls.connect({ host, port: 18444, ca: fs.readFileSync(process.env.CA_FILE) }, () => {
      const pub = s.getPeerX509Certificate().publicKey.export({ format: 'der', type: 'spki' });
      resolve(crypto.createHash('sha256').update(pub).digest('base64'));
      s.end();
    });
    s.on('error', reject);
  });
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_BIN, headless: true,
    args: ['--ignore-certificate-errors-spki-list=' + pin, '--no-proxy-server']
  });
  try {
    const page = await browser.newPage();
    const web = link.includes('/web/');
    let bytes = 0, sockets = 0, errors = [];
    page.on('websocket', ws => {
      sockets++;
      ws.on('framereceived', e => { bytes += e.payload.length; });
    });
    page.on('response', r => {
      if (r.status() >= 400) errors.push(r.status());
    });
    const reasons = new Set();
    let count = 0;
    page.on('requestfailed', r => reasons.add((r.failure()?.errorText || '').split(' ')[0]));
    page.on('console', msg => {
      if (msg.type() === 'error') reasons.add(msg.text().replace(/https?:\S+|wss?:\S+|\/runtime\/\S+/g, '[uri]').slice(0,80));
    });
    page.on('response', () => count++);
    // A real TLS response supplies Chromium's private-network address space.
    // A mocked top-level navigation would be treated as a public Internet page.
    await page.goto(origin + '/fixture', {waitUntil: 'domcontentloaded'});
    errors.length = 0;
    reasons.clear();
    await page.setContent('<iframe width="1100" height="690" referrerpolicy="no-referrer" src="' +
      link.replaceAll('&', '&amp;').replaceAll('"', '&quot;') + '"></iframe>', {waitUntil: 'domcontentloaded'});
    const frame = page.frameLocator('iframe');
    try {
      await frame.locator(web ? '.monaco-workbench:visible' : 'canvas:visible').first()
        .waitFor({timeout: 25000});
      for (let i = 0; i < 50 && bytes <= 500; i++) await page.waitForTimeout(200);
      if (bytes <= 500) throw Error('WebSocket');
      console.log('PASS', web ? 'IDE' : 'VNC', 'iframe, sockets', sockets, 'bytes', bytes);
    } catch {
      console.error('FAIL iframe, sockets', sockets, 'bytes', bytes, 'HTTP', errors.slice(0,8), count, [...reasons].slice(0,3).join(' '));
      process.exitCode = 1;
    }
  } finally {
    await browser.close();
  }
}
const input = require('node:readline').createInterface({ input: process.stdin, terminal: false });
if (process.stdin.isTTY) process.stdin.setRawMode(true);
input.once('line', value => {
  input.close();
  process.stdin.pause();
  check(value.trim()).catch(e => { console.error('Failed:', e.name, e.code || ''); process.exitCode = 1; });
});
console.log('READY');

