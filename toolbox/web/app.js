'use strict'
// 页面只用 textContent 写入数据，聊天内容不会被当成网页代码执行。
const $ = s => document.querySelector(s)
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag)
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v)
    else if (k === 'style') Object.assign(el.style, v)
    else el.setAttribute(k, v === true ? '' : v)
  }
  el.append(...kids.flat().filter(k => k != null && k !== false))
  return el
}
const api = async path => {
  const r = await fetch('/api/' + path), d = await r.json().catch(() => ({}))
  if (!r.ok) throw Error(d.error || '读取失败')
  return d
}
const num = n => n >= 1e8 ? (n / 1e8).toFixed(2) + ' 亿' : n >= 1e4 ? (n / 1e4).toFixed(n >= 1e6 ? 0 : 1) + ' 万' : String(n)
const pct = (a, b) => b ? Math.round(a / b * 100) + '%' : '0%'
const ago = t => { const m = (Date.now() / 1000 - t) / 60; return m < 60 ? Math.max(1, m | 0) + ' 分钟前' : m < 1440 ? (m / 60 | 0) + ' 小时前' : m < 43200 ? (m / 1440 | 0) + ' 天前' : new Date(t * 1000).toLocaleDateString('zh-CN') }
// 软件窗口里可能不让用新的剪贴板接口，换老办法再试一次
async function copyText(text) {
  try { return await navigator.clipboard.writeText(text) } catch {}
  const t = h('textarea', { readonly: true, style: { position: 'fixed', opacity: '0' } }); t.value = text; document.body.append(t); t.select()
  const ok = document.execCommand('copy'); t.remove()
  if (!ok) throw Error('复制失败')
}
let toastTimer
function toast(text) { const t = $('#toast'); t.textContent = text; t.className = 'on'; clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = '', 2600) }
const hero = (title, text, img) => h('header', { class: img === 'desk' ? 'hero' : 'hero slim' }, h('div', {}, h('h1', {}, title), h('p', {}, text)), img && h('img', { src: `/img/${img}.png`, alt: '' }))
// 应用图标：id 是 codex 或 antigravity
const appIcon = id => h('img', { class: 'app-icon', src: `/img/app-${id}.png`, alt: '' })
const seg = (options, value, pick) => h('div', { class: 'seg' }, options.map(([v, label]) => h('button', { type: 'button', 'aria-pressed': String(v === value), onclick: () => pick(v) }, label)))

const quotaMeter = l => h('div', { class: 'meter' + (l.used >= 100 ? ' full' : l.used >= 80 ? ' high' : '') },
  h('div', { class: 'row between' }, h('span', {}, l.label + '额度'), h('b', {}, l.used > 0 && l.used < 1 ? '不到 1%' : Math.round(l.used) + '%')),
  h('div', { class: 'bar', role: 'img', 'aria-label': `${l.label}额度已用 ${Math.round(l.used)}%` + (l.elapsed == null ? '' : `，时间过了 ${Math.round(l.elapsed)}%`), title: l.elapsed == null ? null : `竖线是时间走到的位置：这 ${l.label}已经过了 ${Math.round(l.elapsed)}%` },
    h('i', { style: { width: Math.min(100, l.used) + '%' } }), l.elapsed == null ? '' : h('u', { style: { left: l.elapsed + '%' } })),
  h('p', { class: 'muted' }, l.expired ? '已重置，等待新记录' : l.resets ? l.resets + ' 重置' : '还没开始计时'),
  l.hint ? h('p', { class: l.soon ? 'soon' : 'muted' }, l.hint) : '')
function meters(a) {
  if (!a.limits) return h('p', { class: 'muted' }, '还没有额度记录，用一次 Codex 后会出现。')
  return h('div', { class: 'meters' }, a.limits.map(quotaMeter))
}

// ---------- 首页：两个应用放在一起 ----------
function quotaState(limits) {
  const top = l => Math.max(...l.map(x => x.used))
  const full = limits.filter(l => top(l) >= 100).length
  return !limits.length ? ['没有额度记录', ''] : full === limits.length ? ['额度已用完', 'bad'] : full ? ['部分额度已用完', 'warn'] : limits.some(l => top(l) >= 80) ? ['额度快用完了', 'warn'] : limits.flat().some(x => x.soon) ? ['用得有点快', 'warn'] : ['额度可用', 'ok']
}
// 用量和额度分开读，一个慢或出错时不影响另一个
function appCard(app, { today, account, status, limits, show, from }) {
  const head = h('div', { class: 'row between' }), use = h('div', { class: 'today dark' }), quota = h('div', { class: 'quota-box', role: 'status' }), codex = app === APPS.codex
  const tag = ([text, kind]) => h('span', { class: 'state ' + kind }, text)
  const top = (email, plan, state) => head.replaceChildren(h('div', { class: 'grow' }, h('h2', { class: 'app-name' }, appIcon(codex ? 'codex' : 'antigravity'), app.name), h('p', { class: 'muted clip' }, email + (plan ? '，' + planName(plan) : ''))), state ? tag(state) : '')
  async function usage() {
    if (!use.childNodes.length) use.replaceChildren(h('p', { class: 'muted' }, '正在统计今日用量…'))
    try {
      const [u, s] = await Promise.all([today(), api('speed').then(d => d.apps.find(a => APPS[a.app] === app), () => null)])
      const small = (k, v) => h('div', {}, h('span', { class: 'muted' }, k), h('b', {}, v))
      use.replaceChildren(h('div', { class: 'today-top' }, h('div', {}, h('span', { class: 'muted' }, '今日用量'), h('b', { class: 'big' }, num(u.input + u.output))),
        u.requests && s ? h('div', { class: 'today-side' }, small('输出速度', pace(s)), small('首字时间', about(s.app, secs(s.wait)))) : ''),
        h('p', { class: 'muted' }, u.requests ? `调用 ${u.requests} 次，输入 ${num(u.input)}（其中缓存 ${num(u.cached)}），输出 ${num(u.output)}` : '今天还没有用过'),
        u.failed ? h('p', { class: 'error' }, `有 ${u.failed} 个会话没读出来，实际用量可能更多`) : '')
    } catch (e) { use.replaceChildren(h('p', { class: 'error' }, '没有统计到今日用量：' + e.message)) }
  }
  async function load(fresh) {
    top('正在读取账号…'); quota.replaceChildren(h('p', { class: 'muted' }, '正在查询额度…'))
    try {
      const a = await account(fresh)
      if (!a.signedIn) { top('没有登录', '', ['未登录', 'warn']); quota.replaceChildren(h('p', { class: 'muted' }, '登录后可以看到额度。')) }
      else { top(a.email, a.plan, quotaState(limits(a))); quota.replaceChildren(...[show(a)].flat(), h('p', { class: 'muted foot' }, from(a))) }
    } catch (e) { top('账号状态异常', '', ['没有查到额度', 'bad']); quota.replaceChildren(h('p', { class: 'error' }, e.message)) }
    // 查额度时会短暂启动 agy，所以查完再看哪些程序在运行
    const open = await api(status).then(s => s.running.length ? `正在运行：${s.running.join('、')}` : app.opens + ' 没有打开', () => '没能检查是否在运行')
    quota.append(h('p', { class: 'muted foot' }, open))
  }
  const box = h('section', { class: 'panel app-card' }, head, use, quota, h('div', { class: 'row links' }, [['home', '总览'], ['accounts', '账号'], ['sessions', '会话']].map(([k, t]) => h('a', { class: 'link', href: app.hash + k }, t))))
  box.load = fresh => Promise.all([usage(), load(fresh)])
  live(box, 10, usage)
  return box
}
// 页面开着并且看得见时，每隔几秒重做一次；离开页面就停
function live(el, every, fn) {
  let started = false
  const timer = setInterval(() => { if (el.isConnected) started = true; else if (started) return clearInterval(timer); if (started && !document.hidden) fn() }, every * 1000)
}
const secs = s => s == null ? '—' : (s < 10 ? s.toFixed(1) : Math.round(s)) + ' 秒'
const about = (app, text) => (app === 'codex' && text !== '—' ? '≈ ' : '') + text
const pace = x => x.speed == null ? '—' : about(x.app, Math.round(x.speed) + ' token/秒')

async function speed() {
  let days = 1, tab = 'recent', data, error = ''
  const box = h('div', { class: 'stack' })
  const name = id => APPS[id].name, named = id => h('span', { class: 'app-name' }, appIcon(id), name(id)), clock = t => new Date(t * 1000).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
  const table = (heads, rows) => h('div', { class: 'scroll' }, h('table', { class: 'speeds' }, h('thead', {}, h('tr', {}, heads.map(x => h('th', { scope: 'col' }, x)))), h('tbody', {}, rows.map(r => h('tr', {}, r.map(c => h('td', {}, c)))))))
  function draw() {
    const focus = document.activeElement?.closest?.('.seg') && box.contains(document.activeElement) ? document.activeElement.textContent : null, left = box.querySelector('.scroll')?.scrollLeft || 0
    box.replaceChildren(
      h('div', { class: 'row between' }, seg([[1, '今天'], [7, '近 7 天']], days, async v => { days = v; await load() }), h('span', { class: error ? 'error' : 'muted' }, error || `每 5 秒自动更新，刚更新于 ${data.now}`)),
      h('div', { class: 'two' }, data.apps.map(a => h('section', { class: 'panel dark' }, h('div', { class: 'row between' }, h('h2', { class: 'app-name' }, appIcon(a.app), name(a.app)), h('span', { class: 'muted' }, a.last ? '最近一次 ' + ago(a.last) : '')),
        a.requests ? [h('div', { class: 'pace' }, h('div', {}, h('span', {}, '输出速度'), h('b', {}, pace(a))), h('div', {}, h('span', {}, '首字时间'), h('b', {}, about(a.app, secs(a.wait))))),
          h('p', { class: 'muted' }, `调用 ${a.requests} 次，${num(a.input + a.output)} token，缓存命中 ${pct(a.cached, a.input)}。` + (a.samples ? `速度按其中 ${a.samples} 次较长的回复计算。` : '回复都太短，暂时算不出速度。'))]
          : h('p', { class: 'muted', style: { marginTop: '14px' } }, days === 1 ? '今天还没有用过。' : '这段时间没有用过。')))),
      h('section', { class: 'panel' }, seg([['recent', '最近的调用'], ['models', '按模型']], tab, v => { tab = v; draw() }),
        !data.recent.length ? h('p', { class: 'muted', style: { marginTop: '14px' } }, '这段时间没有记录。')
          : tab === 'recent' ? table(['模型', '应用', '时间', '输出速度', '首字时间', '输出 token'], data.recent.map(c => [plain(c.model) + (c.window ? `（${c.window}）` : ''), named(c.app), clock(c.at), pace(c), about(c.app, secs(c.wait)), num(c.output)]))
            : table(['模型', '应用', '调用', '输出速度', '首字时间', '缓存命中', 'Token'], data.models.map(m => [plain(m.model), named(m.app), m.requests, pace(m), about(m.app, secs(m.wait)), pct(m.cached, m.input), num(m.input + m.output)]))),
      data.failed ? h('p', { class: 'error' }, `有 ${data.failed} 个会话没读出来，数字可能不完整`) : '',
      h('p', { class: 'muted' }, '首字时间：从发出请求到开始输出，取中位数。输出速度：不含等首字的时间，太短的回复不算。每次回复结束后才有记录，所以不会边输出边跳数字。Codex 没有直接记录这两个时间，是按日志推算的，所以带“≈”。'))
    if (focus) [...box.querySelectorAll('.seg button')].find(b => b.textContent === focus)?.focus()
    if (left && box.querySelector('.scroll')) box.querySelector('.scroll').scrollLeft = left
  }
  async function load() {
    const want = days
    try { const d = await api('speed?days=' + want); if (want !== days) return; data = d; error = '' } catch (e) { if (!data) throw e; error = '暂时没有更新：' + e.message }
    draw()
  }
  await load(); live(box, 5, load)
  return [hero('速度', '看模型反应快不快、输出快不快。', 'speed'), box]
}
async function overview() {
  const hour = new Date().getHours()
  const cards = [
    appCard(APPS.codex, { today: async () => { const u = await api('usage?days=1'); return { ...u.total, failed: u.failed } }, account: () => Promise.all([api('account'), api('window').catch(() => null)]).then(([a, w]) => ({ ...a, second: w?.account ? w : null })), status: 'account-status',
      limits: a => [a.limits, a.second?.limits].filter(l => l?.length),
      show: a => {
        const one = (name, x) => h('div', { class: 'quota-group' }, h('h3', {}, name), x.limits ? x.limits.map(quotaMeter) : h('p', { class: 'muted' }, '还没有额度记录'))
        return a.second ? h('div', { class: 'meters' }, one('主窗口', a), one(a.second.name, a.second)) : a.limits ? one('Codex 额度', a) : meters(a)
      }, from: a => a.limitsAt ? `额度更新于 ${a.limitsAt}，用一次 Codex 会再更新` : '' }),
    appCard(APPS.antigravity, { today: () => api('antigravity/today'), account: fresh => api('antigravity/account' + (fresh ? '?fresh=1' : '')), status: 'antigravity/account-status',
      limits: a => a.groups.map(g => g.limits), show: agQuota, from: a => `额度在 ${a.at} 向 Antigravity 查询` })]
  const again = h('button', { class: 'btn', onclick: () => load(true) }, '刷新')
  const load = async fresh => { again.disabled = true; await Promise.all(cards.map(c => c.load(fresh))); again.disabled = false }
  load()
  return [hero(hour < 6 ? '夜深了' : hour < 12 ? '早上好' : hour < 18 ? '下午好' : '晚上好', '两个账号的状态、额度和今日用量。', 'desk'),
    h('div', { class: 'stack' }, h('div', { class: 'two' }, cards), h('div', { class: 'row between' }, h('p', { class: 'muted' }, '今日用量只算这台电脑，单位是 token。今天换过账号的话，换号前后会算在一起。'), again))]
}

