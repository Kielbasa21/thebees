import { state, detail, panel } from './app.js'
import { collapsible, openWorker } from './monitor.js'
import { roles } from './roles.js'
import { el, row, button, input, select, options, list, changed, muted, empty, time } from './ui.js'

const bytes = n => {
  if (n == null) return ''
  if (n < 1024) return n + ' B'
  if (n < 1024 * 1024) return (n / 1024).toFixed(0) + ' KB'
  return (n / (1024 * 1024)).toFixed(1) + ' MB'
}

const stateClass = s => ({ working: 'ok', blocked: 'danger' }[s] || '')

function thumbBox(fallback, lazy = true) {
  const img = el('img')
  if (lazy) img.loading = 'lazy'
  const emptyLabel = muted(fallback)
  const box = el('div', 'art-thumb empty-thumb', emptyLabel)
  let shownSrc = ''
  box.update = item => {
    if (!item) {
      if (shownSrc || img.parentNode === box) {
        shownSrc = ''
        box.classList.add('empty-thumb')
        box.replaceChildren(emptyLabel)
      }
      return
    }
    box.classList.remove('empty-thumb')
    if (img.parentNode !== box) box.replaceChildren(img)
    if (shownSrc !== item.src) {
      shownSrc = item.src
      img.src = item.src
    }
    if (img.alt !== item.name) img.alt = item.name
  }
  return box
}

function openLightbox(items, startIndex) {
  let idx = startIndex
  const img = el('img', 'art-full')
  const openRaw = el('a', 'button-link', 'Open file')
  openRaw.target = '_blank'
  openRaw.rel = 'noopener'
  const caption = el('p', 'muted')
  const counter = muted('')
  const prev = button('← Previous', () => show(idx - 1))
  const next = button('Next →', () => show(idx + 1))
  const bar = row(prev, next, counter, openRaw)
  const frame = el('div', 'art-stage', img)
  const node = el('div', 'art-viewer', frame, caption, bar)
  const titleNode = () => document.querySelector('dialog #heading')

  function show(nextIdx) {
    idx = (nextIdx + items.length) % items.length
    const item = items[idx]
    img.src = item.src
    img.alt = item.name
    openRaw.href = item.src
    const h = titleNode()
    if (h) h.textContent = item.name
    const parts = [
      item.path,
      bytes(item.size),
      time(item.mtime_ms),
      item.is_source && 'Reference source',
      item.hidden_versions ? `+${item.hidden_versions} older version${item.hidden_versions === 1 ? '' : 's'} hidden` : '',
      !item.is_latest && 'Older version'
    ].filter(Boolean)
    caption.textContent = parts.join(' · ')
    counter.textContent = `${idx + 1} / ${items.length}`
    prev.disabled = next.disabled = items.length <= 1
  }

  const onKey = event => {
    if (!node.isConnected) {
      window.removeEventListener('keydown', onKey)
      return
    }
    if (event.key === 'ArrowLeft') {
      event.preventDefault()
      show(idx - 1)
    } else if (event.key === 'ArrowRight') {
      event.preventDefault()
      show(idx + 1)
    }
  }
  window.addEventListener('keydown', onKey)
  panel(items[idx].name, node)
  show(idx)
}

function agentCard(onOpen, lazy = true) {
  let current
  const thumb = thumbBox('Waiting for renders', lazy)
  const meta = changed(el('div', 'art-card-body'), agent => {
    const pieces = agent.item_count === 1 ? '1 piece' : `${agent.item_count} pieces`
    const subtitle = agent.track || agent.doing || 'Art agent'
    const doing = agent.active && agent.doing && agent.doing !== agent.track
      ? [el('p', 'art-doing muted', agent.doing)]
      : []
    const fileRow = agent.latest
      ? row(el('code', '', agent.latest.name), muted(time(agent.latest.mtime_ms)))
      : row(muted(agent.art_dirs.length ? agent.art_dirs.join(', ') : 'No art files yet'))
    return [
      row(
        el('b', '', agent.agent),
        el('span', 'tag ' + stateClass(agent.state), agent.state),
        muted(pieces)
      ),
      el('p', 'art-track', subtitle),
      ...doing,
      fileRow,
      muted([agent.room, agent.model].filter(Boolean).join(' · '))
    ]
  })
  const card = el('article', 'art-card', el('div', 'art-card-inner', thumb, meta))
  card.tabIndex = 0
  card.setAttribute('role', 'button')
  const open = () => current && onOpen(current.room, current.agent)
  card.onclick = open
  card.onkeydown = event => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      open()
    }
  }
  card.update = agent => {
    current = agent
    card.setAttribute('aria-label', `${agent.agent} (${agent.state}), ${agent.item_count} pieces`)
    thumb.update(agent.latest)
    meta.update(agent)
  }
  return card
}

