import { el, button, input, select, options, form, row, muted, dot, list, changed,
  time, money, statuses, priorities, colors } from './ui.js'
import { state, act, panel, closePanel, detail, dragging, drag, redraw } from './app.js'
import { collapsible, openRoom } from './monitor.js'

const byId = item => item.id
const groupOptions = groups => [['', 'Ungrouped'], ...groups.map(g => [g.id, g.name])]
const title = name => name[0].toUpperCase() + name.slice(1)
const ungrouped = { id: '', name: 'Ungrouped', description: 'Work that no group covers yet.' }
let group = null
// `room` is the reader's choice; `shown` is the room on screen, which differs when that choice has gone away.
const plan = { room: null, shown: '', group: null, chat: null }
try {
  plan.room = localStorage.getItem('thebees.planning')
} catch { /* Storage is blocked: start with the first room that has work. */ }

// Statuses left out of the board's group counts.
let uncounted = []
try {
  const saved = JSON.parse(localStorage.getItem('thebees.board'))
  if (Array.isArray(saved)) uncounted = saved
} catch { /* Storage is blocked or damaged: count every status. */ }

function roomNames() {
  const names = [...state.resources.rooms.map(r => r.room).filter(name => name !== state.settings.desk_room),
    ...state.settings.tracked_rooms, ...state.tickets.map(t => t.room), ...state.chats.map(c => c.room)]
  return [...new Set(names)].filter(Boolean).sort()
}

const inOrder = (a, b) => a.step - b.step || a.rank - b.rank

// The tickets that `id` depends on. `value` is their ids as comma separated text, like the value of an input.
function dependencies(id, room) {
  const chosen = el('div', 'chips')
  const add = select('Add a ticket to wait for', [])
  const node = el('fieldset', 'dependencies', chosen, add)
  node.setAttribute('aria-label', 'Waits for')
  let ids = []
  node.show = () => {
    list(chosen, ids, tid => tid, tid => {
      const open = button(tid, () => {
        const ticket = state.tickets.find(t => t.id === tid)
        if (ticket) editor('ticket', ticket)
      }, 'plain')
      const chip = el('span', 'chip', open, button('×', () => {
        ids = ids.filter(other => other !== tid)
        node.show()
        add.focus()
      }, 'plain', 'Remove ' + tid))
      chip.update = () => {
        const ticket = state.tickets.find(t => t.id === tid)
        open.title = ticket ? ticket.title + ' · ' + statuses[ticket.status] : ''
        chip.classList.toggle('done', ticket?.status === 'done')
      }
      return chip
    })
    const free = state.tickets.filter(t => t.id !== id && !ids.includes(t.id))
      .sort((a, b) => (b.room === room()) - (a.room === room()) || a.id.localeCompare(b.id, 'en', { numeric: true }))
    options(add, [['', 'Add a ticket…'], ...free.map(t =>
      [t.id, t.id + ' · ' + (t.title.length > 60 ? t.title.slice(0, 59) + '…' : t.title)])], '')
  }
  add.onchange = () => {
    if (add.value) ids = [...ids, add.value]
    node.show()
  }
  Object.defineProperty(node, 'value', {
    get: () => ids.join(','),
    set: text => {
      ids = text.split(',').filter(Boolean)
      node.show()
    }
  })
  return node
}

