export const statuses = {
  backlog: 'Backlog', todo: 'To do', in_progress: 'In progress', review: 'Review', done: 'Done'
}
export const chatStatuses = { open: 'Open', planned: 'Planned', done: 'Done' }
export const priorities = ['low', 'medium', 'high', 'urgent']
export const colors = ['slate', 'blue', 'teal', 'green', 'amber', 'orange', 'red', 'pink', 'violet']
export const money = n => n == null ? '—' : '$' + Number(n).toFixed(2)
export const time = value => {
  if (!value) return '—'
  const date = new Date(typeof value === 'number' && value < 1e11 ? value * 1000 : value)
  return isNaN(date) ? String(value) : date.toLocaleString([], {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'
  })
}

export function el(tag, cls, ...children) {
  const node = document.createElement(tag)
  node.className = cls || ''
  node.append(...children)
  return node
}
export const row = (...items) => el('div', 'row', ...items)
export const muted = text => el('span', 'muted', text)
export const empty = text => el('p', 'empty', text)
export const dot = color => el('i', 'dot ' + (colors.includes(color) ? color : 'slate'))
export function button(text, click, cls = '', label = '') {
  const b = el('button', cls, text)
  b.type = 'button'
  b.onclick = click
  if (label) {
    b.title = label
    b.setAttribute('aria-label', label)
  }
  return b
}
export function input(label, type = 'text') {
  const field = el(type === 'textarea' ? type : 'input')
  if (type !== 'textarea') field.type = type
  field.placeholder = label
  field.setAttribute('aria-label', label)
  return field
}
export function select(label, values, value = '') {
  const field = el('select')
  field.setAttribute('aria-label', label)
  options(field, values, value)
  return field
}
export function options(field, values, value = field.value) {
  const pairs = values.map(v => Array.isArray(v) ? v : [v, v])
  if (value && !pairs.some(([id]) => id === value)) pairs.push([value, value])
  const key = JSON.stringify(pairs)
  if (field.choices !== key) {
    field.choices = key
    field.replaceChildren(...pairs.map(([id, label]) => new Option(label, id)))
  }
  if (value || pairs.some(([id]) => id === '')) field.value = value
  else field.selectedIndex = 0
}
export function form(label, send, ...children) {
  const submit = el('button', 'primary', label)
  const node = el('form', '', ...children, submit)
  node.onsubmit = async event => {
    event.preventDefault()
    if (submit.disabled) return
    submit.disabled = true
    try {
      await send(event.submitter)
    } finally {
      submit.disabled = false
    }
  }
  return node
}

// Retain each row and its controls across snapshots, including reordered lists.
export function list(parent, items, key, create, placeholder) {
  const old = new Map([...parent.children].map(node => [node.itemKey, node]))
  const focused = document.activeElement
  let next = parent.firstElementChild
  for (const item of items) {
    const id = key(item)
    const node = old.get(id) || create(item)
    old.delete(id)
    node.itemKey = id
    node.update?.(item)
    if (node !== next) {
      if (node.parentNode && parent.moveBefore) parent.moveBefore(node, next)
      else parent.insertBefore(node, next)
    }
    next = node.nextElementSibling
  }
  for (const node of old.values()) node.remove()
  if (focused !== document.activeElement && parent.contains(focused)) focused.focus({ preventScroll: true })
  if (!items.length && placeholder) parent.append(empty(placeholder))
}
export function changed(node, render) {
  let last
  node.update = item => {
    const key = JSON.stringify(item)
    if (key !== last) {
      node.replaceChildren(...render(item))
      last = key
    }
  }
  return node
}