// ---------- 总览 ----------
async function home() {
  const [a, u, s, t] = await Promise.all([api('account'), api('usage?days=7'), api('sessions'), api('tools')])
  const hour = new Date().getHours(), all = s.flatMap(g => g.sessions.map(x => ({ ...x, project: g.project }))).sort((x, y) => y.updated - x.updated)
  const on = [...t.mcp, ...t.skills].filter(x => x.enabled).length
  return [hero(hour < 6 ? '夜深了' : hour < 12 ? '早上好' : hour < 18 ? '下午好' : '晚上好', '账号、会话、工具和用量，都在这里。', 'desk'),
    h('div', { class: 'stack' },
      h('div', { class: 'stats' }, [['近 7 天用量', num(u.total.input + u.total.output)], ['会话', all.length], ['项目', s.length], ['已启用的 MCP 和 Skills', on]].map(([k, v]) => h('div', {}, h('span', {}, k), h('b', {}, String(v))))),
      h('div', { class: 'two' },
        h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', {}, '最近的会话'), h('a', { class: 'link', href: '#sessions' }, '查看全部')),
          h('ul', { class: 'list' }, all.slice(0, 5).map(x => h('li', {}, h('div', { class: 'grow' }, h('a', { class: 'clip', style: { display: 'block', color: 'var(--ink)' }, href: '#sessions/' + x.id }, x.title), h('span', { class: 'muted' }, `${x.project}，${ago(x.updated)}`)))))),
        h('section', { class: 'panel fill quota' }, h('div', { class: 'row between' }, h('h2', {}, '当前额度'), h('a', { class: 'link', href: '#accounts' }, '管理账号')),
          meters(a), a.limitsAt && h('p', { class: 'muted', style: { marginTop: '16px' } }, `来自 ${a.limitsAt} 的 Codex 记录`), h('img', { class: 'nap', src: '/img/cat.png', alt: '' }))))]
}

// ---------- 账号 ----------
const post = async (path, data = {}) => {
  const r = await fetch('/api/' + path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Toolbox': '1' }, body: JSON.stringify(data) })
  const d = await r.json().catch(() => ({}))
  if (!r.ok) throw Error(d.error || '操作失败')
  return d
}
// 打开弹窗，并在它打开期间每 1.5 秒看一次状态
function watchDialog(nodes, tick, app) {
  const d = $('#dialog'); let live = true
  d.replaceChildren(...nodes); if (!d.open) d.showModal()
  const loop = async () => { if (!live) return; try { await tick(await api(app.api + 'account-status')) } catch (e) { if (live) await tick(null, e) } if (live) setTimeout(loop, 1500) }
  d.addEventListener('close', () => { live = false }, { once: true }); loop()
  return () => { live = false }
}
const planName = p => p ? p[0].toUpperCase() + p.slice(1) : ''
const closeBtn = (text = '取消') => h('button', { class: 'btn', onclick: () => $('#dialog').close() }, text)

function switchDialog(a, undo, app = APPS.codex) {
  const gap = ' '
  const note = h('p', { class: 'muted', role: 'status' }, '正在检查…'), go = h('button', { class: 'btn main', disabled: true }, '切换'), cancel = closeBtn(), foot = h('div', { class: 'row' }, go, cancel)
  let busy = false
  const stop = watchDialog([h('img', { src: '/img/accounts.png', alt: '' }), h('h2', {}, (undo ? '退回到 ' : '切换到 ') + a.email),
    h('p', { class: 'muted', style: { margin: '8px 0 16px' } }, `会自动退出${gap}${app.opens}，备份并换上新账号，再重新打开。聊天记录、配置和工具都不会动，出错会退回原来的账号。`), note, foot], (s, err) => {
    if (busy) { if (s?.step) note.textContent = s.step; return }
    const open = s?.running.includes(app.opens), others = s ? s.running.filter(n => n !== app.opens) : []
    go.disabled = !s || others.length > 0; go.textContent = open ? '退出并切换' : '切换'
    note.textContent = err ? err.message : others.length ? `请先关闭：${others.join('、')}。${app.quit}关闭后这里会自动更新。` : (open ? `${app.opens}${gap}正在运行。${app.warn}` : '可以切换了。') + (s.windows?.length ? `${s.windows.join('、')} 不受影响，会继续运行。` : '')
  }, app)
  go.addEventListener('click', async () => {
    busy = true; go.disabled = cancel.disabled = true; note.className = 'muted'; note.textContent = '正在检查账号…'
    try {
      const r = await post(app.api + 'accounts/' + (undo ? 'undo' : 'switch'), { id: a.id }); stop()
      note.textContent = (r.opened ? `已经换好，${app.opens}${gap}正在打开。` : `已经换好，但${gap}${app.opens}${gap}没有自动打开，请手动打开。`) + '可以接着原来的会话聊；如果提示重新登录，可以退回上一个账号。'
      foot.replaceChildren(closeBtn('完成')); route()
    } catch (e) { stop(); note.className = 'error'; note.textContent = e.message; foot.replaceChildren(h('button', { class: 'btn main', onclick: () => switchDialog(a, undo, app) }, '再试一次'), closeBtn('关闭')) }
  })
}
function noticeDialog(title, text) {
  const d = $('#dialog')
  d.replaceChildren(h('h2', {}, title), h('p', { style: { margin: '10px 0 20px' } }, text), h('div', { class: 'row' }, text.includes('“网络”页') && h('button', { class: 'btn main', onclick: () => { d.close(); location.hash = 'network' } }, '去网络页'), closeBtn('关闭')))
  if (!d.open) d.showModal()
}
async function loginDialog(app = APPS.codex, win = null) {
  toast('正在准备登录…')
  try { await post(win ? 'windows/login' : app.api + 'accounts/login') } catch (e) { return noticeDialog('现在不能添加账号', e.message) }
  const note = h('p', { role: 'status' }, '正在打开浏览器…'), link = h('p', { class: 'muted' }), cancel = h('button', { class: 'btn', onclick: () => post(app.api + 'accounts/login-cancel').catch(e => toast(e.message)) }, '取消登录')
  const stop = watchDialog([h('img', { src: '/img/desk.png', alt: '' }), h('h2', {}, win ? `登录${win.name}` : '登录要添加的账号'), h('p', { class: 'muted', style: { margin: '6px 0 16px' } }, '请在浏览器里自己完成登录。' + (win ? '选一个和主窗口不同的账号。主窗口不受影响。' : '现在用的账号不受影响。') + app.relogin), note, link, h('div', { class: 'row', style: { marginTop: '20px' } }, cancel)], (s, err) => {
    if (err) return void (note.textContent = err.message)
    const l = s.login
    if (l.status === 'waiting') { note.textContent = '等待你在浏览器里完成登录…'; if (l.url && !link.children.length) link.append('浏览器没有打开？', h('a', { class: 'link', href: l.url, target: '_blank', rel: 'noreferrer noopener' }, '点这里打开登录页')); return }
    stop(); link.replaceChildren(); note.textContent = l.message; note.className = l.status === 'failed' ? 'error' : ''; cancel.replaceWith(closeBtn('完成')); if (l.status === 'done') route()
  }, app)
}
function removeDialog(a, app = APPS.codex) {
  const d = $('#dialog'), note = h('p', { class: 'error', role: 'status' })
  d.replaceChildren(h('h2', {}, `移除 ${a.email}？`), h('p', { class: 'muted', style: { margin: '10px 0 20px' } }, '会删除保存在本机的登录信息和它的备份，不能恢复。以后想用，需要重新登录。'), note,
    h('div', { class: 'row' }, h('button', { class: 'btn main', onclick: async () => { try { await post(app.api + 'accounts/remove', { id: a.id }); d.close(); toast('已移除'); route() } catch (e) { note.textContent = e.message } } }, '移除'), closeBtn()))
  d.showModal()
}
// ---------- 另开的窗口 ----------
function askDialog(title, lines, action, go) {
  const d = $('#dialog'), note = h('p', { class: 'error', role: 'status' }), no = closeBtn(), yes = h('button', { class: 'btn main', onclick: async () => {
    yes.disabled = no.disabled = true; note.className = 'muted'; note.textContent = '请稍等…'
    try { await go(); d.close(); route() } catch (e) { note.className = 'error'; note.textContent = e.message; yes.disabled = no.disabled = false }
  } }, action)
  d.replaceChildren(h('h2', {}, title), h('div', { class: 'stack', style: { gap: '8px', margin: '10px 0 16px' } }, lines.map(t => h('p', { class: 'muted' }, t))), note, h('div', { class: 'row', style: { marginTop: '14px' } }, yes, no))
  if (!d.open) d.showModal()
}
// 同一份登录只放在一个地方，所以是挪过去，不是复制
function pickDialog(w, saved) {
  const ok = saved.filter(x => !x.broken), d = $('#dialog'), note = h('p', { class: 'error', role: 'status' })
  if (!ok.length) return loginDialog(APPS.codex, w)
  const pick = async x => {
    d.querySelectorAll('button').forEach(b => b.disabled = true)
    try { await post('windows/use', { id: x.id }); d.close(); toast(`${w.name} 改用 ${x.email}`); route() } catch (e) { note.textContent = e.message; d.querySelectorAll('button').forEach(b => b.disabled = false) }
  }
  d.replaceChildren(h('h2', {}, `${w.name} 用哪个账号？`), h('p', { class: 'muted', style: { margin: '10px 0 6px' } }, '不用重新登录。选中的账号会挪给窗口 2 用，这期间主窗口不能切换到它；换掉或删除窗口 2 后，它会回到“其他账号”。'),
    h('ul', { class: 'list' }, ok.map(x => h('li', {}, h('div', { class: 'grow' }, h('h3', {}, x.email)), x.plan && h('span', { class: 'tag' }, planName(x.plan)), h('button', { class: 'btn main', 'aria-label': '用 ' + x.email, onclick: () => pick(x) }, '用这个')))), note,
    h('div', { class: 'row', style: { marginTop: '14px' } }, h('button', { class: 'btn', onclick: () => loginDialog(APPS.codex, w) }, '登录新账号'), closeBtn()))
  if (!d.open) d.showModal()
}
function windowsPanel(d, quota) {
  const w = d.window, on = names => h('span', { class: 'tag' + (names.length ? ' ok' : '') }, names.length ? '✓ 开着' : '没有打开')
  const act = (e, path, text, done) => { const b = e.currentTarget; b.disabled = true; b.textContent = text; post(path).then(() => { toast(done); setTimeout(route, path === 'accounts/open' ? 2500 : 0) }, x => { noticeDialog('没有完成', x.message); route() }) }
  const make = () => askDialog('新建窗口 2', ['会建一个独立的文件夹 ~/.codex-2。登录和聊天记录都和主窗口分开，主窗口不会改动。', '提示词和技能两边共用；设置和 MCP 开关现在复制一份，之后各改各的。', '同时开两个 Codex 比较占内存。用多个账号绕开额度限制，可能违反服务条款。'], '新建', () => post('windows/create'))
  if (!w) return h('section', { class: 'panel row between' }, h('div', { class: 'grow' }, h('h2', {}, '窗口'), h('p', { class: 'muted' }, '再开一个 Codex，用另一个账号，两边可以同时跑任务。')), h('button', { class: 'btn', onclick: make }, '新建窗口 2'))
  const apart = [w.ownPrompt && '提示词', w.ownSkills && '技能'].filter(Boolean), both = ['提示词', '技能'].filter(x => !apart.includes(x))
  const open = w.running.includes('ChatGPT'), a = w.account, busy = w.running.length > 0
  const stop = () => askDialog(`关闭${w.name}？`, ['正在执行的任务会中断，请先等它做完。主窗口不受影响。'], '关闭', () => post('windows/close'))
  const drop = () => askDialog(`删除${w.name}？`, ['它的聊天记录和设置会放进废纸篓，还能找回来。账号会回到“其他账号”，不用重新登录。', '删除后，会话页和用量统计里不再有它的记录。主窗口、提示词和技能都不受影响。'], '删除', () => post('windows/remove'))
  return h('section', { class: 'panel' }, h('h2', {}, '窗口'),
    h('ul', { class: 'list', style: { marginTop: '10px' } },
      h('li', {}, h('div', { class: 'grow' }, h('h3', {}, '主窗口'), h('span', { class: 'muted' }, d.current.signedIn ? d.current.email : '还没有登录')), on(d.running.filter(n => n === 'ChatGPT')),
        !d.running.includes('ChatGPT') && h('button', { class: 'btn', onclick: e => act(e, 'accounts/open', '正在打开…', '正在打开主窗口') }, '打开')),
      h('li', {}, h('div', { class: 'grow' }, h('h3', {}, w.name), h('span', { class: w.error ? 'error' : 'muted' }, w.error || (a ? `${a.email}，${quota(w)}` : '还没有账号，先选一个'))), a?.plan && h('span', { class: 'tag' }, planName(a.plan)), on(w.running),
        !busy && h('button', { class: 'link', onclick: drop }, '删除'), !busy && (a || w.error) && h('button', { class: 'link', onclick: () => pickDialog(w, d.saved) }, '换账号'),
        open ? h('button', { class: 'btn', onclick: stop }, '关闭') : busy ? '' : a ? h('button', { class: 'btn main', onclick: e => act(e, 'windows/open', '正在打开…', w.name + ' 已打开') }, '打开') : !w.error && h('button', { class: 'btn main', onclick: () => pickDialog(w, d.saved) }, '选账号'))),
    busy && !open ? h('p', { class: 'muted' }, `有终端正在用${w.name}的账号，关掉后才能打开、换账号或删除。`) : '',
    h('p', { class: 'muted' }, (both.length ? both.join('和') + '两边共用，' : '') + [...apart, '设置'].join('、') + '各改各的。工具页的开关只管主窗口。不要让两边同时改同一个项目。'))
}
async function accounts() {
  const d = await api('accounts'), a = d.current, prev = d.saved.find(x => x.id === d.previous)
  const quota = x => x.limits ? x.limits.map(l => `${l.label}额度${l.expired ? '已重置' : `已用 ${Math.round(l.used)}%`}`).join('，') + x.limits.filter(l => l.soon).map(l => `，${l.label}额度${l.hint}`).join('') + `（${x.limitsAt} 的记录）` : '还没有额度记录'
  return [hero('账号', '换号只换登录信息，聊天记录留在原处。', 'accounts'),
    h('div', { class: 'stack' },
      a.signedIn ? h('section', { class: 'panel fill' }, h('div', { class: 'row between' }, h('div', {}, h('h2', {}, a.email || '当前账号'), h('p', { class: 'muted' }, a.mode)),
        h('div', { class: 'row' }, a.plan && h('span', { class: 'tag' }, planName(a.plan)), h('span', { class: 'tag ok' }, '✓ 正在使用'))), meters(a), a.limitsAt && h('p', { class: 'muted', style: { marginTop: '16px' } }, `额度来自 ${a.limitsAt} 的 Codex 记录。竖线是时间走到的位置，颜色超过它，说明额度用得比时间快。`),
        prev && h('p', { style: { marginTop: '16px' } }, h('button', { class: 'btn', onclick: () => switchDialog(prev, true) }, '退回上一个账号')))
        : h('section', { class: 'panel' }, h('h2', {}, '还没有登录 Codex')),
      h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', {}, '其他账号'), h('button', { class: 'btn' + (d.saved.length ? '' : ' main'), onclick: () => loginDialog() }, '添加账号')),
        d.saved.length ? h('ul', { class: 'list', style: { marginTop: '10px' } }, d.saved.map(x => h('li', {}, h('div', { class: 'grow' }, h('h3', {}, x.email), h('span', { class: 'muted' }, x.broken ? '请移除后重新添加' : quota(x))), x.id === d.window?.account?.id && h('span', { class: 'tag' }, d.window.name + ' 在用'), x.plan && h('span', { class: 'tag' }, planName(x.plan)),
          h('button', { class: 'link', onclick: () => removeDialog(x) }, '移除'), !x.broken && h('button', { class: 'btn main', onclick: () => switchDialog(x) }, '切换'))))
          : h('p', { class: 'muted', style: { marginTop: '10px' } }, d.window?.account ? `${d.window.account.email} 正在给窗口 2 用。再添加一个账号，就能在这里切换。` : '再添加一个账号，就能在这里切换。')),
      windowsPanel(d, quota),
      d.network.gate ? h('p', { class: 'muted' }, `网络把关已开启：换号前会检查出口是不是 ${d.network.saved}。`) : '',
      d.managers.length ? h('p', { class: 'muted' }, `${d.managers.join('、')} 也开着，它们同样能改登录。换号时只用一个工具，免得互相覆盖。`) : '')]
}