function editor(type, item = {}, defaults = {}) {
  const ticket = type === 'ticket'
  const isGroup = type === 'group'
  const id = item.id
  const chatOptions = () => [['', 'No chat'], ...state.chats.map(c => [c.id, c.title])]
  const fields = {}
  const labels = []
  function field(key, choices, label = title(key)) {
    const value = item[key] ?? defaults[key] ?? ''
    const control = choices instanceof Array ? select(label, choices, value)
      : input(label, choices)
    if (!(choices instanceof Array)) control.value = value
    if (key === 'name' || key === 'title') {
      control.required = true
      control.maxLength = 200
    }
    fields[key] = control
    const wide = ['title', 'name', 'chat'].includes(key) || choices === 'textarea'
    labels.push(el('label', wide ? 'wide' : '', label, control))
  }
  field(isGroup ? 'name' : 'title')
  if (isGroup) field('color', colors)
  if (!isGroup) {
    field('group', groupOptions(state.groups))
    if (!ticket) field('room', [['', 'No room'], ...roomNames()])
    if (ticket || item.id) field('status', ticket ? Object.entries(statuses) : ['open', 'planned', 'done'])
  }
  if (ticket) {
    field('priority', priorities)
    field('assignee')
    const rooms = roomNames()
    field('room', [['', id ? 'No room' : 'Choose a room'], ...rooms])
    fields.room.required = !id && rooms.length > 0
    field('chat', chatOptions(), 'Planning chat')
    fields.depends_on = dependencies(id, () => fields.room.value)
    fields.depends_on.value = String(item.depends_on || '')
    labels.push(el('div', 'wide label', 'Waits for', fields.depends_on))
  }
  field(type === 'chat' ? 'summary' : 'description', 'textarea')
  if (isGroup) {
    fields.description.required = true
    fields.description.maxLength = 300
    fields.description.placeholder = 'What belongs in this group, and what does not. Agents read this to file tickets.'
  }
  if (ticket) {
    field('goal', 'textarea', 'Hopes to achieve')
    field('outcome', 'textarea', 'Achieved')
  }
  const initial = Object.fromEntries(Object.entries(fields).map(([k, f]) => [k, f.value]))
  const edit = form(id ? 'Save changes' : 'Create', async () => {
    const values = {}
    for (const [key, control] of Object.entries(fields)) {
      if (!id || control.value !== initial[key]) values[key] = control.value
    }
    const args = !id ? values : isGroup ? { id, ...values } : { id, fields: values }
    if (!Object.keys(values).length || await act(type + (id ? '_update' : '_add'), args)) {
      if (edit.isConnected) closePanel()
    }
  }, el('div', 'fields', ...labels))
  const body = panel(id && ticket ? id : (id ? 'Edit ' : 'New ') + type, edit)
  Object.values(fields)[0].focus()
  if (!id) return
  const remove = button('Delete ' + type, async () => {
    let prompt = 'Delete ' + (item.name || item.title) + '?'
    if (isGroup) prompt += ' Contents will move to Ungrouped.'
    if (type === 'chat') prompt += ' Linked tickets will be unlinked.'
    if (confirm(prompt) && await act(type + '_delete', isGroup ? { id, move_to: '' } : { id })) {
      if (body.isConnected) closePanel()
    }
  }, 'danger')
  if (ticket) {
    const links = row(muted('Opened by ' + item.created_by + ' · ' + time(item.created_at)))
    const roomLink = button('View room', () => openRoom(fields.room.value))
    const chatLink = button('View plan', () => {
      const chat = state.chats.find(c => c.id === fields.chat.value)
      if (chat) Object.assign(plan, { room: chat.room, group: null, chat: chat.id })
      closePanel()
      location.hash = 'planning'
      redraw()
    })
    links.append(roomLink, chatLink)
    const neededBy = el('div', 'chips')
    function updateLinks() {
      roomLink.hidden = !fields.room.value
      chatLink.hidden = !fields.chat.value
    }
    fields.room.onchange = fields.chat.onchange = updateLinks
    updateLinks()
    const comment = input('Add a comment', 'textarea')
    comment.required = true
    const activity = detail('ticket', { id }, (node, { ticket }) => {
      for (const [key, field] of Object.entries(fields)) {
        if (field.contains(document.activeElement) || field.value !== initial[key]) continue
        const value = String(ticket[key])
        if (key === 'group') options(field, groupOptions(state.groups), ticket.group)
        else if (key === 'chat') options(field, chatOptions(), ticket.chat)
        else if (key === 'room') options(field, [['', 'No room'], ...roomNames()], ticket.room)
        else if (field.value !== value) field.value = value
        initial[key] = field.value
      }
      const dependents = state.tickets.filter(t => t.depends_on.includes(id))
      neededBy.hidden = !dependents.length
      neededBy.replaceChildren(muted('Needed by'), ...dependents.map(t => {
        const open = button(t.id, () => editor('ticket', state.tickets.find(other => other.id === t.id)), 'plain chip')
        open.title = t.title
        return open
      }))
      updateLinks()
      list(node, ticket.activity.map((a, i) => ({ ...a, i })), a => a.i, () =>
        changed(el('article'), a => [
          muted(a.actor + ' · ' + time(a.at)),
          el('p', '', a.text || (a.field ? a.field + ': ' + a.old + ' → ' + a.new : a.kind))
        ]), 'No activity yet')
    })
    body.append(links, neededBy, el('h3', '', 'Activity'), activity, form('Comment', async () => {
      const text = comment.value
      if (await act('ticket_comment', { id, text }) && comment.value === text) comment.value = ''
    }, comment))
    activity.update()
  }
  body.append(remove)
}

