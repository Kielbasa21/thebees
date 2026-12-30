import { el, button, empty, input, select, options, form, row, muted, dot, list, changed,
  time, money, statuses, chatStatuses, priorities, colors } from './ui.js'
import { state, act, panel, closePanel, detail, dragging, drag, redraw, report } from './app.js'
import { openRoom } from './monitor.js'
import { ungrouped, findGroup, lineage, family, groupOptions, parentOptions, roomNames,
  isFolded, isShown, reveal, foldButton } from './groups.js'
import { filters, matches, isOn, unhide, onlyRoom, valueOf } from './filters.js'
import { gallery, visualEditor } from './visuals.js'
import { linked, showLinked, mentions, findItem } from './links.js'

const byId = item => item.id
const title = name => name[0].toUpperCase() + name.slice(1)
let group = null
const plan = { group: null, chat: null }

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
  const chatOptions = () => [['', 'No chat'], ...state.chats.map(c => [c.id, c.id + ' · ' + c.title])]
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
  if (isGroup) {
    field('parent', parentOptions(id), 'Inside')
    field('color', colors)
  }
  if (!isGroup) {
    field('group', groupOptions())
    if (!ticket) {
      field('room', [['', id ? 'No room' : 'Choose a room'], ...roomNames()])
      fields.room.required = !id && roomNames().length > 0
    }
    if (ticket || item.id) field('status', ticket ? Object.entries(statuses) : Object.entries(chatStatuses))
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
  const body = panel(ticket && id ? id : id ? 'Edit ' + type + ' ' + id : 'New ' + type, edit)
  Object.values(fields)[0].focus()
  if (!id) return
  const remove = button('Delete ' + type, async () => {
    let prompt = 'Delete ' + (item.name || item.title) + '?'
    if (isGroup) prompt += ' Contents will move to ' + (findGroup(item.parent) || ungrouped).name + '.'
    if (type === 'chat') prompt += ' Linked tickets will be unlinked.'
    if (confirm(prompt) && await act(type + '_delete', isGroup ? { id, move_to: item.parent } : { id })) {
      if (body.isConnected) closePanel()
    }
  }, 'danger')
  if (ticket) {
    const links = row(muted('Opened by ' + item.created_by + ' · ' + time(item.created_at)))
    const roomLink = button('View room', () => openRoom(fields.room.value))
    const chatLink = button('View plan', () => location.hash = fields.chat.value)
    links.append(roomLink, chatLink)
    const neededBy = el('div', 'chips')
    const mentioned = el('div', 'chips')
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
        if (key === 'group') options(field, groupOptions(), ticket.group)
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
      const named = mentions([ticket.title, ticket.description, ticket.goal, ticket.outcome], id)
      mentioned.hidden = !named.length
      mentioned.replaceChildren(muted('Mentions'), ...named)
      updateLinks()
      list(node, ticket.activity.map((a, i) => ({ ...a, i })), a => a.i, () =>
        changed(el('article'), a => [
          muted(a.actor + ' · ' + time(a.at)),
          el('p', '', ...linked(a.text || (a.field ? a.field + ': ' + a.old + ' → ' + a.new : a.kind)))
        ]), 'No activity yet')
    })
    body.append(links, neededBy, mentioned, el('h3', '', 'Activity'), activity, form('Comment', async () => {
      const text = comment.value
      if (await act('ticket_comment', { id, text }) && comment.value === text) comment.value = ''
    }, comment))
    activity.update()
  }
  const removal = row(remove)
  if (isGroup) {
    const inside = () => {
      const ids = family(id)
      const count = items => items.filter(item => ids.has(item.group)).length
      return [[ids.size - 1, 'subgroup'], [count(state.tickets), 'ticket'], [count(state.chats), 'chat'], [count(state.artifacts), 'visual']]
        .filter(([n]) => n).map(([n, word]) => amount(n, word)).join(', ')
    }
    if (inside()) removal.append(button('Delete group and contents', async () => {
      const prompt = 'Delete ' + item.name + ' and everything in it' + (inside() && ': ' + inside()) +
        '? This includes items that the filters hide, and cannot be undone.'
      if (confirm(prompt) && await act('group_delete', { id, contents: true }) && body.isConnected) closePanel()
    }, 'danger'))
  }
  body.append(removal)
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
    const columns = Object.keys(statuses).filter(s => s === status || isOn('status', s))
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
  const folder = id && foldButton(id)
  if (id) {
    line.prepend(folder)
    line.append(button('···', () => editor('group', findGroup(id)), 'plain', 'Edit group'))
  }
  line.update = (g, count, selected, foldable) => {
    choose.title = [g.name, g.id, g.description].filter(Boolean).join(' · ')
    if (id) {
      folder.update(g.name, foldable)
      line.lastChild.setAttribute('aria-label', 'Edit group ' + g.name)
      line.style.setProperty('--depth', g.depth)
    }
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
  add.hidden = !status
  const node = el('section', 'column ' + status,
    row(el('i', 'marker'), el('h2', '', label), count, add), quick, cards)
  if (status) dropZone(node, e => {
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
    const filtered = tickets.filter(t => valueOf.status(t) === status).sort((a, b) => a.rank - b.rank)
    count.textContent = filtered.length
    // Tickets always have a status, so the last column only shows when one has gone wrong.
    node.hidden = status ? !isOn('status', status) : !filtered.length
    const rooms = roomNames()
    options(room, [['', 'Choose a room'], ...rooms])
    if (quick.hidden) room.value = onlyRoom()
    room.required = rooms.length > 0
    list(cards, filtered, byId, ticketCard, 'No tickets')
  }
  return node
}

export function board() {
  const groups = el('div')
  const tracker = assistant('tracker')
  const filter = filters()
  const sidebar = el('aside', '', filter, row(el('h3', '', 'Groups'),
    button('+', () => editor('group'), 'plain', 'Add group')), groups, tracker)
  const search = input('Search tickets', 'search')
  const owner = select('Assignee', [])
  const priority = select('Priority', [['', 'All priorities'], ...priorities])
  const heading = el('h1')
  const about = el('p', 'muted about')
  const columns = el('div', 'columns', ...[...Object.entries(statuses), ['', 'Unknown']].map(s => column(s, { owner, priority })))
  const none = empty('No status is checked')
  const view = el('div', 'board', sidebar, el('div', 'workspace',
    el('div', 'toolbar', heading, search, owner, priority,
      button('+ Ticket', () => editor('ticket', {}, { room: onlyRoom(), group: group || '', priority: 'medium' }), 'primary')), about, none, columns))
  view.update = () => {
    filter.update()
    const shown = state.tickets.filter(matches)
    const categories = new Map(state.groups.map(g => [g.id, g]))
    if (group && !categories.has(group)) group = null
    const all = [{ id: null, name: 'All tickets' }, ungrouped, ...state.groups]
    const current = all.find(g => g.id === group)
    heading.textContent = lineage(group).map(g => g.name).join(' › ') || current.name
    showLinked(about, current.description)
    about.hidden = !current.description
    list(groups, all.filter(g => isShown(g.id)), byId, ({ id }) => {
      const line = groupLine(id, () => {
        group = id
        view.update()
      })
      if (id !== null) dropZone(line, () => {
        line.classList.add('target')
        return ['ticket_update', { id: dragging, fields: { group: id } }]
      })
      const { update } = line
      line.update = g => {
        const ids = family(id)
        update(g, shown.filter(t => id === null || ids.has(t.group)).length,
          group === id, ids.size > 1)
      }
      return line
    })
    tracker.update()
    options(owner, [['', 'All assignees'], ['*', 'Unassigned'],
      ...new Set(state.tickets.map(t => t.assignee).filter(Boolean))])
    const text = search.value.toLowerCase()
    const within = family(group)
    const tickets = shown.filter(t => (group === null || within.has(t.group))
      && (!owner.value || (t.assignee || '*') === owner.value)
      && (!priority.value || t.priority === priority.value)
      && [t.title, t.id, t.description, t.room, t.goal, t.outcome].join(' ').toLowerCase().includes(text))
      .map(t => ({ ...t, category: categories.get(t.group) }))
    const focused = document.activeElement
    for (const col of columns.children) col.update(tickets)
    none.hidden = [...columns.children].some(col => !col.hidden)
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
    row(el('code', '', t.id), ...t.steps ? [el('span', 'step', 'Step ' + t.step)] : [], muted([statuses[t.status] || 'Unknown', t.room || 'No room'].join(' · '))),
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
      row(el('b', '', m.author), muted(time(m.at))), el('p', '', ...linked(m.body))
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
  const tickets = el('div')
  let current
  const conversation = el('section', 'conversation', row(el('span', 'tag', 'Chat'), el('code', '', id), heading,
    button('Edit chat', () => editor('chat', state.chats.find(c => c.id === id)))), summary, messages, composer)
  const node = el('div', 'chat', conversation, el('aside', '',
    row(el('h3', '', 'Linked tickets'), button('+ Ticket', () =>
      editor('ticket', {}, { chat: id, room: current.room, group: current.group, priority: 'medium' }))), tickets))
  node.update = chat => {
    current = chat
    heading.textContent = chat.title
    showLinked(summary, [chat.status || 'Unknown', chat.room || 'No room', chat.summary].filter(Boolean).join(' · '))
    const all = state.tickets.filter(t => t.chat === id)
    planTickets(tickets, all.filter(matches), all.length ? 'The filters hide ' + amount(all.length, 'ticket') : 'No tickets linked')
  }
  return node
}

const amount = (n, word) => n + ' ' + word + (n === 1 ? '' : 's')

function groupView(id) {
  const above = el('nav', 'above')
  above.setAttribute('aria-label', 'Parent groups')
  const heading = el('h1')
  const about = el('p', 'muted')
  const visuals = gallery()
  const subgroups = el('div', 'subgroups')
  const inside = el('h3', '', 'Subgroups')
  const chats = el('div')
  const tickets = el('div')
  let current
  // New work goes to the checked room, or else to the room that this group's work is in.
  const defaults = () => {
    const rooms = new Set([...current.tickets, ...current.chats, ...current.artifacts].map(item => item.room))
    return { room: onlyRoom() || (rooms.size === 1 ? [...rooms][0] : ''), group: id }
  }
  const actions = [button('+ Picture', () => visualEditor(true, {}, defaults())),
    button('+ Graph or table', () => visualEditor(false, {}, defaults())),
    ...id ? [button('+ Subgroup', () => editor('group', {}, { parent: id, color: findGroup(id).color }))] : [],
    button('+ Chat', () => editor('chat', {}, defaults())),
    button('+ Ticket', () => editor('ticket', {}, { ...defaults(), priority: 'medium' }), 'primary')]
  const node = el('div', 'overview', above, el('div', 'toolbar', ...id ? [el('code', '', id)] : [], heading, ...actions), about, visuals,
    inside, subgroups, el('h3', '', 'Planning chats'), chats, el('h3', '', 'Tickets'), tickets)
  node.update = g => {
    current = g
    const parents = lineage(id).slice(0, -1)
    above.hidden = !parents.length
    list(above, parents, byId, ({ id }) => {
      const open = button('', () => openPlan({ group: id }), 'plain')
      open.update = parent => open.textContent = parent.name
      return open
    })
    heading.textContent = g.name
    showLinked(about, g.description)
    visuals.update(g.artifacts)
    inside.hidden = !g.children.length
    list(subgroups, g.children, byId, ({ id }) => changed(button('', () => openPlan({ group: id }), 'subgroup'), c => [
      row(dot(c.color), el('b', '', c.name)), c.description,
      muted([amount(c.total.tickets, 'ticket'), amount(c.total.chats, 'chat'), amount(c.total.artifacts, 'visual')].join(' · '))
    ]))
    list(chats, g.chats, byId, ({ id }) => changed(button('', () => openPlan({ chat: id }), 'linked'), c => [
      row(el('span', 'tag', 'Chat'), el('code', '', c.id), muted([c.status || 'Unknown', c.room || 'No room', amount(c.message_count, 'message')].join(' · '))), el('b', '', c.title), c.summary
    ]), 'No chats in this group')
    planTickets(tickets, g.tickets, 'No tickets in this group')
  }
  return node
}

function openPlan(choice) {
  Object.assign(plan, { group: null, chat: null }, choice)
  if (plan.chat) reveal(state.chats.find(c => c.id === plan.chat).group)
  else if (plan.group) reveal(findGroup(plan.group).parent)
  redraw()
}

export function openItem(id) {
  const item = findItem(id)
  if (!item) report(id + ' does not exist')
  else if (state.tickets.includes(item)) editor('ticket', item)
  else {
    closePanel()
    unhide(item)
    openPlan({ chat: id })
  }
}

// The groups to show, each with its own contents that pass the filters and the totals of everything under it.
// A group shows when it has some, or when it is empty without the filters too, so that it can be filled.
function visibleGroups() {
  const parts = { tickets: state.tickets, chats: state.chats, artifacts: state.artifacts }
  const groups = [...state.groups, ungrouped].map(g => {
    const node = { ...g, children: [], total: {}, used: false }
    for (const [part, items] of Object.entries(parts)) {
      const all = items.filter(item => item.group === g.id)
      node[part] = all.filter(matches)
      node.total[part] = node[part].length
      node.used ||= all.length > 0
    }
    return node
  })
  const nodes = new Map(groups.map(g => [g.id, g]))
  const has = g => Object.values(g.total).some(Boolean)
  for (const g of [...groups].reverse()) {
    const parent = g.id && nodes.get(g.parent || null)
    if (!parent) continue
    for (const part in parts) parent.total[part] += g.total[part]
    parent.used ||= g.used
  }
  for (const g of groups) {
    const parent = g.id && nodes.get(g.parent || null)
    g.shown = !g.id || has(g) || !g.used && (!parent || parent.shown)
    if (parent && g.shown) parent.children.push(g)
  }
  return groups.filter(g => g.shown)
}

export function planning() {
  const groups = el('div')
  const planner = assistant('planner')
  const filter = filters(true)
  const sidebar = el('aside', '', filter, row(el('h3', '', 'Groups'),
    button('+', () => editor('group'), 'plain', 'Add group')), groups, planner)
  const area = el('div', 'chat-area')
  const view = el('div', 'planning', sidebar, area)
  let chat
  let current
  view.update = () => {
    filter.update()
    const here = visibleGroups()
    chat = state.chats.find(c => c.id === plan.chat && matches(c))
    current = here.find(g => g.id === (chat ? chat.group : plan.group))
      || here.find(g => g.tickets.length || g.chats.length || g.artifacts.length) || here[0]

    list(groups, here.filter(g => isShown(g.id)), byId, ({ id }) => {
      const line = groupLine(id, () => openPlan({ group: id }))
      const chats = el('div')
      const section = el('section', 'plan', line, chats)
      section.update = g => {
        line.update(g, g.total.tickets, !chat && g.id === current.id, g.children.length + g.chats.length > 0)
        chats.style.setProperty('--depth', g.depth || 0)
        list(chats, isFolded(id) ? [] : g.chats, byId, ({ id }) => {
          const name = el('span')
          const choose = button(el('span', 'tag', 'Chat'), () => openPlan({ chat: id }), 'plain')
          choose.append(name, el('code', 'muted', id))
          choose.update = item => {
            name.textContent = item.title
            choose.setAttribute('aria-pressed', String(item.id === chat?.id))
          }
          return choose
        })
      }
      return section
    })
    planner.update()
    const shown = chat ? chat.id : current.id
    if (area.shown !== shown) {
      area.shown = shown
      area.replaceChildren(chat ? chatView(chat.id) : groupView(current.id))
      area.querySelector('.detail')?.update()
    }
    area.firstChild.update(chat || current)
  }
  return view
}
