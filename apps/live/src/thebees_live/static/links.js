import { state } from './app.js'
import { el } from './ui.js'

const ID = /\b((?:PLAN|BEE)-\d+)\b/
export const isId = text => ID.exec(text)?.[0] === text
export const findItem = id => [...state.tickets, ...state.chats].find(item => item.id === id)

// The parts of a text, with each ticket and chat that it names as a link. An id that does not exist stays plain.
export function linked(text) {
  return String(text ?? '').split(ID).map(part => {
    const item = isId(part) && findItem(part)
    if (!item) return part
    const link = el('a', 'ref', part)
    link.href = '#' + part
    link.title = item.title
    return link
  })
}
// Show a text in a node that outlives it. Its links are only replaced when they change, so they keep the focus.
export function showLinked(node, text) {
  const parts = linked(text)
  const key = JSON.stringify(parts.map(part => part.title === undefined ? part : [part.textContent, part.title]))
  if (node.linkedKey === key) return
  node.linkedKey = key
  node.replaceChildren(...parts)
}
// Links to the items that some texts name, each once.
export function mentions(texts, self) {
  const found = texts.flatMap(linked).filter(part => part.href && part.textContent !== self)
  return [...new Map(found.map(link => [link.textContent, link])).values()]
}