// ---------- 会话 ----------
// 只处理常见的 Markdown；全部生成文本节点，不拼接 HTML。
function inline(text) {
  const out = [], re = /`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\[([^\]]+)\]\(file:\/\/[^\s)]+\)/g
  let last = 0, m
  while ((m = re.exec(text))) {
    out.push(text.slice(last, m.index)); last = re.lastIndex
    out.push(m[1] ? h('code', {}, m[1]) : m[2] ? h('strong', {}, inline(m[2])) : m[5] ? h('code', {}, m[5]) : h('a', { class: 'link', href: m[4], target: '_blank', rel: 'noreferrer noopener' }, m[3]))
  }
  return [...out, text.slice(last)]
}
const cells = line => line.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(c => c.trim())
function prose(text) {
  const out = [], lines = text.split('\n')
  let para = []
  const flush = () => { if (para.length) out.push(h('p', { class: 'body' }, inline(para.join('\n')))); para = [] }
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]; let m
    if (!line.trim()) flush()
    else if ((m = line.match(/^#{1,6}\s+(.*)/))) { flush(); out.push(h('h3', {}, inline(m[1]))) }
    else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flush(); out.push(h('hr')) }
    else if (line.includes('|') && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$/.test(lines[i + 1] || '')) {
      flush(); const rows = []
      for (i += 2; i < lines.length && lines[i].includes('|'); i++) rows.push(cells(lines[i]))
      i--
      out.push(h('div', { class: 'scroll' }, h('table', { class: 'left' }, h('thead', {}, h('tr', {}, cells(line).map(c => h('th', {}, inline(c))))), h('tbody', {}, rows.map(r => h('tr', {}, r.map(c => h('td', {}, inline(c)))))))))
    } else if ((m = line.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)/))) {
      flush(); out.push(h('div', { class: 'li', style: { paddingLeft: Math.min(m[1].length, 8) * 7 + 'px' } }, h('span', {}, /\d/.test(m[2]) ? m[2] : '•'), h('div', {}, inline(m[3]))))
    } else para.push(line.replace(/^>\s?/, ''))
  }
  flush(); return out
}
function body(text) {
  return text.split(/^\s*```/m).flatMap((part, i) => i % 2 ? h('pre', {}, part.replace(/^[^\n]*\n/, '').trimEnd()) : prose(part))
}
// 每一轮的小结：说法和 steps.py 的 words 一致
const spent = s => s >= 3600 ? `${Math.floor(s / 3600)} 小时 ${Math.floor(s % 3600 / 60)} 分` : s >= 60 ? `${Math.floor(s / 60)} 分 ${s % 60} 秒` : `${s} 秒`
const DID = { look: '查看', cmd: '运行', edit: '改文件', tool: '工具', web: '搜索', image: '看图', draw: '画图', agent: '子任务', compact: '整理' }
function doneWords(t) {
  const out = [t.count && `做了 ${t.count} 步`, t.files && `改了 ${t.files} 个文件`, t.failed && h('span', { class: 'bad' }, `${t.failed} 步没成功`), t.stopped && h('span', { class: 'bad' }, '中途停止')].filter(Boolean)
  if (out.length && t.secs) out.push('用时 ' + spent(t.secs))
  return out.flatMap((x, i) => i ? ['，', x] : [x])
}
function doneLine(t) {
  const words = doneWords(t)
  if (!words.length) return null
  if (!t.count) return h('p', { class: 'did' }, words)
  const row = s => h('li', { class: s.failed ? 'failed' : '' }, h('span', { class: 'kind' }, DID[s.kind] || '其他'),
    h('div', {}, s.files ? s.files.map(f => h('p', {}, h('code', {}, f.name), h('span', { class: 'muted' }, ` ${f.how}`), f.add ? h('span', { class: 'plus' }, ` +${f.add}`) : '', f.del ? h('span', { class: 'minus' }, ` −${f.del}`) : '')) : ['look', 'cmd'].includes(s.kind) ? h('code', {}, s.text) : h('p', {}, s.text),
      s.failed && h('pre', {}, s.note)))
  const box = h('details', { class: 'did' }, h('summary', {}, words))
  // 展开时才画，长会话打开得快
  box.addEventListener('toggle', () => { if (box.open && box.children.length === 1) box.append(h('ol', {}, t.steps.map(row)), t.count > t.steps.length ? h('p', { class: 'muted' }, `只列出前 ${t.steps.length} 步`) : '') })
  return box
}
// 目录：每一轮一行，点了跳过去
function outline(turns, go) {
  const list = turns.filter(t => t.ask), panel = h('nav', { class: 'outline', 'aria-label': '目录', hidden: true })
  const button = h('button', { class: 'btn', 'aria-expanded': 'false', disabled: list.length < 2, onclick: () => show(panel.hidden) }, `目录 ${list.length}`)
  const show = on => { panel.hidden = !on; button.setAttribute('aria-expanded', String(on)); if (on) { mark(); panel.querySelector('[aria-current]')?.scrollIntoView({ block: 'center' }) } }
  // 正在看哪一轮
  const mark = () => {
    const top = panel.closest('.reader').getBoundingClientRect().top + 90
    const now = [...panel.closest('.reader').querySelectorAll('.msg.user')].filter(m => m.getBoundingClientRect().top <= top).pop()?.dataset.i
    panel.querySelectorAll('button').forEach(b => b.dataset.at === now ? b.setAttribute('aria-current', 'true') : b.removeAttribute('aria-current'))
  }
  panel.append(...list.map((t, n) => h('button', { type: 'button', 'data-at': t.at, onclick: () => { show(false); go(t.at) } }, h('span', { class: 'n' }, n + 1), h('span', {}, h('span', { class: 'ask' }, t.ask), t.count || t.stopped ? h('span', { class: 'muted' }, doneWords({ ...t, secs: 0 })) : ''))))
  panel.addEventListener('keydown', e => { if (e.key === 'Escape') { show(false); button.focus() } })
  return { button, panel }
}
async function exportSession(app, s) {
  const d = await api(app.api + 'session-export?id=' + s.id), url = URL.createObjectURL(new Blob([d.text], { type: 'text/markdown;charset=utf-8' }))
  const a = h('a', { href: url, download: d.name }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 60000)
}
const inTerminal = s => askDialog('在终端继续这段会话？', ['会打开终端，接着这段会话往下聊。', '如果它正在 Codex 桌面版里开着，先等它做完，不要两边同时聊。', '终端里的 Codex 开着时不能换账号，用完关掉就行。'], '打开终端', () => post('session/terminal', { id: s.id }))
async function sessions(openId, app = APPS.codex) {
  const { groups, children } = await app.sessions()
  const reader = h('section', { class: 'reader', 'aria-label': '会话内容', tabindex: '0' }), list = h('div', { class: 'groups' })
  let current = openId, query = '', found = null, turn = 0, spot = null, fresh = true
  const all = groups.flatMap(g => g.sessions.map(s => ({ ...s, project: g.project }))), byId = new Map(all.map(s => [s.id, s]))
  const empty = () => reader.replaceChildren(h('div', { class: 'empty' }, h('img', { src: '/img/sessions.png', alt: '' }), h('h2', {}, '选一段会话看看'), h('p', { class: 'muted' }, '左边按项目分好了，最近聊过的在最上面。')))
  async function open(s, at = null) {
    const same = current === s.id; current = s.id; spot = at; history.replaceState(null, '', app.hash + 'sessions/' + s.id); draw()
    if (!same) reader.scrollTop = 0
    reader.replaceChildren(h('p', { class: 'muted' }, '正在读取…'))
    try {
      const d = await api(app.api + 'session?id=' + s.id + (at === null ? '' : '&at=' + at))
      if (current !== s.id || spot !== at) return
      const copy = async () => { try { await copyText(app.resume(s)); toast('已复制，粘贴到终端就能继续聊') } catch { toast('复制失败，请允许浏览器使用剪贴板') } }
      const go = i => { const el = reader.querySelector(`[data-i="${i}"]`); if (el) reader.scrollTop += el.getBoundingClientRect().top - reader.getBoundingClientRect().top - 72; else open(s, i) }
      const nav = outline(d.turns, go), end = d.start + d.messages.length, did = new Map(d.turns.filter(t => t.steps).map(t => [Math.max(t.at, d.start), t]))
      const more = d.count <= 200 ? '' : at === null ? '，这里显示最近 200 条' : `，这里显示第 ${d.start + 1} 到 ${end} 条`
      const act = (text, fn) => h('button', { class: 'btn', onclick: async e => { const b = e.currentTarget; b.disabled = true; try { await fn() } catch (x) { toast(x.message) } b.disabled = false } }, text)
      reader.replaceChildren(h('header', { class: 'reader-head' }, h('h2', {}, s.title), h('p', { class: 'muted' }, (s.home ? `来自${s.source}，` : '') + `${d.cwd}，${d.count} 条消息` + more), app.resume(s) ? '' : h('p', { class: 'muted' }, '想接着聊，请在 Antigravity 桌面版里打开这段会话。')),
        h('div', { class: 'reader-bar' }, nav.button, act('导出', () => exportSession(app, s)), app.terminal && act('在终端继续', () => inTerminal(s)), app.resume(s) && act('复制继续命令', copy), nav.panel),
        ...d.warnings.map(w => h('p', { class: 'error' }, '提示：' + w)),
        ...d.messages.flatMap((m, k) => {
          const me = m.who === 'user' || m.who === '我', i = d.start + k, t = did.get(i), done = t && doneLine(t)
          const one = h('article', { class: 'msg' + (me ? ' user' : '') + (i === at ? ' hit' : ''), 'data-i': i }, h('div', { class: 'who' }, `${me ? '我' : app.name}  ${m.at}`), body(m.text))
          return !done ? [one] : me ? [one, done] : [done, one]      // 这一轮从更早开始时，小结放在最前面
        }))
      const target = reader.querySelector('.hit'), range = highlight(reader, target)
      if (!target) reader.scrollTop = 0
      else reader.scrollTop += (range || target).getBoundingClientRect().top - reader.getBoundingClientRect().top - 120
    } catch (e) { if (current === s.id) reader.replaceChildren(h('p', { class: 'error' }, e.message)) }
  }
  // 标出正文里的词，只画颜色，不改内容；返回目标消息里的第一处
  function highlight(root, target) {
    if (!window.Highlight) return null
    CSS.highlights.delete('found')
    const terms = target ? query.toLowerCase().split(/\s+/).filter(Boolean) : [], ranges = []
    let first = null
    for (const box of terms.length ? root.querySelectorAll('.msg') : []) {
      const walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT)
      for (let n; (n = walk.nextNode());) {
        if (n.parentElement.closest('.who')) continue
        const text = n.data.toLowerCase()
        if (text.length !== n.data.length) continue
        for (const t of terms) for (let i = text.indexOf(t); i >= 0; i = text.indexOf(t, i + t.length)) {
          const r = new Range(); r.setStart(n, i); r.setEnd(n, i + t.length); ranges.push(r)
          if (box === target && (!first || r.compareBoundaryPoints(Range.START_TO_START, first) < 0)) first = r
        }
      }
    }
    if (ranges.length) CSS.highlights.set('found', new Highlight(...ranges))
    return first
  }
  let timer
  function type(text) {
    query = text.trim(); found = null; turn++; clearTimeout(timer); draw()
    if (query.replace(/\s/g, '').length >= 2) timer = setTimeout(() => look(turn), 250)
  }
  async function look(mine, poll = '') {
    try {
      const d = await api(app.api + 'search?q=' + encodeURIComponent(query) + poll)
      if (mine !== turn || !list.isConnected) return
      const more = new Map((found?.results || []).filter(r => r.full).map(r => [r.id, r]))
      found = { ...d, results: d.results.map(r => more.get(r.id) || r) }; draw()
      if (d.busy) timer = setTimeout(() => look(mine, '&poll=1'), 700)
    } catch (e) { if (mine === turn) { found = { error: e.message }; draw() } }
  }
  async function every(id) {
    const mine = turn
    try {
      const d = await api(app.api + 'search?poll=1&q=' + encodeURIComponent(query) + '&id=' + id)
      if (mine === turn && d.results[0]) { found.results = found.results.map(r => r.id === id ? { ...d.results[0], full: true } : r); draw() }
    } catch (e) { toast(e.message) }
  }
  function drawFound() {
    const q = query.toLowerCase(), hits = new Map((found?.results || []).map(r => [r.id, r])), named = s => (s.project + '\n' + s.title).toLowerCase().includes(q)
    // 标题里就有的排前面，其余按最近聊过的排
    const rows = [...all.filter(named), ...all.filter(s => !named(s) && hits.has(s.id))], top = list.scrollTop
    const long = query.replace(/\s/g, '').length >= 2, reading = found?.busy
    const status = found?.error || (!long ? '再多输入一个字，就能搜聊天内容。' : !found ? '正在搜索…' : `${rows.length} 段会话` + (found.messages ? `，${found.messages} 条消息里提到` : '')
      + (reading ? `。正在读取记录${found.total ? ` ${found.done}/${found.total}` : ''}，结果还会增加` : found.failed ? '。有几段没读出来' : ''))
    list.replaceChildren(h('p', { class: 'found-note' + (found?.error ? ' error' : ''), role: 'status' }, status), ...rows.slice(0, 200).map(s => {
      const r = hits.get(s.id), left = r ? r.count - r.hits.length : 0
      return h('div', { class: 'found' }, h('button', { class: 'item', 'aria-current': s.id === current && spot === null ? 'true' : null, onclick: () => open(s) }, h('span', { class: 'clip' }, s.title), h('span', { class: 'muted' }, `${s.project}，${ago(s.updated)}` + (s.source ? '，' + s.source : '') + (s.archived ? '，已归档' : ''))),
        (r?.hits || []).map(x => h('button', { class: 'item bit', 'aria-current': s.id === current && spot === x.i ? 'true' : null, onclick: () => open(s, x.i) },
          h('b', {}, x.who === 'user' ? '我：' : app.name + '：'), x.text.map(([t, on]) => on ? h('mark', {}, t) : t))),
        left > 0 && !r.full ? h('button', { class: 'item bit more', onclick: () => every(s.id) }, `还有 ${left} 条`) : left > 0 ? h('p', { class: 'found-note' }, `只列出最近的 ${r.hits.length} 条`) : null)
    }))
    if (!rows.length && found && !reading && !found.error) list.firstChild.textContent = '没有找到，换个词试试。'
    list.scrollTop = top
  }
  function draw() {
    if (query) return drawFound()
    const opened = new Set([...list.querySelectorAll('details[open]')].map(d => d.dataset.p)), first = fresh; fresh = false
    list.replaceChildren(...groups.map((g, i) => {
      const show = opened.has(g.project) || (first && (openId ? g.sessions.some(s => s.id === openId) : i === 0))
      return h('details', { open: !!show, 'data-p': g.project }, h('summary', {}, g.project, h('span', { class: 'muted' }, String(g.sessions.length))),
        g.sessions.map(s => h('button', { class: 'item', 'aria-current': s.id === current ? 'true' : null, onclick: () => open(s) }, h('span', { class: 'clip' }, s.title), h('span', { class: 'muted' }, ago(s.updated) + (s.source ? '，' + s.source : '') + (s.archived ? '，已归档' : '')))))
    }))
  }
  draw()
  byId.has(openId) ? open(byId.get(openId)) : empty()
  return [h('div', { class: 'row between', style: { marginBottom: '20px' } }, h('h1', {}, '会话'), h('span', { class: 'muted' }, `${groups.length} 个项目，${groups.reduce((n, g) => n + g.sessions.length, 0)} 段会话` + (all.some(s => s.home) ? `，其中 ${all.filter(s => s.home).length} 段来自窗口 2` : '') + (children ? `，另有 ${children} 段子会话没有列出` : ''))),
    h('div', { class: 'chat' }, h('div', { class: 'chat-list' }, h('div', {}, h('input', { type: 'search', placeholder: '搜标题和聊天内容', 'aria-label': '搜标题和聊天内容', title: '几个词用空格隔开，会找同时提到它们的消息',
      oninput: e => { if (!e.isComposing) type(e.target.value) }, oncompositionend: e => type(e.target.value) })), list), reader)]
}

