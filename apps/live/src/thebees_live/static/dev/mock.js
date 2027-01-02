import { statuses, priorities } from '../ui.js'

const now = Date.now()
const ago = minutes => new Date(now - minutes * 60000).toISOString()
const job = (n, state, kind, title, more) => ({ id: 'job-' + n, machine: 'studio', kind, title, agent: 'dev-' + n,
  room: 'web', ticket: '', folder: '/work/web', state, created: ago(n), started: '', ended: '', exit_code: '', ...more })
const meta = { created_by: 'web', created_at: ago(300), updated_at: ago(5) }
const groups = ['Runtime', 'Dashboard', 'CLI', 'Storage', 'Docs', 'Experiments'].map((name, i) => ({
  name, id: 'g-' + i, color: ['teal', 'violet', 'blue', 'orange', 'pink', 'amber'][i],
  description: [
    'Worker sessions, heartbeats and recovery. Not how they look on the page.',
    'The live page: board, planning and resources.',
    'Commands, flags and printed output.',
    'Redis keys, scripts, archives and pruning.',
    'Guides and reference pages. Not code comments.',
    'Ideas we may throw away.'
  ][i], parent: '', created_at: ago(500)
}))
groups.push(...[['Reconnects', 'g-0', 'What a worker does when its connection drops.'], ['Backoff', 'g-6', 'How long to wait between tries.'],
  ['Charts', 'g-1', 'Graphs and pictures in planning.']].map(([name, parent, description], i) =>
  ({ name, parent, description, id: 'g-' + (6 + i), color: ['teal', 'blue', 'violet'][i], created_at: ago(400) })))
