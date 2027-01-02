import { el, row, button, empty } from './ui.js'
import { board, planning, openItem } from './work.js'
import { machines, resources } from './monitor.js'
import { builds } from './builds.js'
import { review } from './review.js'
import { isId } from './links.js'

const main = document.querySelector('main')
const dialog = document.querySelector('dialog')
const error = document.querySelector('#error')
const connection = document.querySelector('#connection')
const mock = new URLSearchParams(location.search).get('mock') === '1' && import('./dev/mock.js')
const views = { board, planning, builds, review, machines, resources }
const titles = { review: 'Active Review' }
export let state
export let dragging
let current, live, redisError, refreshId = 0

export function report(message) {
  error.hidden = false
  error.replaceChildren(message, button('Dismiss', () => error.hidden = true))
  const container = dialog.open ? dialog : document.body
  container.append(error)
}
async function request(path, params = {}, body) {
  if (mock) return (await mock).request(path, params, body)
  const query = new URLSearchParams(params).toString()
  const url = '/api/' + path + (query ? '?' + query : '')
  const response = await fetch(url, body ? {
    method: 'POST', body: JSON.stringify(body), headers: {
      'Content-Type': 'application/json',
      'X-Live-Token': document.querySelector('[name=live-token]').content
    }
  } : { cache: 'no-store', signal: AbortSignal.timeout(15000) })
  const result = await response.json()
  if (!response.ok || !result.ok) throw Error(result.error || response.statusText)
  return result
}
export async function act(action, args) {
  try {
    await request('action', {}, { action, ...args })
  } catch (e) {
    report(e.message)
    return false
  }
  await refresh()
  return true
}

export function panel(title, ...content) {
  error.hidden = true
  const heading = el('h2', '', title)
  heading.id = 'heading'
  const body = el('div', 'panel-body', ...content)
  dialog.replaceChildren(row(heading, button('×', closePanel, '', 'Close panel')), body)
  if (!dialog.open) dialog.showModal()
  dialog.scrollTop = 0
  return body
}
export function closePanel() {
  dialog.close()
  dialog.replaceChildren()
}
dialog.oncancel = event => {
  event.preventDefault()
  closePanel()
}
dialog.onclick = e => {
  if (e.target !== dialog) return
  const r = dialog.getBoundingClientRect()
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) closePanel()
}

// One request at a time per open detail. Coalesce snapshots while it is loading.
export function detail(path, params, render) {
  const content = el('div')
  const notice = empty('Loading…')
  const node = el('div', '', notice, content)
  let busy, pending, last
  node.update = async () => {
    if (busy) {
      pending = true
      return
    }
    busy = true
    try {
      const data = await request(path, params)
      if (!node.isConnected) return
      notice.hidden = true
      const key = JSON.stringify(data)
      if (last !== key) render(content, data)
      last = key
    } catch (e) {
      notice.hidden = false
      notice.replaceChildren(e.message, button('Retry', node.update))
    } finally {
      busy = false
      if (pending && node.isConnected) {
        pending = false
        node.update()
      }
    }
  }
  node.className = 'detail'
  return node
}
export function drag(id) {
  dragging = id
  if (!id) redraw()
}
export function redraw() {
  if (!state || dragging) return
  const tab = location.hash.slice(1)
  if (isId(tab)) {
    // The address of a chat or a ticket: show its tab, then open it.
    history.replaceState(null, '', '#' + (tab.startsWith('PLAN') ? 'planning' : current || 'board'))
    redraw()
    openItem(tab)
    return
  }
  const name = Object.hasOwn(views, tab) ? tab : 'board'
  if (current !== name) {
    closePanel()
    current = name
    for (const a of document.links) {
      if (a.hash === '#' + name) a.setAttribute('aria-current', 'page')
      else a.removeAttribute('aria-current')
    }
    document.title = 'thebees · ' + (titles[name] || name)
    main.replaceChildren(views[name]())
  }
  main.firstChild.update()
}
window.onhashchange = redraw

function status(message) {
  const issue = message || redisError || (live === false && 'Disconnected · retrying…')
  connection.textContent = issue || (mock ? 'Mock' : live ? 'Live' : 'Connecting…')
  connection.className = issue ? 'warn' : 'online'
}
function receive(data) {
  refreshId++
  redisError = data.redis_available ? '' : 'Redis down · ' + data.redis_error
  status()
  if (redisError) {
    if (!state) main.replaceChildren(empty(redisError), button('Retry', refresh))
    return
  }
  state = data
  redraw()
  document.querySelectorAll('.detail').forEach(node => node.update())
}
async function refresh() {
  const id = ++refreshId
  try {
    const data = await request('state')
    if (id === refreshId) receive(data)
  } catch (e) {
    if (id !== refreshId) return
    status('Disconnected · ' + e.message)
    if (!state) main.replaceChildren(empty(e.message), button('Retry', refresh))
  }
}
refresh()
function connect() {
  const events = new EventSource('/api/events')
  events.onopen = () => {
    if (live === false) refresh()
    live = true
    status()
  }
  events.addEventListener('state', e => {
    try {
      receive(JSON.parse(e.data))
    } catch (err) {
      status('Update failed · ' + err.message)
    }
  })
  events.onerror = () => {
    live = false
    status('Disconnected · retrying…')
    if (events.readyState === EventSource.CLOSED) setTimeout(connect, 5000)
  }
}
if (!mock) connect()