function assistant(name) {
  const tracker = name === 'tracker'
  const info = el('span')
  const toggle = button('', async () => {
    toggle.disabled = true
    if (tracker) await act('settings', { tracker_enabled: !state.settings.tracker_enabled })
    else await act('assistant_' + (agent().present ? 'stop' : 'start'), { name })
    toggle.disabled = false
  })
  const agent = () => state.assistants.find(a => a.name === name) || {}
  const rooms = el('fieldset')
  rooms.setAttribute('aria-label', 'Tracked rooms')
  const error = el('p', 'danger')
  const box = el('section', 'assistant', row(el('b', '', title(name)), toggle), info, error)
  if (tracker) box.append(rooms)
  box.update = () => {
    const a = agent()
    const enabled = tracker ? state.settings.tracker_enabled : a.present
    toggle.textContent = tracker ? enabled ? 'On' : 'Off' : enabled ? 'Stop' : 'Start'
    toggle.setAttribute('aria-label', title(name) + ' ' + toggle.textContent)
    toggle.setAttribute('aria-pressed', String(!!enabled))
    info.textContent = [a.present ? a.state : 'Not running', money(a.cost_usd), a.doing].filter(Boolean).join(' · ')
    error.textContent = a.last_error || ''
    if (!tracker) return
    const selected = state.settings.tracked_rooms
    list(rooms, [...new Set([...state.resources.rooms.map(r => r.room), ...selected])], r => r, room => {
      const check = input('Track ' + room, 'checkbox')
      check.onchange = async () => {
        const current = state.settings.tracked_rooms
        const tracked_rooms = check.checked ? [...current, room] : current.filter(r => r !== room)
        check.checked = current.includes(room)
        rooms.disabled = true
        await act('settings', { tracked_rooms })
        rooms.disabled = false
      }
      const label = el('label', 'row', check, room)
      label.update = () => check.checked = state.settings.tracked_rooms.includes(room)
      return label
    }, 'No rooms to track')
  }
  return box
}

function ticketCard(ticket) {
  const node = button('', () => editor('ticket', state.tickets.find(t => t.id === ticket.id)), 'ticket')
  node.draggable = true
  node.ondragstart = e => {
    drag(ticket.id)
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', ticket.id)
  }
  node.ondragend = endDrag
  node.title = 'Open to edit or move · Alt + arrow keys to reorder or change column'
  node.onkeydown = event => {
    if (!event.altKey || !event.key.startsWith('Arrow')) return
    event.preventDefault()
    const id = ticket.id
    const status = state.tickets.find(t => t.id === id).status
    const columns = Object.keys(statuses)
    const adjacent = columns[columns.indexOf(status) + (event.key === 'ArrowLeft' ? -1 : 1)]
    if (['ArrowLeft', 'ArrowRight'].includes(event.key)) {
      if (adjacent) act('ticket_move', { id, status: adjacent })
    } else {
      const up = event.key === 'ArrowUp'
      const sibling = up ? node.previousElementSibling : node.nextElementSibling
      if (sibling) act('ticket_move', { id, status, [up ? 'before' : 'after']: sibling.itemKey })
    }
  }
  return changed(node, t => [
    row(el('code', '', t.id), el('span', 'priority ' + (priorities.includes(t.priority) ? t.priority : ''), t.priority)),
    el('b', '', t.title),
    row(dot(t.category?.color), muted(t.category?.name || 'Ungrouped'),
      el('code', 'owner', t.assignee || '—')),
    ...t.waiting_on.length ? [el('small', 'waits', 'Waits for ' + t.waiting_on.join(', '))] : []
  ])
}

