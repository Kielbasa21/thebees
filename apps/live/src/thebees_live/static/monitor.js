import { state, detail, panel, act } from './app.js'
import { el, input, button, row, muted, form, list, changed, money, time, select, options } from './ui.js'
import { linked, showLinked } from './links.js'

function stat(label, value, cls = '') {
  return el('div', 'stat ' + cls, muted(label), el('strong', '', value ?? '—'))
}
function meter(value, max, label) {
  const bar = el('progress')
  bar.setAttribute('aria-label', label)
  if (value != null && max > 0) {
    bar.max = max
    bar.value = value
  } else bar.hidden = true
  return bar
}
function storage(label, used, total) {
  const gb = bytes => (bytes / 2 ** 30).toFixed(1)
  return el('div', 'storage', row(el('b', '', label),
    muted(used == null || !total ? 'Unknown' : gb(used) + ' / ' + gb(total) + ' GiB used')),
  meter(used, total, label))
}
const minutes = (from, to) => {
  const n = Math.floor(((to ? new Date(to) : new Date()) - new Date(from)) / 60000)
  return n < 1 ? 'under 1 min' : n < 60 ? n + ' min' : Math.floor(n / 60) + ' h ' + n % 60 + ' min'
}
const jobTimes = {
  running: j => 'for ' + minutes(j.started),
  waiting: j => 'for ' + minutes(j.created),
  done: j => 'in ' + minutes(j.started, j.ended) + ' · ' + time(j.ended),
  failed: j => 'exit ' + j.exit_code + ' after ' + minutes(j.started, j.ended) + ' · ' + time(j.ended),
  cancelled: j => time(j.ended),
  lost: j => 'stopped reporting' + (j.ended ? ' · ' + time(j.ended) : '')
}
function jobRows(node, jobs, none) {
  // The time is part of the item, so a row is redrawn when its minutes change.
  list(node, jobs.map(j => ({ ...j, when: jobTimes[j.state]?.(j) ?? '' })), j => j.id, () => changed(el('div', 'job'), j => {
    const title = el('span', '', j.title)
    title.title = j.folder
    return [el('b', { failed: 'danger', lost: 'danger', running: 'ok' }[j.state] || '', j.state), muted(j.kind), title,
      el('span', 'muted', ...linked([j.room, j.agent, j.ticket].filter(Boolean).join(' · ') || '—')),
      muted((j.place ? 'no. ' + j.place + ' · ' : '') + j.when),
      ...[j.blocks && el('span', 'note', j.blocks), j.waits && el('span', 'note muted', j.waits)].filter(Boolean)]
  }), none)
}
const PAGE = 10
function jobSection(id, label, none, results) {
  const search = input('Search ' + label.toLowerCase(), 'search')
  search.placeholder = 'Search'
  const room = select('Room', [['', 'All rooms']])
  const kind = select('Kind', [['', 'All kinds'], 'build', 'test', 'measure', 'other'])
  const result = select('Result', [['', 'All results'], ...results])
  result.hidden = !results.length
  const filters = el('div', 'toolbar', search, room, kind, result)
  const rows = el('div')
  const range = muted('')
  range.role = 'status'
  const previous = button('Previous', () => turn(-1))
  const next = button('Next', () => turn(1))
  const pager = el('div', 'row pager', previous, next, range)
  const body = el('div', '', filters, rows, pager)
  const toggle = collapsible(id, body)
  const node = el('div', 'jobs', el('h3', '', toggle), body)
  let jobs = [], page = 0
  function draw() {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean)
    const found = jobs.filter(j => (!room.value || j.room === room.value) && (!kind.value || j.kind === kind.value) &&
      (!result.value || j.state === result.value) &&
      words.every(word => [j.title, j.room, j.agent, j.ticket, j.id].join(' ').toLowerCase().includes(word)))
    const last = Math.max(0, Math.ceil(found.length / PAGE) - 1)
    page = Math.min(page, last)
    const start = page * PAGE
    toggle.textContent = label + ' · ' + (found.length < jobs.length ? found.length + ' of ' : '') + jobs.length
    filters.hidden = !jobs.length
    jobRows(rows, found.slice(start, start + PAGE), jobs.length ? 'No jobs match these filters' : none)
    pager.hidden = !last
    previous.disabled = !page
    next.disabled = page === last
    range.textContent = (start + 1) + '–' + Math.min(start + PAGE, found.length) + ' of ' + found.length
  }
  function turn(step) {
    page += step
    draw()
  }
  filters.oninput = () => {
    page = 0
    draw()
  }
  node.update = items => {
    jobs = items
    options(room, [['', 'All rooms'], ...new Set(jobs.map(j => j.room).filter(Boolean).sort())])
    draw()
  }
  return node
}
function machineView() {
  const info = changed(el('div'), m => [
    row(el('h1', '', m.name || m.id), muted(m.this_machine ? 'This Mac' : 'Remote'),
      el('b', m.online ? 'ok' : 'danger', m.online ? 'Online' : 'Offline')),
    el('p', 'muted', [m.model, m.chip, m.os].filter(Boolean).join(' · ')),
    el('div', 'stats', stat('Workers running', m.workers), stat('Rooms', m.rooms),
      stat('CPU cores', m.cores), stat('Load · 1 / 5 / 15 min', m.load?.map(n => n?.toFixed(2) ?? '—').join(' / ')),
      stat('Uptime', m.uptime_s == null ? null : Math.floor(m.uptime_s / 3600) + 'h ' +
        Math.floor(m.uptime_s % 3600 / 60) + 'm')),
    storage('Memory', m.memory_used_bytes, m.memory_bytes),
    storage('Disk', m.disk_free == null ? null : m.disk_total - m.disk_free, m.disk_total)
  ])
  const running = el('div')
  const queue = jobSection('jobs.queue', 'Queue', 'Nothing is waiting', [])
  const finished = jobSection('jobs.finished', 'Recently finished', 'Nothing has finished yet',
    ['done', 'failed', 'cancelled', 'lost'])
  const work = el('div', '', el('h3', '', 'Running'), running, queue, finished)
  const node = el('section', 'machine', info, work)
  node.update = ({ jobs, ...machine }) => {
    info.update(machine)
    work.hidden = !jobs
    if (!jobs) return
    jobRows(running, jobs.active.filter(j => j.state === 'running'), 'Nothing is running')
    queue.update(jobs.active.filter(j => j.state === 'waiting').map((j, i) => ({ ...j, place: i + 1 })))
    finished.update(jobs.recent)
  }
  return node
}
// Every agent in every room, by what it does now. The rest of an agent's record is on Resources.
function agentRows(node, agents, none) {
  list(node, agents.map(({ room, agent, role, track, doing, model, harness, state, state_at }) =>
    ({ room, agent, role, model: model || harness, state, task: track || doing || 'No task given', doing: track && doing,
      when: state_at ? minutes(state_at) : '' })), a => a.room + '/' + a.agent, ({ room, agent }) =>
    changed(button('', () => openWorker(room, agent), 'linked agent'), a => [
      row(el('span', a.state === 'blocked' ? 'alert' : 'tag', a.state === 'blocked' ? 'blocked' : a.role), muted(a.when)),
      el('b', '', a.task), a.doing, el('span', '', a.model), muted(a.agent + ' · ' + a.room)
    ].filter(Boolean)), none)
}
// Any other role, such as verifier or tester, counts as a worker.
const KINDS = ['Coordinator', 'Worker', 'Artist', 'Reviewer', 'Researcher']
const kindOf = role => KINDS.find(kind => kind.toLowerCase() === role) || 'Worker'
function agentPanel() {
  const heading = el('h3')
  const working = el('div')
  const idle = el('div')
  const toggle = collapsible('agents.waiting', idle, false)
  const filter = el('fieldset', 'filter', ...KINDS.map(kind => {
    const check = input('Show ' + kind.toLowerCase() + 's', 'checkbox')
    check.checked = !prefs.kinds.includes(kind)
    check.onchange = () => {
      remember('kinds', kind, !check.checked)
      node.update()
    }
    return el('label', 'row', check, kind)
  }))
  filter.setAttribute('aria-label', 'Agents to show')
  const node = el('div', 'agents', filter, heading, working, el('h3', '', toggle), idle)
  node.update = () => {
    const agents = state.resources.rooms.flatMap(r => r.members.map(m => ({ ...m, room: r.room })))
      .filter(a => !prefs.kinds.includes(kindOf(a.role)))
      .sort((a, b) => a.state_at < b.state_at ? -1 : a.state_at > b.state_at ? 1 : 0)
    const busy = agents.filter(a => a.state === 'working')
    const rest = agents.filter(a => a.state === 'waiting' || a.state === 'blocked')
    heading.textContent = 'Agents at work · ' + busy.length
    toggle.textContent = 'Waiting or blocked · ' + rest.length
    agentRows(working, busy, prefs.kinds.length ? 'No agents match the filter' : 'No agents are working')
    agentRows(idle, rest, prefs.kinds.length ? 'No agents match the filter' : 'No agents are waiting')
  }
  return node
}
export function machines() {
  const all = el('div', 'monitor')
  const agents = agentPanel()
  const view = el('div', 'machines', el('div', 'pane', all), agents)
  view.update = () => {
    list(all, state.machines, m => m.id, machineView, 'No machines reporting')
    agents.update()
  }
  return view
}

