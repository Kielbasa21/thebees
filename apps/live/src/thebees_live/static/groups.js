import { state, redraw } from './app.js'
import { button } from './ui.js'

export const ungrouped = { id: '', name: 'Ungrouped', description: 'Work that no group covers yet.' }

// Groups arrive in tree order: a group, then everything under it.
export const findGroup = id => state.groups.find(g => g.id === id)
export function lineage(id) {
  const path = []
  for (let g = findGroup(id); g; g = findGroup(g.parent)) path.unshift(g)
  return path
}
// The ids of a group and everything under it.
export function family(id) {
  const ids = new Set([id])
  if (id) for (const g of state.groups) if (ids.has(g.parent)) ids.add(g.id)
  return ids
}
const paths = groups => groups.map(g => [g.id, lineage(g.id).map(p => p.name).join(' › ')])
export const groupOptions = () => [['', 'Ungrouped'], ...paths(state.groups)]
export function parentOptions(id) {
  const own = id ? family(id) : new Set()
  return [['', 'No parent'], ...paths(state.groups.filter(g => !own.has(g.id)))]
}

export function roomNames() {
  const names = [...state.resources.rooms.map(r => r.room).filter(name => name !== state.settings.desk_room),
    ...state.settings.tracked_rooms, ...[...state.tickets, ...state.chats, ...state.artifacts].map(item => item.room)]
  return [...new Set(names)].filter(Boolean).sort()
}

// Groups folded in the sidebars of the board and of planning.
let folded = []
try {
  const saved = JSON.parse(localStorage.getItem('thebees.groups'))
  if (Array.isArray(saved)) folded = saved
} catch { /* Storage is blocked or damaged: start with every group open. */ }
function fold(ids) {
  folded = ids
  try {
    localStorage.setItem('thebees.groups', JSON.stringify(ids))
  } catch { /* The choice still holds until the page reloads. */ }
}
export const isFolded = id => folded.includes(id)
export const isShown = id => !lineage(id).slice(0, -1).some(g => isFolded(g.id))
export function reveal(id) {
  const above = lineage(id).map(g => g.id)
  if (above.some(isFolded)) fold(folded.filter(other => !above.includes(other)))
}
export function foldButton(id) {
  const node = button('', () => {
    fold(isFolded(id) ? folded.filter(other => other !== id) : [...folded, id])
    redraw()
  }, 'plain fold')
  node.update = (name, foldable) => {
    node.classList.toggle('leaf', !foldable)
    node.disabled = !foldable
    node.textContent = isFolded(id) ? '▸' : '▾'
    node.setAttribute('aria-expanded', String(!isFolded(id)))
    node.setAttribute('aria-label', 'Contents of ' + name)
  }
  return node
}