// ---------- 工具 ----------
async function tools(_, app = APPS.codex) {
  const codex = app === APPS.codex, gap = ' ', later = `重新打开${gap}${app.opens}${gap}后生效。`
  let t = await api(app.api + 'tools'), tab = 'mcp', busy = false, message = null
  const changed = new Map(), box = h('div', { class: 'stack' })
  const lists = () => ({
    mcp: t.mcp.map(x => ({ key: 'mcp/' + x.id, kind: 'mcp', id: x.id, name: x.name, on: x.enabled, detail: `${x.kind}服务，${x.detail}` + (x.env ? `，${x.env} 个环境变量` : ''), tag: x.bundled && 'ChatGPT 自带' })),
    skills: t.skills.map(x => ({ key: 'skill/' + x.id, kind: codex && 'skill', id: x.id, name: x.name, on: x.enabled, detail: x.detail || '没有说明', tag: x.system ? (codex ? '系统自带' : 'Antigravity 内置') : '自己安装' })),
    plugins: t.plugins.map(x => codex ? { key: 'plugin/' + x.name, name: x.name, on: x.enabled, detail: '来自 ' + x.from }
      : { key: 'plugin/' + x.id, kind: !x.system && 'plugin', id: x.id, name: x.name, on: x.enabled, tag: x.system && 'Antigravity 内置', detail: x.system ? '官方命令不能开关它，请在 Antigravity 里操作' : x.skills ? `包含 ${x.skills} 个技能` : '自己安装的插件' }) })
  async function save(path, data, done) {
    busy = true; message = null; draw()
    try { const r = await post(app.api + 'tools/' + path, data); changed.clear(); message = { text: r.changed ? done : '配置里已经是这样了，没有改动。' } } catch (e) { message = { text: e.message, bad: true } }
    try { t = await api(app.api + 'tools') } catch (e) { message = { text: e.message, bad: true } }
    busy = false; draw()
  }
  function draw() {
    const rows = lists()[tab], own = [...changed.values()].filter(c => c.bundled && !c.enabled).map(c => c.name)
    box.replaceChildren(h('div', { class: 'row between' }, seg([['mcp', `MCP ${t.mcp.length}`], ['skills', `Skills ${t.skills.length}`], ['plugins', `插件 ${t.plugins.length}`]], tab, v => { tab = v; draw() }), codex && h('span', { class: 'muted' }, `默认模型 ${t.model || '未设置'}，全局提示词 ${t.agents} 字`)),
      message ? h('div', { class: 'panel fill row between', role: 'status' }, h('span', { class: message.bad ? 'error' : null }, message.text), t.undo > 0 && !message.bad && h('button', { class: 'link', disabled: busy, onclick: () => save('undo', {}, '已退回上次修改。' + later) }, '退回这次修改'))
        : t.undo > 0 && !changed.size ? h('div', { class: 'row between' }, h('span', { class: 'muted' }, `上次改了 ${t.undo} 个开关`), h('button', { class: 'link', disabled: busy, onclick: () => save('undo', {}, '已退回上次修改。' + later) }, '退回上次修改')) : '',
      codex && tab === 'plugins' ? h('p', { class: 'muted' }, '插件目前只显示状态，请在 ChatGPT 里开关。') : !codex && tab === 'skills' ? h('p', { class: 'muted' }, 'Antigravity 没有单个技能的开关，这里只显示。插件带来的技能，停用插件就会一起停用。') : '',
      h('section', { class: 'panel', style: { paddingBlock: '8px' } }, rows.length ? h('ul', { class: 'list' }, rows.map(x => {
        const on = changed.has(x.key) ? changed.get(x.key).enabled : x.on
        return h('li', {}, h('div', { class: 'grow' }, h('div', { class: 'row' }, h('h3', {}, x.name), x.tag && h('span', { class: 'tag' }, x.tag)), h('p', { class: 'muted two-lines' }, x.detail)), on !== undefined && h('span', { class: 'muted' }, (on ? '已启用' : '已停用') + (changed.has(x.key) ? '（未保存）' : '')),
          x.kind && h('button', { class: 'switch', role: 'switch', disabled: busy, 'aria-checked': String(on), 'aria-label': x.name, onclick: () => { message = null; changed.has(x.key) ? changed.delete(x.key) : changed.set(x.key, { kind: x.kind, id: x.id, enabled: !on, name: x.name, bundled: x.tag === 'ChatGPT 自带' }); draw(); box.querySelector(`[aria-label="${CSS.escape(x.name)}"]`)?.focus() } }))
      })) : h('p', { class: 'muted', style: { padding: '14px 0' } }, codex ? '这里还没有内容。' : { mcp: 'Antigravity 里还没有添加 MCP。添加后就能在这里开关。', plugins: '还没有安装插件。', skills: '还没有技能。' }[tab])),
      changed.size ? h('div', { class: 'changes row between' }, h('span', { class: 'grow' }, `${changed.size} 项改动还没保存。` + (own.length ? `${own.join('、')} 是 ChatGPT 自带的，停用后它的部分功能可能用不了。` : '')),
        h('div', { class: 'row' }, h('button', { class: 'link', disabled: busy, onclick: () => { changed.clear(); draw() } }, '撤销'), h('button', { class: 'btn main', disabled: busy, onclick: () => { const n = changed.size; save('apply', { changes: [...changed.values()].map(({ kind, id, enabled }) => ({ kind, id, enabled })) }, `已保存 ${n} 项改动，原配置已备份。${later}`) } }, busy ? '正在保存…' : '保存改动'))) : '')
  }
  draw()
  return [hero('工具', 'MCP、Skills 和插件放在一起看，一眼知道开了哪些。', 'tools'), box]
}