function posts(node, data) {
  list(node, [...data].reverse(), p => p.id, () => changed(el('article'), p => [
    row(el('b', ['question', 'blocked'].includes(p.kind) ? 'alert' : 'tag', p.kind),
      el('code', '', p.from + ' → ' + p.to), muted(time(p.ts_ms))),
    muted([p.topic, p.status, p.cc?.length ? 'cc ' + p.cc : ''].filter(Boolean).join(' · ')),
    el('p', '', ...linked(p.body))
  ]), 'No posts yet')
}

export function openRoom(room, archive) {
  const history = detail('room', archive ? { room, archive } : { room }, (node, data) => posts(node, data.posts))
  const content = panel(room, history)
  if (!archive) {
    const to = input('Recipient')
    to.value = 'all'
    to.required = true
    const kind = select('Message kind', ['msg', 'question', 'fyi'])
    const body = input('Message', 'textarea')
    body.required = true
    const feedback = el('span', 'ok')
    feedback.role = 'status'
    content.prepend(form('Send message', async () => {
      const text = body.value
      feedback.textContent = ''
      if (await act('room_send', { room, to: to.value, kind: kind.value, body: text })) {
        feedback.textContent = 'Sent'
        if (body.value === text) body.value = ''
      }
    }, row(el('label', '', 'To', to), el('label', '', 'Kind', kind)), body, feedback))
  }
  history.update()
}

