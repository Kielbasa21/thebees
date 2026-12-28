import { el, button, input, select, options, form, row, muted, dot, list, changed,
  empty, time, money, statuses, priorities, colors } from './ui.js'
import { state, act, panel, closePanel, detail, dragging, drag, redraw } from './app.js'
import { openRoom } from './monitor.js'

const byId = item => item.id
const groupOptions = groups => [['', 'Ungrouped'], ...groups.map(g => [g.id, g.name])]
const title = name => name[0].toUpperCase() + name.slice(1)
let group = null
let chatId

function editor(type, item = {}, defaults = {}) {
  const ticket = type === 'ticket'
  const isGroup = type.endsWith('group')
  const groups = ticket || type === 'group' ? state.groups : state.plan_groups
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
  if (type === 'group') field('color', colors)
  if (!isGroup) {
    field('group', groupOptions(groups))
    if (ticket || item.id) field('status', ticket ? Object.entries(statuses) : ['open', 'planned', 'done'])
  }
  if (ticket) {
    field('priority', priorities)
    field('assignee')
    field('room')
    field('chat', chatOptions(), 'Planning chat')
  }
  field(type === 'chat' ? 'summary' : 'description', 'textarea')
  if (ticket) {
    field('goal', 'textarea', 'Hopes to achieve')
    field('outcome', 'textarea', 'Achieved')
  }
  const id = item.id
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
  const body = panel(id && ticket ? id : (id ? 'Edit ' : 'New ') + type.replace('_', ' '), edit)
  Object.values(fields)[0].focus()
  if (!id) return
  const remove = button('Delete ' + type.replace('_', ' '), async () => {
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
      chatId = fields.chat.value
      closePanel()
      location.hash = 'planning'
      redraw()
    })
    links.append(roomLink, chatLink)
    function updateLinks() {
      roomLink.hidden = !fields.room.value
      chatLink.hidden = !fields.chat.value
    }
    fields.room.oninput = fields.chat.onchange = updateLinks
    updateLinks()
    const comment = input('Add a comment', 'textarea')
    comment.required = true
    const activity = detail('ticket', { id }, (node, { ticket }) => {
      for (const [key, field] of Object.entries(fields)) {
        if (document.activeElement === field || field.value !== initial[key]) continue
        if (key === 'group') options(field, groupOptions(state.groups), ticket.group)
        else if (key === 'chat') options(field, chatOptions(), ticket.chat)
        else if (field.value !== ticket[key]) field.value = ticket[key]
        initial[key] = field.value
      }
      updateLinks()
      list(node, ticket.activity.map((a, i) => ({ ...a, i })), a => a.i, () =>
        changed(el('article'), a => [
          muted(a.actor + ' · ' + time(a.at)),
          el('p', '', a.text || (a.field ? a.field + ': ' + a.old + ' → ' + a.new : a.kind))
        ]), 'No activity yet')
    })
    body.append(links, el('h3', '', 'Activity'), activity, form('Comment', async () => {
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
      el('code', 'owner', t.assignee || '—'))
  ])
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
  const quick = form('Add', async () => {
    const value = name.value
    if (await act('ticket_add', { title: value, status, group: group || '',
      priority: filters.priority.value || 'medium', assignee: filters.owner.value || '' })) {
      if (value === name.value) {
        name.value = ''
        quick.hidden = true
        add.focus()
      }
    }
  }, name, button('Cancel', () => quick.hidden = true))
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
    list(cards, filtered, byId, ticketCard, 'No tickets')
  }
  return node
}