// ---------- 用量 ----------
const tipShow = (e, text) => { let t = $('#tip'); if (!t) document.body.append(t = h('div', { id: 'tip' })); t.textContent = text; const r = e.currentTarget.getBoundingClientRect(), w = t.offsetWidth; t.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2)) + 'px'; t.style.top = Math.max(8, r.top - t.offsetHeight + 20) + 'px' }
const tipHide = () => $('#tip')?.remove()
async function usage() {
  const box = h('div', { class: 'stack' }); let days = 7, table = false
  async function load() {
    const u = await api('usage?days=' + days); tipHide()
    const val = d => d.input + d.output, max = Math.max(1, ...u.days.map(val)), peak = u.days.findIndex(d => val(d) === max), step = days === 7 ? 1 : days === 30 ? 5 : 15
    const tip = d => `${d.day}\n总量 ${num(val(d))}\n输入 ${num(d.input)}（缓存 ${num(d.cached)}）\n输出 ${num(d.output)}\n请求 ${d.requests} 次`
    const chart = [h('div', { class: 'columns' }, u.days.map((d, i) => { const show = e => tipShow(e, tip(d)); return h('button', { class: 'col', 'aria-label': tip(d), onmouseenter: show, onfocus: show, onmouseleave: tipHide, onblur: tipHide }, val(d) > 0 && (days === 7 || i === peak) && h('em', {}, num(val(d))), h('i', { style: { height: val(d) ? Math.max(1, val(d) / max * 86) + '%' : '0' } })) })),
      h('div', { class: 'axis' }, u.days.map((d, i) => h('span', {}, (days - 1 - i) % step === 0 ? d.day.slice(5).replace('-', '/') : '')))]
    const rows = h('div', { style: { overflow: 'auto', maxHeight: '340px' } }, h('table', {}, h('thead', {}, h('tr', {}, ['日期', '输入', '其中缓存', '输出', '请求'].map(x => h('th', {}, x)))), h('tbody', {}, [...u.days].reverse().map(d => h('tr', {}, [d.day, num(d.input), num(d.cached), num(d.output), d.requests].map(x => h('td', {}, String(x))))))))
    const bars = (title, data) => h('section', { class: 'panel' }, h('h2', {}, title), data.length ? data.map(([n, v]) => h('div', { class: 'hbar' }, h('div', { class: 'row between', style: { flexWrap: 'nowrap' } }, h('span', { class: 'clip' }, n), h('span', { class: 'muted', style: { whiteSpace: 'nowrap' } }, num(v))), h('div', { class: 'bar' }, h('i', { style: { width: v / data[0][1] * 100 + '%' } })))) : h('p', { class: 'muted' }, '这段时间没有用量。'))
    box.replaceChildren(h('div', { class: 'row between' }, seg([[7, '近 7 天'], [30, '近 30 天'], [90, '近 90 天']], days, v => { days = v; load().catch(fail) }), h('span', { class: 'muted' }, '单位是 token，从本机会话记录统计')),
      h('div', { class: 'stats' }, [['总用量', num(u.total.input + u.total.output)], ['输入里来自缓存', pct(u.total.cached, u.total.input)], ['输出', num(u.total.output)], ['请求次数', u.total.requests.toLocaleString()]].map(([k, v]) => h('div', {}, h('span', {}, k), h('b', {}, v)))),
      u.failed ? h('p', { class: 'error' }, `${u.failed} 个会话文件没读出来，总数会偏少。`) : '',
      h('section', { class: 'panel dark' }, h('div', { class: 'row between' }, h('h2', {}, '每天用了多少'), h('button', { class: 'link', onclick: () => { table = !table; load().catch(fail) } }, table ? '看图表' : '看表格')), table ? rows : chart),
      h('div', { class: 'two' }, bars('按项目', u.projects), bars('按模型', u.models)), u.windows.some(w => w[1]) ? bars('按窗口', [...u.windows].sort((a, b) => b[1] - a[1])) : '')
  }
  await load()
  return [hero('用量', '每天用了多少、用在哪个项目，都能看到。', 'usage'), box]
}

// ---------- Antigravity ----------
function agQuota(a) {
  if (!a.signedIn) return [h('p', { class: 'muted' }, '还没有登录。请在终端运行 agy login。')]
  return [h('div', { class: 'meters' }, a.groups.map(g => h('div', { class: 'quota-group' }, h('h3', {}, g.name), g.limits.map(quotaMeter))))]
}
// 额度要联网查，比会话慢；先把页面显示出来，查到再填进去
function agAccountCard(link) {
  const box = h('section', { class: 'panel fill quota', role: 'status' })
  async function load(fresh) {
    box.replaceChildren(h('h2', {}, '正在使用的账号'), h('p', { class: 'muted' }, '正在查询额度…'))
    const again = h('button', { class: 'btn', onclick: () => load(true) }, '重新查询')
    try {
      const a = await api('antigravity/account' + (fresh ? '?fresh=1' : ''))
      box.replaceChildren(h('div', { class: 'row between' }, h('div', { class: 'grow' }, h('h2', {}, a.email || '没有登录'), a.at && h('p', { class: 'muted' }, `${a.at} 查询`)), link ? h('a', { class: 'link', href: '#antigravity/accounts' }, '看详情') : again), ...agQuota(a))
    } catch (e) { box.replaceChildren(h('h2', {}, '没有查到额度'), h('p', { class: 'error', style: { margin: '10px 0 14px' } }, e.message), again) }
  }
  load(); return box
}
async function agHome() {
  const { groups } = await APPS.antigravity.sessions(), all = groups.flatMap(g => g.sessions.map(x => ({ ...x, project: g.project }))).sort((x, y) => y.updated - x.updated)
  const week = Date.now() / 1000 - 7 * 86400
  return [hero('Antigravity', '账号、会话和额度，都在这里。', 'desk'),
    h('div', { class: 'stack' },
      h('div', { class: 'stats' }, [['会话', all.length], ['近 7 天聊过', all.filter(x => x.updated > week).length], ['桌面版', all.filter(x => x.source === '桌面版').length], ['命令行', all.filter(x => x.source === '命令行').length]].map(([k, v]) => h('div', {}, h('span', {}, k), h('b', {}, String(v))))),
      h('div', { class: 'two' },
        h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', {}, '最近的会话'), h('a', { class: 'link', href: '#antigravity/sessions' }, '查看全部')),
          all.length ? h('ul', { class: 'list' }, all.slice(0, 5).map(x => h('li', {}, h('div', { class: 'grow' }, h('a', { class: 'clip', style: { display: 'block', color: 'var(--ink)' }, href: '#antigravity/sessions/' + x.id }, x.title), h('span', { class: 'muted' }, `${x.project}，${ago(x.updated)}`))))) : h('p', { class: 'muted' }, '还没有会话。')),
        agAccountCard(true)))]
}
async function agAccounts() {
  const app = APPS.antigravity, d = await api('antigravity/accounts'), prev = d.saved.find(x => x.id === d.previous)
  return [hero('账号', '换号只换登录信息，聊天记录留在原处。', 'accounts'),
    h('div', { class: 'stack' }, agAccountCard(false),
      prev && h('div', {}, h('button', { class: 'btn', onclick: () => switchDialog(prev, true, app) }, '退回上一个账号')),
      h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', {}, '其他账号'), h('button', { class: 'btn' + (d.saved.length ? '' : ' main'), onclick: () => loginDialog(app) }, '添加账号')),
        d.saved.length ? h('ul', { class: 'list', style: { marginTop: '10px' } }, d.saved.map(x => h('li', {}, h('div', { class: 'grow' }, h('h3', {}, x.email), h('span', { class: 'muted' }, x.broken ? '请移除后重新添加' : '切换后可以查额度')),
          h('button', { class: 'link', onclick: () => removeDialog(x, app) }, '移除'), !x.broken && h('button', { class: 'btn main', onclick: () => switchDialog(x, false, app) }, '切换'))))
          : h('p', { class: 'muted', style: { marginTop: '10px' } }, '再添加一个账号，就能在这里切换。')),
      h('p', { class: 'muted' }, '桌面版和命令行 agy 共用同一个登录，换号会一起换。'),
      d.managers.length ? h('p', { class: 'muted' }, `${d.managers.join('、')} 也开着，它们可能也会改登录。换号时只用一个工具，免得互相覆盖。`) : '')].filter(Boolean)
}

// ---------- 导航 ----------
// ---------- 提示词 ----------
// 没保存的修改留在这里，切换页面也不会丢；关闭网页前会提醒
const drafts = new Map()
let promptAt
addEventListener('beforeunload', e => { if (drafts.size) e.preventDefault() })
const bytes = t => new TextEncoder().encode(t).length
async function prompts() {
  let d = await api('prompts'), busy = false, message = null
  const box = h('div', { class: 'stack' })
  const usedBy = id => Object.keys(APPS).filter(a => d.apps[a].using === id), names = ids => ids.map(a => APPS[a].name).join(' 和 ')
  const saved = id => d.items.find(x => x.id === id) || { name: '', text: '' }
  async function run(path, data, done) {
    if (busy) return
    busy = true; draw()
    try { const r = await post('prompts/' + path, data); message = { text: done(r) } } catch (e) { message = { text: e.message, bad: true } }
    try { d = await api('prompts') } catch (e) { message = { text: e.message, bad: true } }
    busy = false; if (box.isConnected) draw()
  }
  const kept = r => r.kept ? `原来的内容已存成“${r.kept}”。` : ''
  function draw() {
    for (const id of drafts.keys()) if (id !== 'new' && !d.items.some(x => x.id === id)) drafts.delete(id)
    if (promptAt !== 'new' && !d.items.some(x => x.id === promptAt)) promptAt = Object.values(d.apps).map(a => a.using).find(Boolean) || d.items[0]?.id || 'new'
    const id = promptAt, old = saved(id), now = drafts.get(id) || old, isNew = id === 'new'
    const name = h('input', { type: 'text', id: 'p-name', maxlength: 40, placeholder: '比如：写代码、写文章', disabled: busy }), text = h('textarea', { id: 'p-text', spellcheck: 'false', placeholder: '写给 AI 的长期要求，每次新对话都会带上。', disabled: busy })
    name.value = now.name; text.value = now.text
    const count = h('span', { class: 'muted' }), save = h('button', { class: 'btn main', onclick: () => { const v = { name: name.value, text: text.value }
      run('save', { id: isNew ? null : id, ...v }, r => { drafts.delete(id); promptAt = r.id; return '已保存。' + (r.apps.length ? `${r.apps.join(' 和 ')} 也更新了，新对话生效。` : '') }) } }, '保存')
    const cancel = h('button', { class: 'link', onclick: () => { drafts.delete(id); draw() } }, '放弃修改')
    const users = usedBy(id)
    const uses = Object.entries(APPS).map(([a, app]) => { const on = users.includes(a), st = d.apps[a]
      const sw = h('button', { class: 'switch', role: 'switch', 'aria-label': `给 ${app.name} 用`, 'aria-checked': String(on), onclick: () => run('use', { app: a, id: on ? null : id }, r => (on ? `${app.name} 已停用提示词，新对话生效。` : `${app.name} 已换成“${old.name}”，新对话生效。`) + kept(r)) })
      return { sw, blocked: !!st.error, el: h('li', {}, h('div', { class: 'grow' }, h('h3', { class: 'app-name' }, appIcon(a), `给 ${app.name} 用`), h('span', { class: st.error || st.warning ? 'error' : 'muted' }, st.error || st.warning || st.file)), sw) } })
    const hint = h('p', { class: 'muted' }), del = !isNew && h('button', { class: 'link', disabled: busy || users.length > 0, title: users.length ? `${names(users)} 正在用，先停用再删除` : null, onclick: () => run('remove', { id }, () => { drafts.delete(id); return `已删除“${old.name}”。` }) }, '删除')
    function check() {
      const v = { name: name.value, text: text.value }, dirty = v.name !== old.name || v.text !== old.text, size = bytes(v.text)
      dirty ? drafts.set(id, v) : drafts.delete(id)
      count.textContent = `${v.text.length} 字，${size.toLocaleString()} / ${d.limit.toLocaleString()} 字节`; count.className = size > d.limit ? 'error' : 'muted'
      save.disabled = busy || !dirty || !v.name.trim() || !v.text.trim() || size > d.limit; cancel.hidden = !dirty
      for (const u of uses) u.sw.disabled = busy || isNew || dirty || u.blocked
      hint.textContent = isNew ? '保存后，就能选给哪个软件用。' : dirty ? '先保存修改，才能切换。' : ''; hint.hidden = !hint.textContent
      const mark = box.querySelector('.prompt-list [aria-current] .draft'); if (mark) mark.hidden = !dirty
    }
    name.oninput = text.oninput = check
    const pick = to => { promptAt = to; message = null; draw() }
    const item = (to, title, sub, icons = []) => h('button', { class: 'item', 'aria-current': to === id ? 'true' : null, disabled: busy, onclick: () => pick(to) },
      h('div', { class: 'row between' }, h('span', { class: 'clip grow' }, title), h('span', { class: 'tag draft', hidden: !drafts.has(to) }, '未保存'), icons.map(appIcon)), h('span', { class: 'muted clip' }, sub))
    const others = Object.entries(d.apps).filter(([, a]) => a.other)
    box.replaceChildren(...[
      others.map(([a, st]) => h('section', { class: 'panel fill row between' }, h('div', { class: 'grow' }, h('h3', { class: 'app-name' }, appIcon(a), `${APPS[a].name} 正在用一份没收进来的提示词`), h('p', { class: 'muted clip' }, `${st.other.length} 字：${st.other.trim().split('\n')[0]}`)),
        h('button', { class: 'btn', disabled: busy, onclick: () => { let n = `${APPS[a].name} 提示词`, i = 2; while (d.items.some(x => x.name === n)) n = `${APPS[a].name} 提示词 ${i++}`; run('save', { name: n, text: st.other }, r => { promptAt = r.id; return `已收进来，叫“${n}”。${APPS[a].name} 的文件没有改动。` }) } }, '收进来'))),
      h('div', { class: 'prompts' },
        h('section', { class: 'prompt-list' }, h('button', { class: 'btn', disabled: busy, onclick: () => { pick('new'); $('#p-name').focus() } }, '新建提示词'),
          (isNew || drafts.has('new')) && item('new', drafts.get('new')?.name || '新提示词', '还没保存'), d.items.map(x => item(x.id, x.name, x.text.trim().split('\n')[0], usedBy(x.id)))),
        h('section', { class: 'prompt-edit' }, h('label', { for: 'p-name' }, '名字'), name, h('label', { for: 'p-text' }, '内容'), text,
          h('div', { class: 'row between' }, count, h('div', { class: 'row' }, del, cancel, save)), h('ul', { class: 'list' }, uses.map(u => u.el)), hint)),
      h('div', { class: 'row between' }, h('p', { role: 'status', class: message?.bad ? 'error' : 'muted' }, message?.text || '每次改动前都会备份原文件。已经打开的对话不受影响。'),
        d.undo && h('button', { class: 'btn', disabled: busy, onclick: () => run('undo', {}, r => `已撤销：${r.label}。`) }, '撤销：' + d.undo))].flat())
    check()
  }
  draw()
  return [hero('提示词', '写一次，选给 Codex 或 Antigravity 用。'), box]
}