export function openWorker(room, agent) {
  const log = el('pre')
  const notes = el('p')
  const feed = el('div')
  const worker = detail('worker', { room, agent }, (node, data) => {
    if (!node.childElementCount) node.append(el('h3', '', 'Log tail'), log, el('h3', '', 'Notes'), notes,
      el('h3', '', 'Posts'), feed)
    log.textContent = data.log_tail.join('\n') || 'No log available'
    showLinked(notes, data.notes || 'No notes')
    posts(feed, data.posts)
  })
  panel(agent + ' / ' + room, worker)
  worker.update()
}

// Collapsed sections, hidden rooms, hidden games and hidden kinds of agent survive live updates, tab changes and reloads.
export const prefs = { toggled: [], hidden: [], kinds: [], games: [] }
try {
  const saved = JSON.parse(localStorage.getItem('thebees.resources'))
  for (const name in prefs) if (Array.isArray(saved?.[name])) prefs[name] = saved[name]
} catch { /* Storage is blocked or damaged: use the defaults. */ }
export function remember(name, item, on) {
  prefs[name] = prefs[name].filter(old => old !== item)
  if (on) prefs[name].push(item)
  try {
    localStorage.setItem('thebees.resources', JSON.stringify(prefs))
  } catch { /* The choice still holds until the page reloads. */ }
}
// `toggled` holds the sections that differ from their default.
export function collapsible(id, body, open = true) {
  const toggle = button('', () => {
    body.hidden = !body.hidden
    toggle.setAttribute('aria-expanded', String(!body.hidden))
    remember('toggled', id, body.hidden === open)
  }, 'collapse')
  body.hidden = prefs.toggled.includes(id) === open
  toggle.setAttribute('aria-expanded', String(!body.hidden))
  return toggle
}
function workers(room, label, placeholder, open) {
  const body = el('div')
  const toggle = collapsible(JSON.stringify([room, label]), body, open)
  const node = el('div', 'workers', el('h3', '', toggle), body)
  node.update = members => {
    toggle.textContent = label + ' · ' + members.length
    list(body, members, m => m.agent, m =>
      changed(button('', () => openWorker(room, m.agent), 'member'), item => [
        el('span', '', el('b', '', item.agent), muted([item.role, item.model || item.harness].filter(Boolean).join(' · '))),
        el('b', item.state === 'blocked' ? 'alert' : item.state === 'working' ? 'ok' : '',
          (item.present || item.state === 'retired' ? '' : 'Away · ') + item.state),
        el('span', '', item.doing || '—', el('span', 'danger', item.failure_reason || '')),
        el('code', '', (item.tokens_in ?? '—') + ' in / ' + (item.tokens_out ?? '—') + ' out'),
        el('code', '', (item.cost_estimated ? '~' : '') + money(item.cost_usd))
      ]), placeholder)
  }
  return node
}