export function board() {
  const groups = el('div')
  const tracker = assistant('tracker')
  const sidebar = el('aside', '', row(el('h3', '', 'Groups'),
    button('+', () => editor('group'), 'plain', 'Add group')), groups, tracker)
  const search = input('Search tickets', 'search')
  const owner = select('Assignee', [])
  const priority = select('Priority', [['', 'All priorities'], ...priorities])
  const heading = el('h1')
  const columns = el('div', 'columns', ...Object.entries(statuses).map(s => column(s, { owner, priority })))
  const view = el('div', 'board', sidebar, el('div', 'workspace',
    el('div', 'toolbar', heading, search, owner, priority,
      button('+ Ticket', () => editor('ticket', {}, { group: group || '', priority: 'medium' }), 'primary')), columns))
  view.update = () => {
    const categories = new Map(state.groups.map(g => [g.id, g]))
    if (group && !categories.has(group)) group = null
    const all = [{ id: null, name: 'All tickets', ticket_count: state.tickets.length },
      { id: '', name: 'Ungrouped', ticket_count: state.tickets.filter(t => !t.group).length }, ...state.groups]
    list(groups, all, byId, ({ id }) => {
      const choose = button('', () => {
        group = id
        view.update()
      }, 'plain')
      const line = el('div', 'group', choose)
      if (id) line.append(button('···', () => editor('group', state.groups.find(g => g.id === id)), 'plain', 'Edit group'))
      if (id !== null) dropZone(line, () => {
        line.classList.add('target')
        return ['ticket_update', { id: dragging, fields: { group: id } }]
      })
      line.update = g => {
        choose.title = [g.name, g.description].filter(Boolean).join(' · ')
        if (id) line.lastChild.setAttribute('aria-label', 'Edit group ' + g.name)
        choose.replaceChildren(dot(g.color), el('span', '', g.name), muted(g.ticket_count))
        choose.setAttribute('aria-pressed', String(group === id))
        if (group === id) heading.textContent = g.name
      }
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
  const conversation = el('section', 'conversation', row(heading,
    button('Edit chat', () => editor('chat', state.chats.find(c => c.id === id)))), summary, messages, composer)
  const node = el('div', 'chat', conversation, el('aside', '',
    row(el('h3', '', 'Linked tickets'), button('+ Ticket', () =>
      editor('ticket', {}, { chat: id, priority: 'medium' }))), linked))
  node.update = chat => {
    heading.textContent = chat.title
    summary.textContent = chat.status + (chat.summary ? ' · ' + chat.summary : '')
    list(linked, state.tickets.filter(t => t.chat === id), byId, t =>
      changed(button('', () => editor('ticket', state.tickets.find(item => item.id === t.id)), 'linked'),
        item => [
          row(el('code', '', item.id), muted(statuses[item.status])), el('b', '', item.title),
          el('h4', '', 'Hopes to achieve'), item.goal || 'No goal recorded',
          el('h4', '', 'Achieved'), item.outcome || (item.status === 'done' ? 'No outcome recorded' : 'Not finished yet')
        ]), 'No tickets linked')
  }
  return node
}

export function planning() {
  const groups = el('div')
  const planner = assistant('planner')
  const sidebar = el('aside', '', row(el('h3', '', 'Plans'),
    button('+ Group', () => editor('plan_group'))), groups, planner)
  const area = el('div', 'chat-area')
  const view = el('div', 'planning', sidebar, area)
  view.update = () => {
    const chat = state.chats.find(c => c.id === chatId) || state.chats[0]
    chatId = chat?.id
    list(groups, [...state.plan_groups, { id: '', name: 'Ungrouped' }], byId, ({ id }) => {
      const chats = el('div')
      const name = el('b')
      const header = row(name, button('+', () => editor('chat', {}, { group: id }), 'plain', 'New chat'))
      if (id) header.append(button('···', () =>
        editor('plan_group', state.plan_groups.find(g => g.id === id)), 'plain', 'Edit plan group'))
      const section = el('section', 'plan', header, chats)
      section.update = g => {
        name.textContent = g.name
        header.children[1].setAttribute('aria-label', 'New chat in ' + g.name)
        if (id) header.lastChild.setAttribute('aria-label', 'Edit plan group ' + g.name)
        list(chats, state.chats.filter(c => c.group === g.id), byId, c => {
          const choose = button('', () => {
            chatId = c.id
            view.update()
          }, 'plain')
          choose.update = item => {
            choose.textContent = item.title
            choose.setAttribute('aria-pressed', String(item.id === chatId))
          }
          return choose
        }, 'No chats')
      }
      return section
    })
    planner.update()
    if (!chat) {
      area.replaceChildren(empty('Create a chat using + beside a plan group.'))
      area.chatId = null
    } else {
      if (area.chatId !== chatId) {
        area.chatId = chatId
        area.replaceChildren(chatView(chatId))
        area.querySelector('.detail').update()
      }
      area.firstChild.update(chat)
    }
  }
  return view
}