const APPS = {
  codex: { name: 'Codex', hash: '#', api: '', note: ['数据都在本机。', '只有换号和工具开关会改动 Codex。'], opens: 'ChatGPT',
    quit: '在终端或编辑器里结束 codex，', warn: '正在执行的任务会中断，请先等它做完。', relogin: '如果浏览器直接登进了旧账号，先在 chatgpt.com 退出，再试一次。',
    sessions: async () => ({ groups: await api('sessions') }), resume: s => (s.home ? `CODEX_HOME=${s.home} ` : '') + 'codex resume --no-daemon ' + s.id, terminal: true,
    pages: { home: ['总览', home], accounts: ['账号', accounts], sessions: ['会话', sessions], tools: ['工具', tools], usage: ['用量', usage] } },
  antigravity: { name: 'Antigravity', hash: '#antigravity/', api: 'antigravity/', note: ['会话数据都在本机。', '只有换号和工具开关会改动 Antigravity。'], opens: 'Antigravity',
    quit: '关掉正在用 agy 的终端，或运行 agy server stop，', warn: '如果有会话正在运行，会先停下来提醒你。', relogin: '在 Google 页面选要添加的那个账号。',
    sessions: () => api('antigravity/sessions'), resume: s => s.source === '命令行' ? 'agy --conversation ' + s.id : '',
    pages: { home: ['总览', agHome], accounts: ['账号', agAccounts], sessions: ['会话', sessions], tools: ['工具', tools] } },
}
// ---------- 费用 ----------
const usd = v => v > 0 && v < .01 ? '不到 $0.01' : '$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const rate = v => '$' + Number(v.toPrecision(6))
const AIS = { claude: 'Claude Code', codex: 'Codex', antigravity: 'Antigravity', gemini: 'Gemini CLI', grokbuild: 'Grok Build', opencode: 'OpenCode', pi: 'Pi', mcode: 'MiniMax Code', kimi: 'Kimi Code', dsh: 'DeepSeek Harness', omp: 'Oh My Pi', copilot: 'Copilot CLI', workbuddy: 'WorkBuddy', codebuddy: 'CodeBuddy CLI', zcode: 'ZCode', qoder: 'Qoder CLI' }
const aiIcon = id => h('img', { class: 'app-icon', src: APPS[id] ? `/img/app-${id}.png` : `/img/ai/${id}.${id === 'zcode' ? 'png' : 'svg'}`, alt: '' })
const plain = m => m.replace(/-fast$/, '（快速）'), share = (a, b) => b ? (a / b * 100).toFixed(1) + '%' : '—'

async function costs() {
  const KINDS = ['没命中缓存的输入', '命中缓存的输入', '写入缓存', '输出'], SPANS = [[1, '今天'], [0, '昨天'], [7, '近 7 天'], [30, '近 30 天'], [90, '近 90 天']]
  let span = 1, app = 'all', pick = '', metric = 'cost', tab = 'models', page = 0, sort = { models: ['cost', -1], providers: ['cost', -1], projects: ['cost', -1], windows: ['cost', -1] }, message = '', turn = 0, c
  const box = h('div', { class: 'stack' })
  const all = t => t[0] + t[1] + t[2] + t[3], fed = t => t[0] + t[1] + t[2]
  const METRICS = { cost: ['总成本', t => usd(t.cost), d => d.cost, usd], requests: ['总请求数', t => t.requests.toLocaleString(), d => d.requests, v => v.toLocaleString() + ' 次'], tokens: ['Token 用量', t => num(all(t.tokens)), d => d.tokens, v => num(Math.round(v))], hit: ['缓存命中率', t => share(t.tokens[1], fed(t.tokens)), d => d.input ? d.cached / d.input * 100 : 0, v => v.toFixed(1) + '%'] }
  async function load() {
    const mine = ++turn, [kind, value] = pick ? [pick[0], pick.slice(2)] : []
    const d = await api('stats?' + new URLSearchParams({ span, app, page, ...(kind === 'p' && { provider: value }), ...(kind === 'm' && { model: value }) }))
    if (mine === turn) { c = d; page = d.page; if (tab === 'windows' && !d.windows.length) tab = 'models'; tipHide(); draw() }
  }
  const go = change => { change(); page = 0; return load() }
  function edit(m) {
    const g = $('#dialog'), note = h('p', { class: 'error', role: 'status' }), now = m.price ? m.price.map((v, i) => i === 2 && m.hourPrice ? m.hourPrice : v) : ['', '', '', '']
    const inputs = KINDS.map((k, i) => h('input', { id: 'rate-' + i, type: 'number', min: '0', max: '10000', step: 'any', value: now[i] === '' ? null : String(now[i]) }))
    const send = async price => { try { await post('costs/price', { model: m.model, price }); g.close(); message = price ? `已改用你填的 ${plain(m.model)} 单价。` : `${plain(m.model)} 已恢复原来的单价。`; await load() } catch (e) { note.textContent = e.message } }
    const save = h('button', { class: 'btn main', onclick: () => { if (inputs.some(x => x.value === '' || !x.checkValidity())) return void (note.textContent = '四个单价都要填，没有的填 0。'); send(inputs.map(x => Number(x.value))) } }, '保存')
    g.replaceChildren(h('h2', {}, `${plain(m.model)} 的单价`), h('p', { class: 'muted', style: { marginTop: '8px' } }, '单位是美元 / 100 万 token。用中转服务时，可以填它实际收的价。填了以后不再另算长上下文加价。'),
      h('div', { class: 'rates' }, KINDS.map((k, i) => h('div', {}, h('label', { for: 'rate-' + i }, k), inputs[i]))), note,
      h('div', { class: 'row', style: { justifyContent: 'flex-end', marginTop: '18px' } }, m.custom && h('button', { class: 'link', style: { marginRight: 'auto' }, onclick: () => send(null) }, m.official ? '恢复官方单价' : '清除单价'), closeBtn(), save)); g.showModal()
  }
  const hover = text => { const show = e => tipShow(e, text); return { onmouseenter: show, onmouseleave: tipHide, onfocus: show, onblur: tipHide } }
  // 纵轴取整到 1、2、5 的倍数，好读
  const nice = v => { const p = 10 ** Math.floor(Math.log10(v)); return [1, 2, 3, 5, 10].find(x => x * p >= v) * p }
  function chart() {
    const [name, , value, show] = METRICS[metric], days = c.days, peak = Math.max(...days.map(value)), top = metric === 'hit' ? 100 : metric === 'requests' ? Math.max(2, nice(peak || 1)) : nice(peak || 1), step = c.hourly ? (days.length > 12 ? 3 : 1) : days.length > 31 ? 15 : days.length > 7 ? 5 : 1
    const label = d => c.hourly ? d.day.slice(11) + ':00' : d.day.slice(5).replace('-', '/')
    const tip = d => `${c.hourly ? label(d) : d.day}\n费用 ${usd(d.cost)}\n${num(d.tokens)} token\n请求 ${d.requests} 次\n缓存命中 ${share(d.cached, d.input)}`
    return [h('p', { class: 'muted', style: { marginTop: '18px' } }, `${name} · 按${c.hourly ? '小时' : '天'}`),
      h('div', { class: 'plot' }, h('div', { class: 'scale' }, [top, top / 2, 0].map(v => h('span', {}, metric === 'cost' && v && v < 1 ? '$' + Number(v.toPrecision(2)) : v ? show(v).replace(/\.0%$/, '%').replace(/\.00$/, '') : '0'))),
        h('div', {}, h('div', { class: 'columns' }, days.map(d => h('button', { class: 'col', 'aria-label': tip(d), ...hover(tip(d)) }, h('i', { style: { height: value(d) ? Math.max(1, value(d) / top * 100) + '%' : '0' } })))),
          h('div', { class: 'axis' }, days.map((d, i) => h('span', {}, (c.hourly ? i : days.length - 1 - i) % step === 0 ? label(d) : '')))))]
  }
  const speedOf = x => x.speed == null ? '—' : '≈' + Math.round(x.speed), waitOf = x => x.wait == null ? '—' : '≈' + secs(x.wait)
  const COLS = {
    requests: ['请求数', x => x.requests, x => x.requests.toLocaleString()],
    cost: ['成本', x => x.cost, x => h('b', { tabindex: '0', ...hover(`平均每次 ${x.requests ? '$' + (x.cost / x.requests).toFixed(4) : '—'}\n` + (x.parts ? KINDS.map((k, i) => `${k} ${usd(x.parts[i])}`).join('\n') : '')) }, x.price === null ? '没有单价' : usd(x.cost))],
    tokens: ['Token', x => all(x.tokens), x => num(all(x.tokens))],
    input: ['输入', x => fed(x.tokens), x => h('span', { tabindex: '0', ...hover(KINDS.slice(0, 3).map((k, i) => `${k} ${num(x.tokens[i])}` + (x.price ? `，单价 ${rate(i === 2 && x.hourPrice || x.price[i])}` : '')).join('\n')) }, num(fed(x.tokens)))],
    output: ['输出', x => x.tokens[3], x => num(x.tokens[3])],
    hit: ['命中率', x => x.tokens[1] / (fed(x.tokens) || 1), x => share(x.tokens[1], fed(x.tokens))],
    speed: ['token/秒', x => x.speed || 0, speedOf], wait: ['首字', x => x.wait || 0, waitOf],
    sumTokens: ['Token', x => x.tokens, x => num(x.tokens)], sumHit: ['命中率', x => x.cached / (x.input || 1), x => share(x.cached, x.input)],
  }
  const FULL = ['requests', 'cost', 'tokens', 'input', 'output', 'hit', 'speed', 'wait']
  function grid(kind, first, list, cols, cell, extra) {
    const [key, way] = sort[kind], rows = [...list].sort((a, b) => (COLS[key][1](a) - COLS[key][1](b)) * way)
    return h('div', { class: 'scroll' }, h('table', { class: 'costs' }, h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, first), cols.map(k => h('th', { scope: 'col', 'aria-sort': k === key ? (way < 0 ? 'descending' : 'ascending') : null }, h('button', { class: 'sorter', onclick: () => { sort[kind] = [k, k === key ? -way : -1]; draw() } }, COLS[k][0], k === key && (way < 0 ? ' ↓' : ' ↑')))), extra && h('th', {}))),
      h('tbody', {}, rows.map(x => h('tr', {}, h('td', {}, cell(x)), cols.map(k => h('td', {}, COLS[k][2](x))), extra && h('td', {}, extra(x)))))))
  }
  const named = x => h('span', { class: 'app-name' }, (x.apps || [x.app]).map(aiIcon), x.name || plain(x.model), x.window && h('span', { class: 'tag' }, x.window))
  const clock = t => new Date(t * 1000).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
  const TABS = {
    logs: ['请求日志', () => c.logCount, () => [h('div', { class: 'scroll' }, h('table', { class: 'costs' }, h('thead', {}, h('tr', {}, ['模型', '时间', '成本', '没命中', '命中', '写入', '输出', 'token/秒', '首字', '项目'].map(x => h('th', { scope: 'col' }, x)))),
      h('tbody', {}, c.logs.map(x => h('tr', {}, h('td', {}, named(x)), h('td', {}, clock(x.at)), h('td', {}, h('b', {}, x.priced ? '$' + x.cost.toFixed(4) : '没有单价')), x.tokens.map(n => h('td', {}, num(n))), h('td', {}, speedOf(x)), h('td', {}, waitOf(x)), h('td', { class: 'clip', title: x.project || null }, x.project || '—')))))),
      c.pages > 1 && h('div', { class: 'row', style: { justifyContent: 'flex-end', marginTop: '14px' } }, h('button', { class: 'btn', disabled: page === 0, onclick: () => { page--; load() } }, '上一页'), h('span', { class: 'muted' }, `第 ${page + 1} / ${c.pages} 页`), h('button', { class: 'btn', disabled: page >= c.pages - 1, onclick: () => { page++; load() } }, '下一页')),
      c.merged ? h('p', { class: 'muted', style: { marginTop: '12px' } }, `另有 ${c.merged.toLocaleString()} 次较早的请求只剩每天合计，不在日志里。`) : '']],
    providers: ['供应商', () => c.providers.length, () => grid('providers', '供应商', c.providers, FULL, named)],
    models: ['模型', () => c.models.length, () => grid('models', '模型', c.models, FULL, m => [named(m), m.custom && h('small', {}, '用你填的单价')], m => h('button', { class: 'link', 'aria-label': `改 ${plain(m.model)} 的单价`, onclick: () => edit(m) }, m.price ? '改单价' : '填单价'))],
    windows: ['Codex 窗口', () => c.windows.length, () => grid('windows', '窗口', c.windows, FULL, named)],
    projects: ['项目', () => c.projects.length, () => grid('projects', '项目', c.projects, ['requests', 'cost', 'sumTokens', 'sumHit'], p => p.name)],
  }
  function filters() {
    const choose = (label, options, value, change) => h('select', { 'aria-label': label, onchange: e => go(() => change(e.target.value)) }, options.map(o => Array.isArray(o) ? h('option', { value: o[0], selected: String(o[0]) === String(value) }, o[1]) : h('optgroup', { label: o.label }, o.items.map(([v, t]) => h('option', { value: v, selected: v === value }, t)))))
    const models = [...new Set(Object.values(c.options).flat())].sort()
    return h('div', { class: 'filters' }, choose('时间范围', SPANS, span, v => { span = Number(v); pick = '' }),
      h('div', { class: 'seg ais', role: 'group', 'aria-label': '选择 AI' }, h('button', { type: 'button', 'aria-pressed': String(app === 'all'), onclick: () => go(() => { app = 'all'; pick = '' }) }, '全部'),
        Object.entries(AIS).map(([id, name]) => h('button', { type: 'button', class: c.apps[id] ? '' : 'none', 'data-id': id, 'aria-label': name, 'aria-pressed': String(app === id), onclick: () => go(() => { app = id; pick = '' }), ...hover(`${name}\n${c.apps[id] ? c.apps[id].toLocaleString() + ' 次请求' : '这段时间没有记录'}`) }, aiIcon(id)))),
      choose('供应商和模型', [['', '全部供应商 / 模型'], { label: '供应商', items: Object.keys(c.options).map(p => ['p:' + p, p]) }, { label: '模型', items: models.map(m => ['m:' + m, plain(m)]) }], pick, v => { pick = v }),
      h('button', { class: 'btn fresh', onclick: () => load() }, `刷新 · ${c.now}`))
  }
  function draw() {
    const t = c.total, unknown = c.models.filter(m => !m.price), at = box.contains(document.activeElement) ? [...box.querySelectorAll('button,select')].indexOf(document.activeElement) : -1, left = box.querySelector('.scroll')?.scrollLeft || 0
    box.replaceChildren(...[filters(), message && h('p', { class: 'muted', role: 'status' }, message), c.failed ? h('p', { class: 'error' }, `有 ${c.failed} 处记录没读出来，数字可能不完整。`) : '',
      h('section', { class: 'panel dark usage' }, h('div', { class: 'metrics' }, Object.entries(METRICS).map(([k, [name, show]]) => h('button', { type: 'button', 'aria-pressed': String(k === metric), onclick: () => { metric = k; draw() } }, h('span', {}, name), h('b', {}, show(t))))),
        h('div', { class: 'split' }, KINDS.map((k, i) => h('div', {}, h('span', {}, k), h('b', {}, num(t.tokens[i])), h('span', {}, usd(t.parts[i]))))), t.requests ? chart() : h('p', { class: 'muted', style: { padding: '40px 0', textAlign: 'center' } }, '这段时间没有用量。')),
      h('section', { class: 'panel' }, h('div', { class: 'tabs', role: 'group', 'aria-label': '明细' }, Object.entries(TABS).filter(([k]) => k !== 'windows' || c.windows.length).map(([k, [name, count]]) => h('button', { type: 'button', 'aria-pressed': String(k === tab), onclick: () => { tab = k; draw() } }, name, h('i', {}, count().toLocaleString())))), t.requests ? TABS[tab][2]() : h('p', { class: 'muted', style: { marginTop: '14px' } }, '这段时间没有用量。')),
      h('div', { class: 'muted cost-notes' }, h('p', {}, `费用按官方 API 单价折算，单价核对于 ${c.checked}。用缓存一共省了 ${usd(Math.max(0, t.saved))}。`),
        t.long ? h('p', {}, `有 ${t.long.toLocaleString()} 次请求的输入特别长，官方收更高的价，多出 ${usd(t.extra)}，已算进去。`) : '',
        unknown.length ? h('p', {}, `${unknown.map(m => plain(m.model)).join('、')} 没有公开单价，只算了用量，没有算费用。`) : '',
        c.claudeSince ? h('p', {}, `Claude Code 会自动清理旧记录，现在最早只到 ${c.claudeSince}，更早的算不到。`) : '',
        h('p', {}, '速度和首字是按本机记录里的时刻推算的，所以带“≈”。Codex、Claude Code、Antigravity 由工具箱直接读取，其他 AI 读的是 CC Switch 在本机的统计。'))].flat().filter(Boolean))
    if (at >= 0) box.querySelectorAll('button,select')[at]?.focus({ preventScroll: true })
    if (left && box.querySelector('.scroll')) box.querySelector('.scroll').scrollLeft = left
    tipHide()
  }
  await load()
  // 正在选下拉框、改单价或看提示时不刷新，免得被打断
  live(box, 30, () => { if (document.activeElement?.tagName !== 'SELECT' && !$('#dialog').open && !$('#tip')) load().catch(() => {}) })
  return [hero('用量统计', '价格、用量和缓存命中放在一起看。用订阅时，费用不是实际扣款。', 'usage'), box]
}