function groupLine(id, click) {
  const choose = button('', click, 'plain')
  const line = el('div', 'group', choose)
  if (id) line.append(button('···', () => editor('group', state.groups.find(g => g.id === id)), 'plain', 'Edit group'))
  line.update = (g, count, selected) => {
    choose.title = [g.name, g.description].filter(Boolean).join(' · ')
    if (id) line.lastChild.setAttribute('aria-label', 'Edit group ' + g.name)
    choose.replaceChildren(dot(g.color), el('span', '', g.name), muted(count))
    if (g.description) choose.append(el('small', '', g.description))
    choose.setAttribute('aria-pressed', String(selected))
  }
  return line
}

function clearDrop() {
  document.querySelectorAll('.before,.after,.target').forEach(n => n.classList.remove('before', 'after', 'target'))
}
function endDrag() {
  clearDrop()
  drag(null)
}
function dropZone(node, destination) {
  node.ondragover = e => {
    if (!dragging) return
    e.preventDefault()
    clearDrop()
    destination(e)
  }
  node.ondrop = e => {
    if (!dragging) return
    e.preventDefault()
    const target = destination(e)
    if (target) act(...target)
    endDrag()
  }
}

function column([status, label], filters) {
  const count = muted('')
  const cards = el('div', 'cards')
  const name = input('Ticket title')
  name.required = true
  name.maxLength = 200
  const room = select('Room', [['', 'Choose a room']])
  const quick = form('Add', async () => {
    const value = name.value
    if (await act('ticket_add', { title: value, status, room: room.value, group: group || '',
      priority: filters.priority.value || 'medium', assignee: filters.owner.value || '' })) {
      if (value === name.value) {
        name.value = ''
        quick.hidden = true
        add.focus()
      }
    }
  }, name, room, button('Cancel', () => quick.hidden = true))
  quick.hidden = true
  const add = button('+', () => {
    node.parentNode.scrollTop = 0
    quick.hidden = false
    name.focus()
  }, 'plain', 'Add ticket to ' + label)
  const node = el('section', 'column ' + status,
    row(el('i', 'marker'), el('h2', '', label), count, add), quick, cards)
  dropZone(node, e => {
    const args = { id: dragging, status }
    const target = e.target.closest('.ticket')
    if (target) {
      if (target.itemKey === dragging) return
      const rect = target.getBoundingClientRect()
      const position = e.clientY < rect.top + rect.height / 2 ? 'before' : 'after'
      args[position] = target.itemKey
      target.classList.add(position)
    } else node.classList.add('target')
    return ['ticket_move', args]
  })
  node.update = tickets => {
    const filtered = tickets.filter(t => t.status === status).sort((a, b) => a.rank - b.rank)
    count.textContent = filtered.length
    const rooms = roomNames()
    options(room, [['', 'Choose a room'], ...rooms])
    room.required = rooms.length > 0
    list(cards, filtered, byId, ticketCard, 'No tickets')
  }
  return node
}