const table = (heading, labels, ...series) => ({ heading, labels, series: series.map(([name, ...values]) => ({ name, values })) })
const artifacts = [
  { title: 'Reconnects a day', kind: 'line', caption: 'Measured on two Macs over a week.', graph: table('Day', ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
    ['Studio', 12, 18, 9, 22, 31, 8, 6], ['Laptop', 40, 52, 47, null, 66, 58, 49]) },
  { title: 'Time lost by cause', kind: 'bar', caption: '', graph: table('Cause', ['Laptop asleep', 'Redis restarted', 'Network change', 'Worker crashed while saving its notes'],
    ['Minutes', 142, 38, 61.5, 12]) },
  { title: 'Recovery flow', kind: 'diagram', caption: 'What happens after a drop.', graph: {
    nodes: ['Connection lost', 'Keep drafts', 'Try again', 'Read missed posts', 'Resume work', 'Tell the coordinator'],
    edges: [[0, 1], [0, 2], [2, 2, 'failed'], [2, 3, 'connected'], [1, 4], [3, 4], [2, 5, 'after 10 tries'], [4, 0]]
      .map(([from, to, label = '']) => ({ from, to, label })) } },
  { title: 'Ways to resume', kind: 'table', caption: '', graph: { head: ['Option', 'Saves', 'Work', 'Notes'], rows: [
    ['Replay the missed posts', '92%', '3 days', 'Needs BEE-2 first. Posts older than the cap are lost.'],
    ['Restart the worker', '40%', '1 day', 'Simple, but the worker reads everything again.'],
    ['Do nothing', '', '', 'People post the task again by hand.']] } },
  { title: 'Sketch of the new panel', kind: 'picture', caption: 'First idea.', src: 'dev/sketch.svg' },
  { title: 'Tries before success', kind: 'bar', group: 'g-6', caption: '', graph: table('Tries', ['1', '2', '3+'], ['Before', 20, 34, 61], ['After', 71, 18, 5]) }
].map((item, i) => ({ ...meta, group: 'g-0', room: 'runtime', data: '', ...item, id: 'art-' + (i + 1) }))
const titles = [
  'Resume interrupted worker sessions', 'Stream room activity into the board', 'Add filters to the roster command',
  'Prune stale room snapshots', 'Document local setup',
  'Limit retries when Redis goes offline', 'Keep focus on the active ticket after live updates',
  'Print a summary after verification', 'Batch writes for member heartbeats', 'Add a guide to seat quotas',
  'Drain pending messages before shutdown', 'Surface unanswered questions in the room list',
  'Support a default workspace', 'Record the last successful checkpoint', 'Refresh the board walkthrough',
  'Handle delayed replies after a coordinator restarts and picks up an unfinished track from another machine',
  'Make log output searchable', 'Validate group names', 'Index archived conversations', 'Explain worker roles',
  'Collect per-track token counts', 'Show remaining quota by seat', 'Add JSON output to room search',
  'Migrate room settings', 'Publish troubleshooting steps'
]
const agents = ['atlas', 'nova', 'cedar', 'pixel', '']
const tickets = Array.from({ length: 48 }, (_, i) => ({
  ...meta, id: 'BEE-' + (118 + i), title: titles[i % titles.length] + (i >= titles.length ? ' · follow-up' : ''),
  group: i % 11 === 8 ? '' : i % 10 === 0 ? 'g-6' : i % 20 === 5 ? 'g-7' : groups[i % 5].id, status: Object.keys(statuses)[(i + Math.floor(i / 5)) % 5],
  description: 'Check the behavior in a fresh room and after a reconnect.',
  priority: priorities[(i + 2) % 4], assignee: agents[(i * 3) % 5], rank: i,
  room: i === 5 || i === 30 ? '' : i % 2 ? 'live-web' : 'runtime', chat: i < 6 ? 'PLAN-1' : '',
  depends_on: i && i < 6 ? ['BEE-' + (118 + Math.floor((i - 1) / 2))] : i === 9 ? ['BEE-118', 'BEE-125'] : [],
  goal: i === 2 ? 'Recover as agreed in PLAN-1, on top of BEE-118.' : 'Keep active work visible across reconnects.', outcome: i === 4 ? 'Setup tested on a clean Mac.' : ''
}))
const chats = ['Recover after a disconnect', 'Worker lifecycle', 'Release checklist', 'Imported notes'].map((title, i) => ({
  ...meta, title, id: 'PLAN-' + (i + 1), group: i < 2 ? 'g-0' : 'g-1', room: ['runtime', 'runtime', 'live-web', ''][i], status: ['open', 'done', 'planned', ''][i],
  summary: i ? '' : 'Plan recovery for the local development workflow.'
}))
const messages = new Map([['PLAN-1', [
  { id: '1', at: ago(32), author: 'web', body: 'What happens when a developer closes their laptop during a run?' },
  { id: '2', at: ago(31), author: 'planner', body: 'Workers may lose the room connection. Start by preserving their place in the conversation and retrying pending writes.' },
  { id: '3', at: ago(26), author: 'web', body: 'Let’s cover the dashboard too. Keep unsent comments intact.' },
  { id: '4', at: ago(20), author: 'planner', body: 'Filed as BEE-120, after BEE-118. The release side is in PLAN-3. BEE-9999 does not exist yet.' }
]]])
const activity = new Map()
const rooms = ['runtime', 'live-web'].map((room, i) => ({
  room, title: i ? 'Local dashboard' : 'Worker resilience', goal: i ? 'Ship the first preview' : 'Recover cleanly from interrupted sessions',
  goal_subtitle: '', messages: 24, last_activity: ago(2), present: 4, working: 2, blocked: 1, cost_usd: 4.2,
  tracks: [{ name: 'Implementation', done: 2, total: 3 }, { name: 'Verification', done: 0, total: 1 }],
  members: agents.slice(0, 4).map((agent, j) => ({
    agent, role: ['coordinator', 'reviewer', 'artist', 'verifier'][j], track: 'Implementation', harness: 'codex', model: 'GPT-6',
    state: ['working', 'blocked', 'working', 'waiting'][j],
    doing: ['Reviewing changes', 'Needs a decision on retention', 'Running tests', 'Waiting for review'][j],
    state_at: ago([95, 12, 34, 3][j] + i), present: true, groups: [], turns: 12, tokens_in: 18400, tokens_out: 3120, tokens_cached: 10000,
    cost_usd: 1.05, cost_estimated: true, verified: false, failure_reason: ''
  })).concat({
    agent: 'birch', role: 'worker', track: 'Implementation', harness: 'codex', model: 'GPT-6', state: 'retired',
    doing: 'Finished the first draft', present: false, groups: [], turns: 9, tokens_in: 9000, tokens_out: 1400,
    tokens_cached: 4000, cost_usd: 0, cost_estimated: true, verified: true, failure_reason: ''
  }),
  recent_posts: ['Should we retain drafts after a restart?', 'Unit tests passed.'].map((body, j) => ({
    id: String(j), ts_ms: now - (3 - j) * 60000, from: agents[j + 1], to: 'atlas', cc: [],
    kind: j ? 'done' : 'question', topic: '', status: '', body
  }))
}))
const assistants = ['tracker', 'planner'].map(name => ({
  name, agent: name, room: 'live-desk', state: 'waiting', present: true, model: 'haiku', doing: '',
  tokens_in: 1500, tokens_out: 120, cost_usd: .18, last_error: ''
}))
const build = (n, game, name, more) => ({ ...meta, id: 'build-' + n, game, name, release: false, script: '/work/' + game + '/play.sh',
  room: 'runtime', branch: 'main', commit: '22feb72', tested: 'Started it and played one round', features: [], checks: [], questions: [],
  updated_by: 'dev-1', ...more })