// ---------- 方案 ----------
async function schemes() {
  let d = await api('schemes'), busy = false, message = null
  const box = h('div', { class: 'stack' }), later = '新开的对话会用新设置；MCP 和技能要重新打开软件才生效。'
  const kinds = { mcp: 'MCP', skill: '技能', plugin: '插件' }
  const about = p => [p.prompt ? `提示词“${p.prompt}”` : p.other ? '有一份还没存过的提示词' : '不用提示词', ...Object.entries(p.tools).filter(([, [, n]]) => n).map(([k, [on, n]]) => `${kinds[k]} 开 ${on} / ${n}`)].join('，')
  const appLine = (a, text, bad) => h('div', { class: 'row scheme-app' }, appIcon(a), h('b', {}, APPS[a].name), h('span', { class: bad ? 'error' : 'muted' }, text))
  const undoBtn = text => h('button', { class: 'btn', disabled: busy, onclick: () => run('undo', {}, () => '已撤销，恢复到切换前的样子。' + later) }, text)
  async function run(path, data, done) {
    busy = true; draw()
    let ok = true
    try { message = { text: done(await post('schemes/' + path, data)), undo: path === 'use' } } catch (e) { ok = false; message = { text: e.message, bad: true } }
    try { d = await api('schemes') } catch (e) { message = { text: e.message, bad: true } }
    busy = false; if (box.isConnected) draw(); return ok
  }
  function ask(title, body, action, go) {
    const g = $('#dialog'), yes = h('button', { class: 'btn main', onclick: () => { if (go() !== false) g.close() } }, action)
    g.replaceChildren(h('h2', {}, title), h('div', { class: 'stack scheme-ask' }, body), h('div', { class: 'row', style: { justifyContent: 'flex-end', marginTop: '22px' } }, closeBtn(), yes)); g.showModal()
    const field = g.querySelector('#s-name'); if (field) { field.focus(); field.onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) yes.click() } }
  }
  const kept = r => r.kept.length ? `原来的提示词已存进提示词页，叫“${r.kept.join('”“')}”。` : ''
  function store(x) {
    const name = h('input', { id: 's-name', maxlength: '40', value: x?.name, placeholder: '例如：写代码' }), note = h('p', { class: 'error', role: 'status' })
    const picks = Object.keys(APPS).map(a => { const bad = d.now[a].error, c = h('input', { type: 'checkbox', id: 's-' + a, disabled: !!bad }); c.checked = !bad && (!x || a in x.apps); return { a, c, el: h('label', { class: 'scheme-pick' }, c, appLine(a, bad || about(d.now[a]), bad)) } })
    ask(x ? `更新“${x.name}”` : '存成方案', [h('p', {}, x ? '用现在的状态替换方案里原来的内容：' : '会把下面这些现在的状态存下来：'), h('div', { class: 'stack', style: { gap: '10px' } }, picks.map(p => p.el)), !x && h('div', {}, h('label', { for: 's-name' }, '方案名字'), name), note].filter(Boolean), x ? '更新' : '保存', () => {
      const apps = picks.filter(p => p.c.checked).map(p => p.a), n = x ? x.name : name.value.trim()
      if (!n || !apps.length) { note.textContent = n ? '请至少选一个软件。' : '请给方案起个名字。'; return false }
      run('save', { id: x?.id, name: n, apps }, r => `${x ? '已更新' : '已保存'}“${n}”。` + kept(r))
    })
  }
  const rename = x => {
    const name = h('input', { id: 's-name', maxlength: '40', value: x.name })
    ask('改名', [h('div', {}, h('label', { for: 's-name' }, '方案名字'), name)], '保存', () => name.value.trim() ? void run('save', { id: x.id, name: name.value }, () => '已改名。') : false)
  }
  const change = x => ask(`换成“${x.name}”`, [h('p', {}, `会改 ${x.lines.length} 处：`), h('ul', { class: 'scheme-lines' }, x.lines.map(l => h('li', {}, appIcon(l.app), h('span', {}, l.text)))),
    x.gone.length ? h('p', { class: 'muted' }, `${x.gone.join('、')} 已经不在了，会跳过。`) : '', h('p', { class: 'muted' }, '改之前会备份，换完可以撤销。' + later)], '切换', () => void run('use', { id: x.id, ticket: x.ticket }, r => `已换成“${x.name}”，改了 ${r.changed} 处。${kept(r)}${later}`))
  const drop = x => ask(`删除“${x.name}”？`, [h('p', {}, '只删除这个方案，现在的提示词和开关不变。删除后不能恢复。')], '删除', () => void run('remove', { id: x.id }, () => `已删除“${x.name}”。`))
  function draw() {
    box.replaceChildren(...[
      message && h('div', { class: 'panel fill row between' }, h('span', { role: 'status', class: 'grow' + (message.bad ? ' error' : '') }, message.text), message.undo && d.undo && undoBtn('撤销')),
      h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('h2', {}, '现在的状态'), h('button', { class: 'btn main', disabled: busy, onclick: () => store() }, '存成方案')),
        h('div', { class: 'scheme-apps' }, Object.keys(APPS).map(a => appLine(a, d.now[a].error || about(d.now[a]), d.now[a].error)))),
      d.schemes.map(x => h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('div', { class: 'row grow' }, h('h2', {}, x.name), x.current ? h('span', { class: 'tag ok' }, '正在使用') : !x.problem && h('span', { class: 'muted' }, `和现在有 ${x.lines.length} 处不同`)),
          !x.current && h('button', { class: 'btn', disabled: busy || !!x.problem, 'aria-label': `换成 ${x.name}`, onclick: () => change(x) }, busy ? '请稍等…' : '切换')),
        h('div', { class: 'scheme-apps' }, Object.entries(x.apps).map(([a, p]) => appLine(a, about(p)))), x.problem && h('p', { class: 'error' }, x.problem),
        h('div', { class: 'row scheme-more' }, h('button', { class: 'link', disabled: busy, onclick: () => store(x) }, '用现在的状态更新'), h('button', { class: 'link', disabled: busy, onclick: () => rename(x) }, '改名'), h('button', { class: 'link', disabled: busy, onclick: () => drop(x) }, '删除')))),
      h('div', { class: 'row between' }, h('p', { class: 'muted' }, d.schemes.length ? '方案里没有的新工具，切换时保持原样。' : '先在提示词页和工具页调成你想要的样子，再回来存成方案。以后换项目时，一键就能换回来。'),
        d.undo && !message?.undo && undoBtn('撤销：' + d.undo))].flat().filter(Boolean))
  }
  draw()
  return [hero('方案', '把提示词、MCP 和技能存成一套，换项目时一键切换。'), box]
}