function catalogTile(getItems) {
  let current
  const thumb = thumbBox('Unavailable', true)
  const meta = changed(el('div', 'catalog-meta'), item => {
    const badges = [
      item.fresh && el('span', 'tag ok', 'Updated'),
      item.is_source && el('span', 'tag', 'Source'),
      item.hidden_versions ? el('span', 'tag', `+${item.hidden_versions} older`) : null,
      !item.is_latest && el('span', 'tag', 'Older')
    ].filter(Boolean)
    return [
      row(el('b', '', item.name), ...badges),
      row(muted(item.dir || '.'), muted([bytes(item.size), time(item.mtime_ms)].filter(Boolean).join(' · ')))
    ]
  })
  const tile = el('figure', 'catalog-item', el('div', 'catalog-inner', thumb, meta))
  tile.tabIndex = 0
  tile.setAttribute('role', 'button')
  const inspect = () => {
    const items = getItems()
    const index = items.findIndex(one => one.path === current?.path)
    if (index >= 0) openLightbox(items, index)
  }
  tile.onclick = inspect
  tile.onkeydown = event => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      inspect()
    }
  }
  tile.update = item => {
    current = item
    tile.classList.toggle('older-item', !item.is_latest)
    tile.setAttribute('aria-label', `Inspect ${item.name}`)
    thumb.update(item)
    meta.update(item)
  }
  return tile
}

function agentCatalogView(room, agent, onBack) {
  let showAll = false
  let currentItems = []
  const back = button('← Active Review', onBack)
  const heading = el('h1', '', agent)
  const statusTag = el('span', 'tag')
  const roomModel = muted(room)
  const logBtn = button('Log & posts', () => openWorker(room, agent))
  const allBox = input('Show older versions', 'checkbox')
  const allText = el('span', '', 'Show older versions')
  const allWrap = el('label', 'row older-toggle', allBox, allText)
  allWrap.hidden = true

  const header = el('div', 'toolbar review-head', back, heading, statusTag, roomModel, allWrap, logBtn)
  const summary = el('div', 'review-summary')
  const grid = el('div', 'catalog-grid')
  const slot = el('div', 'catalog-slot')

  let loader
  function mountLoader() {
    const params = showAll ? { room, agent, all: '1' } : { room, agent }
    loader = detail('art-catalog', params, (host, data) => {
      const info = data.agent
      currentItems = data.items || []
      heading.textContent = info.agent
      statusTag.textContent = info.state
      statusTag.className = 'tag ' + stateClass(info.state)
      roomModel.textContent = [info.room, info.model].filter(Boolean).join(' · ')
      const hiddenCount = data.hidden_count || 0
      allWrap.hidden = !hiddenCount && !showAll
      allText.textContent = hiddenCount
        ? `Show older versions (${hiddenCount})`
        : 'Show older versions'

      const metaLines = [
        info.track && el('p', 'art-track', info.track),
        info.active && info.doing && info.doing !== info.track && el('p', 'muted', info.doing),
        el('p', 'muted', [
          info.art_dirs?.length ? 'Folder: ' + info.art_dirs.join(', ') : 'No art folder detected',
          `${currentItems.length} ${currentItems.length === 1 ? 'piece' : 'pieces'}${showAll ? ' (all versions)' : ' (latest versions)'}`
        ].join(' · '))
      ].filter(Boolean)
      summary.replaceChildren(...metaLines)
      list(
        grid,
        currentItems,
        item => item.path,
        () => catalogTile(() => currentItems),
        'No art files found for this agent yet'
      )
      if (grid.parentNode !== host) host.replaceChildren(summary, grid)
    })
    slot.replaceChildren(loader)
    loader.update()
  }

  allBox.onchange = () => {
    showAll = allBox.checked
    mountLoader()
  }

  const node = el('div', 'monitor review-page', header, slot)
  mountLoader()
  node.update = () => loader?.update()
  return node
}