const builds = [
  build(1, 'hexgame', 'Release', { release: true, features: ['Water follows the shape of the coast'], checks: ['Rivers that end in a lake'] }),
  build(2, 'hexgame', 'Stage 4 economy', { branch: 'stage-4-economy', commit: '55dcbad', updated_at: ago(2),
    features: ['Lords trade goods between their towns', 'Prices react to a shortage, see BEE-120'],
    checks: ['Trade carts that stop on a bridge', 'The price list after a year of game time'],
    questions: [{ question: 'Should a lord be able to refuse a trade?', suggestion: 'Yes, when the two are at war.' },
      { question: 'Is one coin type enough?', suggestion: '' }] }),
  build(3, '2d-combat', 'New hit reactions', { features: ['Enemies stagger on a heavy hit'] })
]
const data = {
  builds, games: [{ id: 'hexgame', name: 'hexgame' }, { id: '2d-combat', name: '2D Combat' }],
  starts: [{ build: 'build-1', machine: 'local', state: 'failed', note: 'Stopped with code 1: no such file: libgame.dylib' }],
  ok: true, version: 1, ts_ms: now, redis_available: true, redis_error: '', groups, tickets, chats, artifacts,
  settings: { tracker_enabled: true, tracked_rooms: ['runtime'], desk_room: 'live-desk' }, assistants,
  machines: [{ id: 'local', name: 'Studio', model: 'Mac Studio', chip: 'Apple M4 Max', os: 'macOS',
    cores: 16, memory_bytes: 64 * 2 ** 30, memory_used_bytes: 37 * 2 ** 30, load: [4.8, 3.5, 3.2],
    disk_total: 2 ** 40, disk_free: 620 * 2 ** 30, uptime_s: 93200, online: true, this_machine: true, rooms: 2, workers: 8,
    jobs: {
      active: [job(9, 'running', 'measure', 'Frame time, 200 tiles', { started: ago(3),
        blocks: 'Blocking 14 jobs: measurements run alone' }),
        job(10, 'waiting', 'test', 'Workspace tests', { ticket: 'BEE-3',
          waits: 'Waiting for “Frame time, 200 tiles”: measurements run alone' }),
        ...Array.from({ length: 13 }, (_, i) => job(11 + i, 'waiting', ['build', 'test', 'measure'][i % 3], 'Queued check ' + (i + 1),
          { room: ['runtime', 'web'][i % 2] }))],
      recent: [job(8, 'failed', 'build', 'Release build', { started: ago(22), ended: ago(9), exit_code: '101' }),
        job(7, 'done', 'test', 'Panel tests', { started: ago(95), ended: ago(20), exit_code: '0' }),
        job(6, 'lost', 'other', 'Asset import', { started: ago(200), ended: ago(130) }),
        ...Array.from({ length: 24 }, (_, i) => job(100 - i, ['done', 'done', 'failed', 'cancelled'][i % 4],
          ['build', 'test', 'other'][i % 3], 'Earlier job ' + (i + 1),
          { room: ['runtime', 'web'][i % 2], started: ago(215 + i * 9), ended: ago(210 + i * 9), exit_code: i % 4 === 2 ? '1' : '0' }))]
    } }],
  resources: {
    rooms, totals: { rooms: 2, workers: 8, working: 4, waiting: 2, blocked: 2, cost_usd: 8.4 },
    archived_rooms: [{ room: 'preview', title: 'First build', archive_id: 'a1', archived_at: ago(620), messages: 2 }],
    headroom: { ok: true, age_s: 30, seats: ['codex', 'claude'].map((seat, i) => ({
      seat, meter: 'Usage', score: 60, note: '',
      windows: ['5 hours', 'Weekly'].map((label, j) =>
        ({ label, used_pct: 37 + i * 28 + j * 9, resets_at: ago(j ? -3200 : -140) }))
    })) }
  },
  art_review: {
    agents: [
      {
        room: 'live-web', agent: 'astra-horse-pass', role: 'artist', track: 'Hero horse art pass',
        doing: 'Refining 32-frame walk strip and mane silhouette', model: 'gpt-6.3-astra',
        state: 'working', state_at: ago(1), joined: ago(25), present: true, active: true,
        art_dirs: ['art/livestock'], item_count: 3, hidden_count: 2,
        latest: { path: 'art/livestock/horse_hero_v3.png', name: 'horse_hero_v3.png', dir: 'art/livestock',
          mtime_ms: now - 60000, size: 1045763, is_source: false, fresh: true, is_latest: true,
          hidden_versions: 2, src: 'dev/sketch.svg' }
      },
      {
        room: 'runtime', agent: 'astra-ui-icons', role: 'artist', track: 'HUD icon set',
        doing: '', model: 'gpt-6.3-astra', state: 'retired', state_at: ago(180), joined: ago(240),
        present: false, active: false, art_dirs: ['art/ui_icons'], item_count: 2, hidden_count: 0,
        latest: { path: 'art/ui_icons/proof.png', name: 'proof.png', dir: 'art/ui_icons',
          mtime_ms: now - 180 * 60000, size: 215040, is_source: false, fresh: true, is_latest: true,
          hidden_versions: 0, src: 'dev/sketch.svg' }
      }
    ]
  }
}
const artCatalogs = {
  'live-web:astra-horse-pass': [
    { path: 'art/livestock/horse_hero_v3.png', name: 'horse_hero_v3.png', dir: 'art/livestock',
      mtime_ms: now - 60000, size: 1045763, is_source: false, fresh: true, is_latest: true, hidden_versions: 2, src: 'dev/sketch.svg' },
    { path: 'art/livestock/horse_hero_v2.png', name: 'horse_hero_v2.png', dir: 'art/livestock',
      mtime_ms: now - 600000, size: 998120, is_source: false, fresh: true, is_latest: false, hidden_versions: 0, src: 'dev/sketch.svg' },
    { path: 'art/livestock/horse_hero_v1.png', name: 'horse_hero_v1.png', dir: 'art/livestock',
      mtime_ms: now - 1200000, size: 910440, is_source: false, fresh: true, is_latest: false, hidden_versions: 0, src: 'dev/sketch.svg' },
    { path: 'art/livestock/lod_compare.png', name: 'lod_compare.png', dir: 'art/livestock',
      mtime_ms: now - 180000, size: 781737, is_source: false, fresh: true, is_latest: true, hidden_versions: 0, src: 'dev/sketch.svg' },
    { path: 'art/livestock/sources/coats.png', name: 'coats.png', dir: 'art/livestock/sources',
      mtime_ms: now - 3600000, size: 3670037, is_source: true, fresh: false, is_latest: true, hidden_versions: 0, src: 'dev/sketch.svg' }
  ],
  'runtime:astra-ui-icons': [
    { path: 'art/ui_icons/proof.png', name: 'proof.png', dir: 'art/ui_icons',
      mtime_ms: now - 180 * 60000, size: 215040, is_source: false, fresh: true, is_latest: true, hidden_versions: 0, src: 'dev/sketch.svg' },
    { path: 'art/ui_icons/clock.png', name: 'clock.png', dir: 'art/ui_icons',
      mtime_ms: now - 185 * 60000, size: 194220, is_source: false, fresh: true, is_latest: true, hidden_versions: 0, src: 'dev/sketch.svg' }
  ]
}
let seq = 200
const find = (items, id) => items.find(item => item.id === id)
const archive = structuredClone(rooms[0].recent_posts)