// ---------- 关于 ----------
// 完整版在 品牌故事.md。只放说明，不读取数据
async function story() {
  const part = (title, note, rows) => h('section', { class: 'panel' }, h('h2', {}, title), note && h('p', { class: 'muted' }, note),
    h('dl', { class: 'about-list' }, rows.map(([k, sub, text]) => h('div', {}, h('dt', {}, k, sub && h('span', { class: 'muted' }, sub)), h('dd', {}, text)))))
  return [h('section', { class: 'about-top' }, h('img', { src: '/img/mark.png', alt: '九根高低不同的竖条组成字母 W' }), h('h1', {}, 'Wrangler Deck'),
      h('blockquote', {}, '群马各有其性，执缰者一人。'), h('p', { class: 'muted', lang: 'en' }, 'Many minds. One rein.')),
    h('div', { class: 'stack' },
      h('p', { class: 'about-lead' }, 'AI 越来越多，每个都有力气，也各有脾气。让 AI 去奔跑，由人来掌握方向。'),
      part('名字的来历', '', [
        ['Wrangler', '牧马人', '牧场上照管马群的人。剑桥大学数学学位考试得一等的学生，也叫这个名字。一头是驾驭，一头是理解。'],
        ['Deck', '甲板', '船上看清全局的地方，也指一副牌。牌在手里，出哪一张由你决定。'],
        ['W', '两个 U', '古人把两个字母并排写，后来连成了一个。它自己就是合二为一。']]),
      part('标志的含义', '', [
        ['九根竖条', '', '“九”在中文里常表示多，又与“久”同音。'],
        ['高低起伏', '', '是数据的波形，也是马群奔跑的节奏。'],
        ['合成一个 W', '', '不必都一样，各在其位，就成了秩序。'],
        ['从紫到金', '', '从深夜到日出。这个工具也是在夜里做成的。']]),
      part('同一个道理', '', [['御', '中国', '古代“六艺”之一，驾驭马车的本领。好的御者不靠蛮力，靠懂得每匹马。'], ['Wrangler', '西方', '熟悉每匹马的性情，知道今天该牵出哪一匹。'], ['先懂它，才能驾驭它', '', '东西相隔万里，说的是同一件事。']]),
      part('三条信念', '', [['人执缰', '', '重要的改动由人决定，工具不替人做主。'], ['可回头', '', '改动之前先备份，出了错能退回。'], ['守门户', '', '数据留在自己的电脑上，登录信息不交给页面。']]),
      h('p', { class: 'muted about-end' }, '2026 年 12 月 26 日定名'))]
}

// ---------- 体检 ----------
async function checkup() {
  let d = await api('checkup'), busy = '', message = null
  const box = h('div', { class: 'stack' }), size = mb => mb == null ? '' : mb >= 1024 ? (mb / 1024).toFixed(1) + ' GB' : mb + ' MB'
  async function run(what, action) {
    busy = what; message = null; draw()
    try { if (action) message = await action() || null } catch (e) { message = { text: e.message, bad: true } }
    try { d = await api('checkup') } catch (e) { message = { text: e.message, bad: true } }
    busy = ''; if (box.isConnected) draw()
  }
  const close = ids => run('close', async () => {
    const r = await post('checkup/close', { ids }), left = r.left.map(x => `${x.name}：${x.why}`)
    return { text: [r.closed.length ? `已关掉：${r.closed.join('、')}。` : left.length ? '' : '它们已经自己退出了。', ...left].filter(Boolean).join(' '), bad: left.length > 0 }
  })
  const lookUp = () => run('versions', async () => { const r = await post('checkup/versions'); return r.missing ? { text: `有 ${r.missing} 个没查到，先显示上次的结果。` } : null })
  const reveal = async s => { try { await post('checkup/reveal', { path: s.path }) } catch (e) { toast(e.message) } }
  const copy = async text => { try { await copyText(text); toast('已复制，粘贴到终端运行') } catch { toast('复制失败，请允许浏览器使用剪贴板') } }
  function draw() {
    const can = d.leftovers.filter(g => !g.busy), total = d.leftovers.reduce((n, g) => n + g.mb, 0)
    box.replaceChildren(
      h('section', { class: 'panel fill' }, h('div', { class: 'row between' }, h('div', { class: 'grow', role: 'status' }, h('h2', {}, busy === 'close' ? '正在关…' : d.leftovers.length ? `有 ${d.leftovers.length} 处后台残留` : '后台很干净'),
        h('p', { class: 'muted' }, busy === 'close' ? '先请它们自己退出，最多等十几秒。' : d.leftovers.length ? `占着 ${size(total)} 内存。关掉不影响聊天记录和登录。` : 'Codex 和 Antigravity 没有留下不用的后台程序。')),
        h('div', { class: 'row' }, h('button', { class: 'btn', disabled: !!busy, onclick: () => run('look') }, busy === 'look' ? '正在检查…' : '重新检查'), can.length ? h('button', { class: 'btn main', disabled: !!busy, onclick: () => close(can.map(g => g.id)) }, can.length === d.leftovers.length ? '全部关掉' : `关掉 ${can.length} 处`) : '')),
        message && h('p', { class: message.bad ? 'error' : '', role: 'status', style: { marginTop: '12px' } }, message.text),
        d.leftovers.length ? h('ul', { class: 'list', style: { marginTop: '14px' } }, d.leftovers.map(g => h('li', {}, h('span', { class: 'mark ' + (g.busy ? 'wait' : 'warn'), 'aria-hidden': 'true' }, g.busy ? '○' : '!'), h('div', { class: 'grow' }, h('h3', {}, g.name), h('p', { class: 'muted' }, g.busy ? g.busy + '，这次不关。' : g.why)), h('span', { class: 'muted' }, `${ago(g.since)}开始，${size(g.mb)}`)))) : ''),
      h('section', { class: 'panel' }, h('div', { class: 'row between' }, h('div', { class: 'grow' }, h('h2', {}, '版本'), h('p', { class: 'muted' }, d.checked ? `${ago(d.checked)}查过最新版本` : '还没查过最新版本。点一下会联网看公开的版本清单，不带你的任何信息。')), h('button', { class: 'btn', disabled: !!busy, onclick: lookUp }, busy === 'versions' ? '正在查…' : '查新版本')),
        h('ul', { class: 'list', style: { marginTop: '10px' } }, d.software.map(s => h('li', {}, appIcon(s.icon), h('div', { class: 'grow' }, h('h3', {}, s.name), h('p', { class: 'muted clip', title: s.path }, s.path)),
          s.state === 'old' && s.how.command && h('button', { class: 'btn', title: s.how.command, onclick: () => copy(s.how.command) }, '复制更新命令'),
          h('div', { class: 'version' }, h('b', {}, s.version || '读不出版本'), h('span', { class: 'state ' + ({ old: 'warn', new: 'ok' }[s.state] || '') }, s.state === 'old' ? `最新 ${s.latest}` : s.state === 'new' ? '已是最新' : '没查过')))) ),
        d.software.some(s => s.state === 'old' && s.how.text) && h('p', { class: 'muted' }, '桌面软件打开后会自己更新。')),
      h('section', { class: 'panel' }, h('h2', {}, '重复和旧版本'), h('p', { class: 'muted' }, d.spare.length ? `一共占 ${size(d.spare.reduce((n, s) => n + (s.mb || 0), 0))} 硬盘。这里只列出来，要不要删由你决定。` : '没有重复安装，也没有留下的旧版本。'),
        d.spare.length ? h('ul', { class: 'list', style: { marginTop: '10px' } }, d.spare.map(s => h('li', {}, h('div', { class: 'grow' }, h('h3', {}, `${s.name} ${s.version}`), h('p', { class: 'muted' }, s.why + (s.running ? '，现在正在运行' : '') + '。'), h('p', { class: 'muted clip', title: s.path }, s.show)), h('span', { class: 'muted' }, size(s.mb)), h('button', { class: 'btn', onclick: () => reveal(s) }, '在访达中显示')))) : ''))
  }
  draw(); return [hero('体检', '版本、重复安装和后台残留，一次看清。', 'tools'), box]
}

const FRONT = { name: '首页', hash: '#', note: ['数据都在本机。', '首页、速度和用量统计只读，提示词和方案改动前会先备份。'], pages: { overview: ['首页', overview], speed: ['速度', speed], costs: ['用量统计', costs], prompts: ['提示词', prompts], schemes: ['方案', schemes], checkup: ['体检', checkup], about: ['关于', story, 'hidden'] } }
const ICONS = {
  overview: 'M3.5 10.5 12 3.8l8.5 6.7M5.5 9.2V20h13V9.2M10 20v-5.5h4V20', speed: 'M4 17.5a8.5 8.5 0 1 1 16 0M12 14.5l4-5M12 15.5a1 1 0 1 0 0-2 1 1 0 0 0 0 2', home: 'M4 4.5h7v7H4zM14 4.5h6v4h-6zM14 11.5h6v8h-6zM4 14.5h7v5H4z',
  costs: 'M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17M14.8 9.2c-.5-1-1.5-1.5-2.8-1.5-1.6 0-2.8.8-2.8 2.1 0 3 5.8 1.4 5.8 4.4 0 1.300-1.300 2.100-3 2.100-1.500 0-2.600-.6-3.100-1.700M12 6v12',
  schemes: 'M12 3.5l8.5 4.5L12 12.5 3.5 8zM4 12l8 4.3 8-4.3M4 16l8 4.3 8-4.3',
  checkup: 'M3 12.5h4l2.5-6.5 4.5 12 2.5-5.5H21',
  prompts: 'M5 19.5l1-4L16.5 5a2 2 0 0 1 3 3L9 18.5zM14.5 7l3 3M13 19.5h6.5',
  accounts: 'M12 11.5a3.7 3.7 0 1 0 0-7.5 3.7 3.7 0 0 0 0 7.5M4.8 20c.6-4 3.4-6 7.2-6s6.6 2 7.2 6',
  sessions: 'M4 5h16v11h-9l-4.5 4v-4H4zM8 9h8M8 12h5', tools: 'M4 8h9M17 8h3M15 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4M4 16h3M11 16h9M9 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4', usage: 'M4 20h16M6.5 20v-6M12 20V5M17.5 20V10' }
function icon(name) {
  const make = (tag, props) => { const el = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const k in props) el.setAttribute(k, props[k]); return el }
  const svg = make('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }); svg.append(make('path', { d: ICONS[name] })); return svg
}
let ticket = 0
const fail = e => $('#main').replaceChildren(h('section', { class: 'panel' }, h('h2', {}, '没有读取成功'), h('p', { class: 'error' }, e.message), h('button', { class: 'btn', style: { marginTop: '14px' }, onclick: route }, '重试')))
async function route() {
  const parts = location.hash.slice(1).split('/'), front = !parts[0] || Object.hasOwn(FRONT.pages, parts[0]), id = front ? 'front' : parts[0] === 'antigravity' ? parts.shift() : 'codex'
  const app = front ? FRONT : APPS[id], key = front ? parts[0] || 'overview' : Object.hasOwn(app.pages, parts[0]) ? parts[0] : 'home', mine = ++ticket
  tipHide(); document.title = front ? `${app.pages[key][0]} - Wrangler Deck` : `${app.pages[key][0]} - ${app.name} - Wrangler Deck`
  $('#apps').replaceChildren(...Object.entries(APPS).map(([k, a]) => h('button', { type: 'button', 'aria-pressed': String(k === id), onclick: () => { location.hash = a.hash + (a.pages[key] ? key : 'home') } }, appIcon(k), a.name)))
  const links = a => Object.entries(a.pages).filter(([, p]) => p[2] !== 'hidden').map(([k, [label]]) => h('a', { href: a.hash + k, 'aria-current': a === app && k === key ? 'page' : null }, icon(k), label))
  $('#front').replaceChildren(...links(FRONT)); $('#nav').replaceChildren(...front ? [] : links(app))
  $('#note').replaceChildren(app.note[0], h('br'), app.note[1])
  $('#main').replaceChildren(h('p', { class: 'muted' }, '正在读取本机数据…'))
  try { const view = await app.pages[key][1](parts[1], app); if (mine === ticket) { $('#main').replaceChildren(...view); scrollTo(0, 0) } } catch (e) { if (mine === ticket) fail(e) }
}
// 有可选的“网络”页时先装上，再显示第一页
api('hello').then(d => d.network && new Promise(done => { const el = h('script', { src: '/network.js' }); el.onload = el.onerror = done; document.head.append(el) }), () => {}).then(() => { addEventListener('hashchange', route); route() })
