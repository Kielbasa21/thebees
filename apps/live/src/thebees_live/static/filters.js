import { redraw } from './app.js'
import { collapsible } from './monitor.js'
import { roomNames } from './groups.js'
import { el, input, list, statuses, chatStatuses } from './ui.js'

// The board and planning share these. They hold what is left out, so a new room shows until it is unchecked.
const hidden = { status: [], room: [] }
try {
  const saved = JSON.parse(localStorage.getItem('thebees.filters'))
  for (const kind in hidden) if (Array.isArray(saved?.[kind])) hidden[kind] = saved[kind]
} catch { /* Storage is blocked or damaged: show everything. */ }
function hide(kind, values) {
  hidden[kind] = values
  try {
    localStorage.setItem('thebees.filters', JSON.stringify(hidden))
  } catch { /* The choice still holds until the page reloads. */ }
}

// An item's value for a filter. '' stands for unknown: visuals, for one, have no status.
export const valueOf = {
  status: item => Object.hasOwn(statuses, item.status) || Object.hasOwn(chatStatuses, item.status) ? item.status : '',
  room: item => item.room || ''
}
export const isOn = (kind, value) => !hidden[kind].includes(value)
export const matches = item => Object.keys(hidden).every(kind => isOn(kind, valueOf[kind](item)))
// Check what an item needs to show.
export function unhide(item) {
  for (const kind in hidden) {
    const value = valueOf[kind](item)
    if (!isOn(kind, value)) hide(kind, hidden[kind].filter(other => other !== value))
  }
}
// The room for new work, when only one is checked.
export function onlyRoom() {
  const rooms = roomNames().filter(room => isOn('room', room))
  return rooms.length === 1 ? rooms[0] : ''
}

function section(kind, label, choices) {
  const box = el('fieldset', 'filter')
  box.setAttribute('aria-label', label + ' to show')
  const toggle = collapsible('filter.' + kind, box)
  const all = input('Show every ' + label.toLowerCase(), 'checkbox')
  all.onchange = () => {
    const values = choices().map(([value]) => value)
    hide(kind, [...hidden[kind].filter(value => !values.includes(value)), ...all.checked ? [] : values])
    redraw()
  }
  const checks = el('div')
  box.append(el('label', 'row', all, 'All'), checks)
  const node = el('div', 'filters', el('h3', '', toggle), box)
  node.update = () => {
    const items = choices()
    const on = items.filter(([value]) => isOn(kind, value)).length
    toggle.textContent = label + (on < items.length ? ' · ' + on + ' of ' + items.length : '')
    all.checked = on === items.length
    all.indeterminate = on > 0 && on < items.length
    list(checks, items, ([value]) => value, ([value, name]) => {
      const check = input('Show ' + name, 'checkbox')
      check.onchange = () => {
        hide(kind, [...hidden[kind].filter(other => other !== value), ...check.checked ? [] : [value]])
        redraw()
      }
      const line = el('label', 'row', check, name)
      line.update = () => check.checked = isOn(kind, value)
      return line
    })
  }
  return node
}

export function filters(withChats) {
  const status = section('status', 'Status', () =>
    [...Object.entries(statuses), ...withChats ? [['open', 'Open chat'], ['planned', 'Planned chat']] : [], ['', 'Unknown']])
  const room = section('room', 'Room', () => [...roomNames().map(name => [name, name]), ['', 'Unknown']])
  const node = el('div', '', status, room)
  node.update = () => {
    status.update()
    room.update()
  }
  return node
}