function roomView({ room }) {
  const goal = el('p')
  const tracks = el('div', 'tracks')
  const active = workers(room, 'Active and waiting workers', 'No active or waiting workers', true)
  const retired = workers(room, 'Retired workers', 'No retired workers', false)
  const feed = el('div', 'recent')
  const body = el('div', '', goal, tracks, active, retired, el('h3', '', 'Recent posts'), feed)
  const heading = collapsible(JSON.stringify([room]), body)
  const node = el('section', 'room', row(el('h2', '', heading), button('Posts & message', () => openRoom(room))), body)
  node.update = r => {
    heading.textContent = [room, r.title, money(r.cost_usd)].filter(Boolean).join(' · ')
    goal.textContent = [r.goal, r.goal_subtitle].filter(Boolean).join('\n') || 'No goal set'
    list(tracks, r.tracks, t => t.name, () => changed(el('div'), t => [
      row(t.name, muted(t.done + ' / ' + t.total)), meter(t.done, t.total, t.name)
    ]), 'No tracks')
    active.update(r.members.filter(m => m.state !== 'retired'))
    retired.update(r.members.filter(m => m.state === 'retired'))
    posts(feed, r.recent_posts)
  }
  return node
}

export function resources() {
  const totals = el('div', 'stats')
  const seats = el('div', 'seats')
  const filter = el('fieldset', 'filter')
  filter.setAttribute('aria-label', 'Rooms to show')
  const rooms = el('div')
  const archive = el('div')
  const view = el('div', 'board', el('aside', '', el('h3', '', 'Rooms'), filter),
    el('div', 'pane', el('div', 'monitor', totals, el('h3', '', 'Seat quotas'), seats, el('h3', '', 'Active rooms'), rooms,
      el('h3', '', 'Archived rooms'), archive)))
  view.update = () => {
    const r = state.resources
    const t = r.totals
    totals.replaceChildren(stat('Rooms', t.rooms), stat('Workers', t.workers), stat('Working', t.working),
      stat('Waiting', t.waiting), stat('Blocked', t.blocked, t.blocked ? 'danger' : ''), stat('Total cost', money(t.cost_usd)))
    list(seats, r.headroom.seats, s => s.seat, () => changed(el('section'), s => [
      el('b', '', s.seat), muted(' ' + (s.meter || '')),
      ...s.windows.map(w => el('div', 'window',
        row(w.label, muted(w.used_pct == null ? 'Unknown' : w.used_pct + '% used')),
        meter(w.used_pct, 100, w.label), muted('Resets ' + time(w.resets_at)))),
      muted(s.note || '')
    ]), r.headroom.ok ? 'No seats' : 'Quota data unavailable')
    list(filter, r.rooms, item => item.room, ({ room }) => {
      const check = input('Show ' + room, 'checkbox')
      check.checked = !prefs.hidden.includes(room)
      check.onchange = () => {
        remember('hidden', room, !check.checked)
        view.update()
      }
      return el('label', 'row', check, room)
    })
    list(rooms, r.rooms.filter(item => !prefs.hidden.includes(item.room)), item => item.room, roomView,
      r.rooms.length ? 'All rooms are hidden' : 'No active rooms')
    list(archive, r.archived_rooms, a => JSON.stringify([a.room, a.archive_id]), a =>
      changed(button('', () => openRoom(a.room, a.archive_id), 'archive'), item =>
        [item.room, muted(item.title), muted(item.messages + ' posts · ' + time(item.archived_at))]), 'No archives')
  }
  return view
}