function order() {
  const step = t => 1 + Math.max(0, ...t.depends_on.map(id => step(find(tickets, id))))
  for (const t of tickets) {
    t.step = step(t)
    t.waiting_on = t.status === 'done' ? [] : t.depends_on.filter(id => find(tickets, id).status !== 'done')
  }
}

const inTree = (parent, depth) => groups.filter(g => g.parent === parent)
  .flatMap(g => [Object.assign(g, { depth }), ...inTree(g.id, depth + 1)])

export function request(path, params, body) {
  const room = rooms.find(r => r.room === params.room)
  switch (path) {
    case 'state':
      order()
      data.groups = inTree('', 0)
      for (const g of groups) {
        g.artifact_count = artifacts.filter(a => a.group === g.id).length
        g.ticket_count = tickets.filter(t => t.group === g.id).length
        g.chat_count = chats.filter(c => c.group === g.id).length
      }
      for (const c of chats) {
        c.tickets = tickets.filter(t => t.chat === c.id).map(t => t.id)
        c.message_count = messages.get(c.id)?.length || 0
      }
      return structuredClone(data)
    case 'ticket':
      return { ok: true, ticket: { ...find(tickets, params.id), activity: activity.get(params.id) || [
        { at: ago(300), kind: 'created', actor: 'web', text: 'Opened ticket' }
      ] } }
    case 'chat':
      return { ok: true, chat: { ...find(chats, params.id), messages: messages.get(params.id) || [],
        ticket_items: tickets.filter(t => t.chat === params.id) } }
    case 'room':
      return { ok: true, room: params.room, posts: params.archive ? archive : room?.recent_posts || [] }
    case 'worker':
      return { ok: true, member: room?.members.find(m => m.agent === params.agent) || { agent: params.agent, role: 'artist', state: 'working', model: 'gpt-6.3-astra', cost_usd: 1.2, tokens_in: 12000, tokens_out: 3000 },
        log_tail: ['Connecting to room…', 'Ready', 'Rendered horse_hero_v3.png'], notes: 'Next refine tail frames.', posts: room?.recent_posts || [] }
    case 'art-catalog': {
      const key = `${params.room}:${params.agent}`
      const agent = data.art_review.agents.find(a => a.room === params.room && a.agent === params.agent)
      const all = artCatalogs[key] || []
      const includeAll = params.all === '1'
      const items = includeAll ? all : all.filter(item => item.is_latest)
      const hidden = all.filter(item => !item.is_latest).length
      return { ok: true, agent: structuredClone(agent), items: structuredClone(items), hidden_count: hidden, include_all: includeAll }
    }
    case 'roles': {
      const agent = (model, effort, seat, step = '') => ({ model, effort, seat, step })
      const entry = (job, agents, source_state, note = '') => ({ job, agents, note, source: '~/notes/agents.md', quote: 'Research is done by one small agent per topic', source_state })
      const role = (role, about, first, then, last, writes = true) => ({ role, about, writes, first, then, last, problem: '' })
      return { ok: true,
        written: { path: '~/.config/thebees/preferences.yaml', problems: [], items: [
          entry('Research', [agent('gemini-helium-low', 'low', 'agy', 'One per topic'), agent('claude-opus-5-6', 'high', 'claude', 'Check and combine')], 'current'),
          entry('Art review', [agent('gpt-6.3-astra', 'max', 'codex')], 'changed', 'Only for one branch.')
        ] },
        automatic: { path: '~/.config/thebees/config.yaml', problem: '', roles: [
          role('worker', 'Normal building work', [agent('gemini-helium-high', '', 'agy')], [agent('claude-sonnet-5-6', 'medium', 'claude')], [agent('gpt-*-sol', 'medium', 'codex')]),
          role('verifier', 'Reviews of finished work', [], [agent('claude-opus-5-6', 'low', 'claude')], [], false)
        ] },
        assistants: [{ name: 'tracker', role: '', agent: agent('claude-haiku-5-5', 'low', 'claude') }, { name: 'planner', role: 'worker', agent: null }] }
    }
    case 'action':
      mutate(body)
      data.version++
      return { ok: true }
  }
}