export function board() {
  const groups = el('div')
  const tracker = assistant('tracker')
  const counted = el('fieldset', 'filter', ...Object.entries(statuses).map(([status, label]) => {
    const check = input('Count ' + label, 'checkbox')
    check.checked = !uncounted.includes(status)
    check.onchange = () => {
      uncounted = uncounted.filter(s => s !== status)
      if (!check.checked) uncounted.push(status)
      try {
        localStorage.setItem('thebees.board', JSON.stringify(uncounted))
      } catch { /* The choice still holds until the page reloads. */ }
      view.update()
    }
    return el('label', 'row', check, label)
  }))
  counted.setAttribute('aria-label', 'Statuses to count')
  const countedToggle = collapsible('board.counts', counted)
  countedToggle.textContent = 'Count tickets in'
  const sidebar = el('aside', '', el('h3', '', countedToggle), counted, row(el('h3', '', 'Groups'),
    button('+', () => editor('group'), 'plain', 'Add group')), groups, tracker)
  const search = input('Search tickets', 'search')
  const owner = select('Assignee', [])
  const priority = select('Priority', [['', 'All priorities'], ...priorities])
  const heading = el('h1')
  const about = el('p', 'muted about')
  const columns = el('div', 'columns', ...Object.entries(statuses).map(s => column(s, { owner, priority })))
  const view = el('div', 'board', sidebar, el('div', 'workspace',
    el('div', 'toolbar', heading, search, owner, priority,
      button('+ Ticket', () => editor('ticket', {}, { group: group || '', priority: 'medium' }), 'primary')), about, columns))
  view.update = () => {
    const categories = new Map(state.groups.map(g => [g.id, g]))
    if (group && !categories.has(group)) group = null
    const all = [{ id: null, name: 'All tickets' }, ungrouped, ...state.groups]
    const current = all.find(g => g.id === group)
    heading.textContent = current.name
    about.textContent = current.description || ''
    about.hidden = !current.description
    list(groups, all, byId, ({ id }) => {
      const line = groupLine(id, () => {
        group = id
        view.update()
      })
      if (id !== null) dropZone(line, () => {
        line.classList.add('target')
        return ['ticket_update', { id: dragging, fields: { group: id } }]
      })
      const { update } = line
      line.update = g => update(g, state.tickets.filter(t => !uncounted.includes(t.status)
        && (id === null || t.group === id)).length, group === id)
      return line
    })
    tracker.update()
    options(owner, [['', 'All assignees'], ['*', 'Unassigned'],
      ...new Set(state.tickets.map(t => t.assignee).filter(Boolean))])
    const text = search.value.toLowerCase()
    const tickets = state.tickets.filter(t => (group === null || t.group === group)
      && (!owner.value || (t.assignee || '*') === owner.value)
      && (!priority.value || t.priority === priority.value)
      && [t.title, t.id, t.description, t.room, t.goal, t.outcome].join(' ').toLowerCase().includes(text))
      .map(t => ({ ...t, category: categories.get(t.group) }))
    const focused = document.activeElement
    for (const col of columns.children) col.update(tickets)
    if (!focused.isConnected && focused.classList.contains('ticket')) {
      const replacement = [...columns.querySelectorAll('.ticket')].find(t => t.itemKey === focused.itemKey)
      replacement?.focus({ preventScroll: true })
    }
  }
  search.oninput = owner.onchange = priority.onchange = view.update
  return view
}

function planTickets(node, tickets, placeholder) {
  const sorted = [...tickets].sort(inOrder)
  const steps = sorted.some(t => t.step > 1)
  list(node, sorted.map(t => ({ ...t, steps })), byId, linkedTicket, placeholder)
}

function linkedTicket({ id }) {
  return changed(button('', () => editor('ticket', state.tickets.find(t => t.id === id)), 'linked'), t => [
    row(el('code', '', t.id), ...t.steps ? [el('span', 'step', 'Step ' + t.step)] : [], muted(statuses[t.status])),
    el('b', '', t.title), ...t.depends_on.length ? [el('small', 'waits', 'After ' + t.depends_on.join(', '))] : [],
    el('h4', '', 'Hopes to achieve'), t.goal || 'No goal recorded',
    el('h4', '', 'Achieved'), t.outcome || (t.status === 'done' ? 'No outcome recorded' : 'Not finished yet')
  ])
}

function chatView(id) {
  const heading = el('h1')
  const summary = el('p', 'muted')
  const messages = detail('chat', { id }, (node, { chat }) => {
    const scroll = messages.scrollHeight - messages.scrollTop - messages.clientHeight < 40
    list(node, chat.messages, byId, () => changed(el('article'), m => [
      row(el('b', '', m.author), muted(time(m.at))), el('p', '', m.body)
    ]), 'Start the conversation with a note or ask the planner.')
    if (scroll) messages.scrollTop = messages.scrollHeight
  })
  messages.classList.add('messages')
  const body = input('Write a note or question', 'textarea')
  body.required = true
  const note = el('button', '', 'Post note')
  const composer = form('Ask planner', async submitter => {
    const text = body.value
    const sent = await act('chat_say', { id, body: text, ask: submitter !== note })
    if (sent && text === body.value) body.value = ''
  }, body, note)
  const linked = el('div')
  let current
  const conversation = el('section', 'conversation', row(heading,
    button('Edit chat', () => editor('chat', state.chats.find(c => c.id === id)))), summary, messages, composer)
  const node = el('div', 'chat', conversation, el('aside', '',
    row(el('h3', '', 'Linked tickets'), button('+ Ticket', () =>
      editor('ticket', {}, { chat: id, room: current.room, group: current.group, priority: 'medium' }))), linked))
  node.update = chat => {
    current = chat
    heading.textContent = chat.title
    summary.textContent = chat.status + (chat.summary ? ' · ' + chat.summary : '')
    planTickets(linked, state.tickets.filter(t => t.chat === id), 'No tickets linked')
  }
  return node
}