export function review() {
  const search = input('Filter agents or files', 'search')
  const roomFilter = select('Room', [['', 'All rooms']])
  const counts = muted('')
  const toolbar = el('div', 'toolbar', el('h1', '', 'Active Review'), counts, search, roomFilter)

  const activeGrid = el('div', 'art-grid')
  const activeEmpty = empty('')
  const retiredGrid = el('div', 'art-grid')
  const retiredBody = el('div', 'retired-body', retiredGrid)
  const retiredToggle = collapsible('review.retired', retiredBody, false)
  const retiredSection = el('section', 'retired-review', el('h3', '', retiredToggle), retiredBody)

  const overview = el('div', 'monitor review-page', toolbar, activeGrid, activeEmpty, retiredSection)
  const pane = el('div', '', overview)
  const rolesPage = roles()
  const tabs = ['Art', 'Roles'].map(name => button(name, () => show(name)))
  const root = el('div', 'review-root', el('div', 'subtabs', ...tabs), pane, rolesPage)
  function show(name) {
    for (const tab of tabs) tab.setAttribute('aria-pressed', String(tab.textContent === name))
    rolesPage.hidden = name !== 'Roles'
    pane.hidden = !rolesPage.hidden
    draw()
  }

  let selected = null
  let catalogNode = null
  let autoOpenedRetired = false

  function openAgent(room, agent) {
    selected = { room, agent }
    catalogNode = agentCatalogView(room, agent, () => {
      selected = null
      catalogNode = null
      pane.replaceChildren(overview)
      draw()
    })
    pane.replaceChildren(catalogNode)
    root.scrollTo({ top: 0 })
  }

  function draw() {
    if (!rolesPage.hidden) {
      rolesPage.update()
      return
    }
    if (selected && catalogNode) {
      catalogNode.update()
      return
    }
    const agents = state.art_review?.agents || []
    const rooms = [...new Set(agents.map(a => a.room).filter(Boolean))].sort()
    options(roomFilter, [['', 'All rooms'], ...rooms])
    roomFilter.hidden = rooms.length <= 1

    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean)
    const matches = agent => (!roomFilter.value || agent.room === roomFilter.value) && words.every(word => [
      agent.agent, agent.room, agent.track, agent.doing, agent.model,
      agent.latest?.name || '', ...(agent.art_dirs || [])
    ].join(' ').toLowerCase().includes(word))

    const allActive = agents.filter(a => a.active)
    const allRetired = agents.filter(a => !a.active)
    const active = allActive.filter(matches)
    const retired = allRetired.filter(matches)

    counts.textContent = allRetired.length
      ? `${allActive.length} active · ${allRetired.length} retired`
      : `${allActive.length} active`

    list(activeGrid, active, a => `${a.room}:${a.agent}`, () => agentCard(openAgent, false))
    activeGrid.hidden = !active.length
    activeEmpty.hidden = active.length > 0
    if (!active.length) {
      activeEmpty.textContent = allActive.length
        ? 'No active art agents match this filter.'
        : allRetired.length
          ? 'No art agents are working right now. Showing past art agents below.'
          : 'No art agents yet. Agents with role artist or visual appear here with their latest renders.'
    }

    retiredSection.hidden = !allRetired.length
    if (allRetired.length) {
      if (!allActive.length && !autoOpenedRetired) {
        autoOpenedRetired = true
        retiredBody.hidden = false
        retiredToggle.setAttribute('aria-expanded', 'true')
      }
      const label = retired.length < allRetired.length
        ? `${retired.length} of ${allRetired.length}`
        : String(allRetired.length)
      retiredToggle.textContent = `Retired art agents · ${label}`
      list(
        retiredGrid,
        retired,
        a => `${a.room}:${a.agent}`,
        () => agentCard(openAgent),
        'No retired art agents match this filter'
      )
    }
  }

  search.oninput = draw
  roomFilter.onchange = draw
  root.update = draw
  show('Art')
  return root
}