function mutate({ action, id, ...args }) {
  const n = ++seq
  const at = new Date().toISOString()
  const type = action.slice(0, action.lastIndexOf('_'))
  const items = { ticket: tickets, group: groups, chat: chats, artifact: artifacts }[type]
  const item = items && find(items, id)
  const assistant = assistants.find(a => a.name === args.name)
  const fields = args.fields || args
  if (typeof fields.depends_on === 'string') fields.depends_on = fields.depends_on.split(',').filter(Boolean)
  for (const key of ['title', 'name', 'body', 'text']) {
    if (fields[key] != null && !fields[key].trim()) throw Error(key + ' cannot be empty')
  }
  switch (action) {
    case 'settings':
      Object.assign(data.settings, args)
      return
    case 'assistant_start':
    case 'assistant_stop':
      assistant.present = action === 'assistant_start'
      assistant.state = assistant.present ? 'waiting' : 'offline'
      return
    case 'chat_say':
      messages.set(id, [...(messages.get(id) || []), { id: String(n), at, author: 'web', body: args.body }])
      return
    case 'room_send':
      rooms.find(r => r.room === args.room).recent_posts.push({ ...args, ts_ms: Date.now(), id: String(n), from: 'web' })
      return
    case 'ticket_move': {
      item.status = args.status
      const peers = tickets.filter(t => t !== item && t.status === item.status).sort((a, b) => a.rank - b.rank)
      const index = peers.findIndex(t => t.id === (args.before || args.after))
      peers.splice(index < 0 ? peers.length : index + Number(!!args.after), 0, item)
      peers.forEach((t, i) => t.rank = i)
      break
    }
    case 'build_start': {
      const test = data.machines[0].jobs.active.find(j => j.state === 'running' && ['test', 'measure'].includes(j.kind))
      data.starts = data.starts.filter(s => s.build !== id)
      data.starts.push({ build: id, machine: args.machine, state: test ? 'waiting' : 'running',
        note: test ? 'Waiting for “' + test.title + '”: a ' + (test.kind === 'test' ? 'test' : 'measurement') + ' is running on this machine' : 'Started just now' })
      return
    }
    case 'build_cancel':
      data.starts = data.starts.filter(s => s.build !== id)
      return
    case 'ticket_comment':
      break
    case 'ticket_add':
      tickets.push({ ...meta, id: 'BEE-' + n, rank: n, room: '', chat: '', goal: '', description: '', outcome: '', depends_on: [], ...args })
      return
    default:
      if (type === 'artifact' && fields.data) fields.graph = (fields.kind || item?.kind) === 'table' ? { head: ['Label'], rows: [['Sample']] }
        : table('Label', ['Sample'], ['Value', 1])
      if (fields.picture) fields.src = 'dev/sketch.svg'
      if (action.endsWith('_add')) {
        const prefix = { group: 'g-', chat: 'PLAN-', artifact: 'art-' }[type]
        items.push({ ...meta, id: prefix + n, ...args })
      } else if (action === 'group_delete' && args.contents) {
        const gone = new Set([id])
        for (const g of groups) if (gone.has(g.parent)) gone.add(g.id)
        const keep = (list, test) => list.splice(0, list.length, ...list.filter(test))
        keep(groups, g => !gone.has(g.id))
        for (const list of [tickets, chats, artifacts]) keep(list, item => !gone.has(item.group))
        for (const t of tickets) {
          t.depends_on = t.depends_on.filter(other => tickets.some(x => x.id === other))
          if (!chats.some(c => c.id === t.chat)) t.chat = ''
        }
      } else if (action.endsWith('_delete')) {
        items.splice(items.indexOf(item), 1)
        if (type === 'ticket') for (const t of tickets) t.depends_on = t.depends_on.filter(other => other !== id)
        for (const child of type === 'chat' ? tickets : [...tickets, ...chats, ...artifacts]) {
          const key = type === 'chat' ? 'chat' : 'group'
          if (child[key] === id) child[key] = args.move_to || ''
        }
        if (type === 'group') for (const g of groups) if (g.parent === id) g.parent = item.parent
      } else Object.assign(item, fields)
  }
  if (type === 'ticket') activity.set(id, [...(activity.get(id) || []),
    { at, actor: 'web', kind: args.text ? 'comment' : 'changed', text: args.text || 'Updated ticket' }])
}