function groupView(id) {
  const heading = el('h1')
  const about = el('p', 'muted')
  const chats = el('div')
  const tickets = el('div')
  const defaults = () => ({ room: plan.shown, group: id })
  const actions = [button('+ Chat', () => editor('chat', {}, defaults())),
    button('+ Ticket', () => editor('ticket', {}, { ...defaults(), priority: 'medium' }), 'primary')]
  const node = el('div', 'overview', el('div', 'toolbar', heading, ...actions), about,
    el('h3', '', 'Planning chats'), chats, el('h3', '', 'Tickets'), tickets)
  node.update = g => {
    heading.textContent = g.name
    about.textContent = g.description
    list(chats, g.chats, byId, ({ id }) => changed(button('', () => openPlan({ chat: id }), 'linked'), c => [
      row(el('b', '', c.title), muted(c.status + ' · ' + c.message_count + ' messages')), c.summary
    ]), 'No chats in this group')
    planTickets(tickets, g.tickets, 'No tickets in this group')
  }
  return node
}

function openPlan(choice) {
  Object.assign(plan, { group: null, chat: null }, choice)
  redraw()
}

export function planning() {
  const rooms = select('Room', [])
  rooms.onchange = () => {
    openPlan({ room: rooms.value })
    try {
      localStorage.setItem('thebees.planning', rooms.value)
    } catch { /* The choice still holds until the page reloads. */ }
  }
  const groups = el('div')
  const planner = assistant('planner')
  const sidebar = el('aside', '', el('label', 'room-picker', 'Room', rooms), row(el('h3', '', 'Groups'),
    button('+', () => editor('group'), 'plain', 'Add group')), groups, planner)
  const area = el('div', 'chat-area')
  const view = el('div', 'planning', sidebar, area)
  let chat
  let current
  view.update = () => {
    const items = [...state.tickets, ...state.chats]
    const choices = roomNames()
    if (!choices.length || items.some(item => !item.room)) choices.push('')
    const room = choices.includes(plan.room) ? plan.room
      : choices.find(name => items.some(item => item.room === name)) ?? choices[0]
    plan.shown = room
    options(rooms, choices.map(name => [name, name || 'No room']), room)

    const inRoom = item => item.room === room
    const here = [...state.groups, ungrouped].map(g => ({
      ...g,
      tickets: state.tickets.filter(t => inRoom(t) && t.group === g.id),
      chats: state.chats.filter(c => inRoom(c) && c.group === g.id)
    })).filter(g => g.tickets.length || g.chats.length || !g.id || !g.ticket_count && !g.chat_count)
    chat = state.chats.find(c => inRoom(c) && c.id === plan.chat)
    current = here.find(g => g.id === (chat ? chat.group : plan.group))
      || here.find(g => g.tickets.length || g.chats.length) || here[0]

    list(groups, here, byId, ({ id }) => {
      const line = groupLine(id, () => openPlan({ group: id }))
      const chats = el('div')
      const section = el('section', 'plan', line, chats)
      section.update = g => {
        line.update(g, g.tickets.length, !chat && g.id === current.id)
        list(chats, g.chats, byId, ({ id }) => {
          const choose = button('', () => openPlan({ chat: id }), 'plain')
          choose.update = item => {
            choose.textContent = item.title
            choose.setAttribute('aria-pressed', String(item.id === chat?.id))
          }
          return choose
        })
      }
      return section
    })
    planner.update()
    const shown = JSON.stringify([room, chat ? chat.id : current.id])
    if (area.shown !== shown) {
      area.shown = shown
      area.replaceChildren(chat ? chatView(chat.id) : groupView(current.id))
      area.querySelector('.detail')?.update()
    }
    area.firstChild.update(chat || current)
  }
  return view
}
