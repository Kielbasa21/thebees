import { state, detail, panel, act } from './app.js'
import { el, input, button, row, muted, form, list, changed, money, time, select } from './ui.js'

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
export function machines() {
  const view = el('div', 'monitor')
  view.update = () => list(view, state.machines, m => m.id, () => changed(el('section', 'machine'), m => [
    row(el('h1', '', m.name || m.id), muted(m.this_machine ? 'This Mac' : 'Remote'),
      el('b', m.online ? 'ok' : 'danger', m.online ? 'Online' : 'Offline')),
    el('p', 'muted', [m.model, m.chip, m.os].filter(Boolean).join(' · ')),
    el('div', 'stats', stat('Workers running', m.workers), stat('Rooms', m.rooms),
      stat('CPU cores', m.cores), stat('Load · 1 / 5 / 15 min', m.load?.map(n => n?.toFixed(2) ?? '—').join(' / ')),
      stat('Uptime', m.uptime_s == null ? null : Math.floor(m.uptime_s / 3600) + 'h ' +
        Math.floor(m.uptime_s % 3600 / 60) + 'm')),
    storage('Memory', m.memory_used_bytes, m.memory_bytes),
    storage('Disk', m.disk_free == null ? null : m.disk_total - m.disk_free, m.disk_total)
  ]), 'No machines reporting')
  return view
}

function posts(node, data) {
  list(node, [...data].reverse(), p => p.id, () => changed(el('article'), p => [
    row(el('b', ['question', 'blocked'].includes(p.kind) ? 'alert' : 'tag', p.kind),
      el('code', '', p.from + ' → ' + p.to), muted(time(p.ts_ms))),
    muted([p.topic, p.status, p.cc?.length ? 'cc ' + p.cc : ''].filter(Boolean).join(' · ')),
    el('p', '', p.body)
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

function openWorker(room, agent) {
  const log = el('pre')
  const notes = el('p')
  const feed = el('div')
  const worker = detail('worker', { room, agent }, (node, data) => {
    if (!node.childElementCount) node.append(el('h3', '', 'Log tail'), log, el('h3', '', 'Notes'), notes,
      el('h3', '', 'Posts'), feed)
    log.textContent = data.log_tail.join('\n') || 'No log available'
    notes.textContent = data.notes || 'No notes'
    posts(feed, data.posts)
  })
  panel(agent + ' / ' + room, worker)
  worker.update()
}

function roomView({ room }) {
  const heading = el('h2')
  const goal = el('p')
  const tracks = el('div', 'tracks')
  const members = el('div')
  const feed = el('div', 'recent')
  const node = el('section', 'room', row(heading, button('Posts & message', () => openRoom(room))),
    goal, tracks, el('h3', '', 'Workers'), members, el('h3', '', 'Recent posts'), feed)
  node.update = r => {
    heading.textContent = [room, r.title, money(r.cost_usd)].filter(Boolean).join(' · ')
    goal.textContent = [r.goal, r.goal_subtitle].filter(Boolean).join('\n') || 'No goal set'
    list(tracks, r.tracks, t => t.name, () => changed(el('div'), t => [
      row(t.name, muted(t.done + ' / ' + t.total)), meter(t.done, t.total, t.name)
    ]), 'No tracks')
    list(members, r.members, m => m.agent, m =>
      changed(button('', () => openWorker(room, m.agent), 'member'), item => [
        el('span', '', el('b', '', item.agent), muted([item.role, item.model || item.harness].filter(Boolean).join(' · '))),
        el('b', item.state === 'blocked' ? 'alert' : item.state === 'working' ? 'ok' : '',
          (item.present ? '' : 'Away · ') + item.state),
        el('span', '', item.doing || '—', el('span', 'danger', item.failure_reason || '')),
        el('code', '', (item.tokens_in ?? '—') + ' in / ' + (item.tokens_out ?? '—') + ' out'),
        el('code', '', (item.cost_estimated ? '~' : '') + money(item.cost_usd))
      ]), 'No workers')
    posts(feed, r.recent_posts)
  }
  return node
}

export function resources() {
  const totals = el('div', 'stats')
  const seats = el('div', 'seats')
  const rooms = el('div')
  const archive = el('div')
  const view = el('div', 'monitor', totals, el('h3', '', 'Seat quotas'), seats, rooms,
    el('h3', '', 'Archived rooms'), archive)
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
    list(rooms, r.rooms, item => item.room, roomView, 'No active rooms')
    list(archive, r.archived_rooms, a => JSON.stringify([a.room, a.archive_id]), a =>
      changed(button('', () => openRoom(a.room, a.archive_id), 'archive'), item =>
        [item.room, muted(item.title), muted(item.messages + ' posts · ' + time(item.archived_at))]), 'No archives')
  }
  return view
}
