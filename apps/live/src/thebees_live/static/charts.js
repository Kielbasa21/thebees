import { el } from './ui.js'
import { linked } from './links.js'

const ruler = document.createElement('canvas').getContext('2d')
const measure = text => {
  ruler.font = '11px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
  return ruler.measureText(text).width
}
function fit(text, width) {
  if (measure(text) <= width) return text
  let end = text.length
  while (end > 1 && measure(text.slice(0, end) + '…') > width) end--
  return text.slice(0, end).trimEnd() + '…'
}
const full = n => n == null ? '—' : n.toLocaleString([], { maximumFractionDigits: 6 })
const short = n => Math.abs(n) < 10000 ? full(n) : n.toLocaleString([], { notation: 'compact', maximumFractionDigits: 1 })

function svg(tag, attributes = {}, ...children) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag)
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value)
  node.append(...children)
  return node
}
const text = (x, y, words, more) => svg('text', { x, y, ...more }, words)
const grid = (x1, y1, x2, y2, cls = 'grid') => svg('line', { x1, y1, x2, y2, class: cls })
const key = i => el('i', 'key s' + i)

function scale(series, zero, count) {
  const values = series.flatMap(s => s.values).filter(v => v != null)
  let low = Math.min(...values)
  let high = Math.max(...values)
  // A line may start above zero when its changes would look flat otherwise; a bar may not.
  if (zero || low < 0 || low < high / 2) low = Math.min(low, 0)
  if (zero || high < 0) high = Math.max(high, 0)
  if (low === high) high = low + 1
  const rough = (high - low) / count
  const power = 10 ** Math.floor(Math.log10(rough))
  const step = power * [1, 2, 5, 10].find(n => n * power >= rough * .999)
  const first = Math.floor(low / step + 1e-9)
  const last = Math.ceil(high / step - 1e-9)
  const ticks = Array.from({ length: last - first + 1 }, (_, i) => Number(((first + i) * step).toPrecision(12)))
  const start = ticks[0]
  const span = ticks.at(-1) - start
  return { ticks, at: value => (value - start) / span }
}

// Each drawing returns its SVG, where the tooltip goes for each label, and which label is under the pointer.
function bars({ labels, series }, width) {
  const thick = series.length === 1 ? 18 : series.length < 4 ? 12 : 8
  const step = series.length * (thick + 2) + 12
  const left = Math.min(width * .38, Math.max(...labels.map(measure)) + 10)
  const { ticks, at } = scale(series, true, Math.max(2, Math.min(6, width / 110)))
  const values = series.length === 1
  const right = values ? 12 + Math.max(...series[0].values.map(v => v == null ? 0 : measure(short(v)))) : 14
  const x = value => left + at(value) * (width - left - right)
  const bottom = labels.length * step
  const node = svg('svg', { width, height: bottom + 22 })
  for (const tick of ticks) node.append(grid(x(tick), 0, x(tick), bottom, tick ? 'grid' : 'axis'),
    text(x(tick), bottom + 15, short(tick), { 'text-anchor': 'middle' }))
  const focus = svg('rect', { class: 'focus', width, height: step, visibility: 'hidden' })
  node.append(focus)
  labels.forEach((label, row) => {
    const top = row * step
    node.append(text(left - 8, top + step / 2 + 4, fit(label, left - 8), { 'text-anchor': 'end', class: 'ink' }))
    series.forEach((one, i) => {
      const value = one.values[row]
      if (value == null) return
      const y = top + 7 + i * (thick + 2)
      const length = x(value) - x(0)
      const r = Math.min(4, Math.abs(length)) * Math.sign(length)
      node.append(svg('path', { class: 's' + i, fill: 'currentColor', d: `M${x(0)} ${y}h${length - r}q${r} 0 ${r} ${Math.abs(r)}` +
        `v${thick - 2 * Math.abs(r)}q0 ${Math.abs(r)} ${-r} ${Math.abs(r)}H${x(0)}Z` }))
      if (values) node.append(text(Math.max(x(value), x(0)) + 6, y + thick / 2 + 4, short(value), { class: 'ink' }))
    })
  })
  return { node, step, find: (_, y) => Math.floor(y / step), show(row) {
    focus.setAttribute('visibility', row == null ? 'hidden' : 'visible')
    if (row == null) return
    focus.setAttribute('y', row * step)
    return [left + 20, (row + 1) * step]
  } }
}

function lines({ labels, series }, width) {
  const height = 220
  const bottom = height - 24
  const { ticks, at } = scale(series, false, 5)
  const left = Math.max(...ticks.map(t => measure(short(t)))) + 10
  const ends = series.map((one, i) => {
    const last = one.values.findLastIndex(v => v != null)
    return { i, last, name: one.name, y: last < 0 ? 0 : 8 + (1 - at(one.values[last])) * (bottom - 8) }
  }).filter(end => end.last >= 0)
  const heights = ends.map(end => end.y).sort((a, b) => a - b)
  const named = ends.length > 1 && ends.length < 5 && width > 380 && ends.every(end => end.last === labels.length - 1) &&
    heights.every((y, i) => !i || y - heights[i - 1] >= 14)
  const right = named ? Math.min(width * .25, Math.max(...ends.map(end => measure(end.name))) + 14) : 14
  const room = width - left - right
  const x = i => left + (labels.length > 1 ? i / (labels.length - 1) : .5) * room
  const y = value => 8 + (1 - at(value)) * (bottom - 8)
  const node = svg('svg', { width, height })
  for (const tick of ticks) node.append(grid(left, y(tick), width - right, y(tick), tick === ticks[0] ? 'axis' : 'grid'),
    text(left - 8, y(tick) + 4, short(tick), { 'text-anchor': 'end' }))
  const widest = Math.min(110, Math.max(...labels.map(measure))) + 14
  const every = Math.max(1, Math.ceil(labels.length * widest / room))
  labels.forEach((label, i) => {
    if (i % every) return
    const half = measure(fit(label, 110)) / 2
    node.append(text(Math.max(half, Math.min(width - half, x(i))), height - 6, fit(label, 110), { 'text-anchor': 'middle' }))
  })
  const cross = grid(0, 8, 0, bottom, 'cross')
  cross.setAttribute('visibility', 'hidden')
  node.append(cross)
  series.forEach((one, i) => {
    let path = ''
    one.values.forEach((value, n) => {
      if (value == null) return
      const joined = one.values[n - 1] != null
      path += (joined ? 'L' : 'M') + x(n) + ' ' + y(value)
      if (!joined && one.values[n + 1] == null) node.append(svg('circle', { class: 's' + i, cx: x(n), cy: y(value), r: 3, fill: 'currentColor' }))
    })
    node.append(svg('path', { class: 'line s' + i, d: path }))
  })
  for (const end of ends) {
    node.append(svg('circle', { class: 'marker-ring s' + end.i, cx: x(end.last), cy: end.y, r: 4 }))
    if (named) node.append(text(x(end.last) + 9, end.y + 4, fit(end.name, right - 10), { class: 'ink' }))
  }
  const points = series.map((_, i) => svg('circle', { class: 'marker-ring s' + i, r: 4, visibility: 'hidden' }))
  node.append(...points)
  return { node, find: at => Math.round((at - left) / room * (labels.length - 1)), show(n) {
    cross.setAttribute('visibility', n == null ? 'hidden' : 'visible')
    points.forEach((point, i) => {
      const value = n == null ? null : series[i].values[n]
      point.setAttribute('visibility', value == null ? 'hidden' : 'visible')
      if (value == null) return
      point.setAttribute('cx', x(n))
      point.setAttribute('cy', y(value))
    })
    if (n == null) return
    cross.setAttribute('x1', x(n))
    cross.setAttribute('x2', x(n))
    return [x(n) + 12, 12]
  } }
}

const BOX = 148
const LINE = 15
function wrap(name) {
  const rows = ['']
  for (const word of name.split(/\s+/)) {
    const longer = (rows.at(-1) + ' ' + word).trim()
    if (rows.at(-1) && measure(longer) > BOX - 20) rows.push(word)
    else rows[rows.length - 1] = longer
  }
  if (rows.length > 3) rows.splice(2, rows.length, rows.slice(2).join(' '))
  return rows.map(words => fit(words, BOX - 20))
}

// Boxes in layers from top to bottom. Arrows that close a loop run up the right side.
function diagram({ nodes, edges }) {
  const out = nodes.map(() => [])
  edges.forEach((edge, i) => out[edge.from].push(i))
  const seen = nodes.map(() => 0)
  const order = []
  const back = new Set()
  function visit(n) {
    seen[n] = 1
    for (const i of out[n]) {
      const { to } = edges[i]
      if (seen[to] === 1) back.add(i)
      else if (!seen[to]) visit(to)
    }
    seen[n] = 2
    order.unshift(n)
  }
  const entered = new Set(edges.map(e => e.to))
  nodes.forEach((_, n) => entered.has(n) || seen[n] || visit(n))
  nodes.forEach((_, n) => seen[n] || visit(n))
  const depth = nodes.map(() => 0)
  for (const n of order) for (const i of out[n]) {
    if (!back.has(i)) depth[edges[i].to] = Math.max(depth[edges[i].to], depth[n] + 1)
  }

  // An arrow that skips layers holds a narrow place in each of them, so it does not cross a box.
  const layers = Array.from({ length: Math.max(...depth) + 1 }, () => [])
  const places = nodes.map((name, n) => ({ rows: wrap(name), width: BOX, near: [], depth: depth[n], name }))
  places.forEach(place => layers[place.depth].push(place))
  // A box that points at itself needs room on its right for the loop and its label.
  edges.forEach(e => {
    if (e.from === e.to) places[e.from].width = Math.max(places[e.from].width, BOX + 2 * (24 + measure(e.label)))
  })
  const routes = edges.map((edge, i) => {
    if (back.has(i)) return null
    const route = [places[edge.from]]
    for (let d = depth[edge.from] + 1; d < depth[edge.to]; d++) {
      const place = { width: 16, near: [], depth: d }
      layers[d].push(place)
      route.push(place)
    }
    route.push(places[edge.to])
    route.slice(1).forEach((place, n) => {
      place.near.push(route[n])
      route[n].near.push(place)
    })
    return route
  })
  const gap = 24
  const widths = layers.map(layer => layer.reduce((sum, p) => sum + p.width + gap, -gap))
  const middle = Math.max(...widths) / 2
  const arrange = () => layers.forEach((layer, d) => {
    let x = middle - widths[d] / 2
    for (const place of layer) {
      place.x = x + place.width / 2
      x += place.width + gap
    }
  })
  arrange()
  for (let sweep = 0; sweep < 6; sweep++) {
    for (const layer of sweep % 2 ? [...layers].reverse() : layers) {
      for (const place of layer) {
        const near = place.near.filter(p => sweep % 2 ? p.depth > place.depth : p.depth < place.depth)
        place.pull = near.length ? near.reduce((sum, p) => sum + p.x, 0) / near.length : place.x
      }
      layer.sort((a, b) => a.pull - b.pull)
      arrange()
    }
  }

  const labelled = edges.some(e => e.label)
  const returns = edges.filter((e, i) => back.has(i) && e.from !== e.to)
  const covered = place => layers[place.depth].some(p => p.rows && p.x > place.x)
  let y = returns.some(e => !depth[e.to] && covered(places[e.to])) ? 20 : 2
  for (const layer of layers) {
    const height = 18 + LINE * Math.max(...layer.map(p => p.rows?.length || 1))
    for (const place of layer) Object.assign(place, { top: y, bottom: y + height })
    y += height + (labelled ? 46 : 34)
  }
  const side = returns.length ? 14 + returns.length * 14 + Math.max(...returns.map(e => measure(e.label))) : 0
  const width = middle * 2 + side + 4
  const node = svg('svg', { width, height: layers.at(-1)[0].bottom + (returns.length ? 14 : 2) })
  const words = []
  function arrow(d, tip, turn) {
    node.append(svg('path', { class: 'arrow', d }), svg('path', { class: 'tip', d: 'M0 0l-4.5 -8h9Z',
      transform: `translate(${tip}) rotate(${turn})` }))
  }
  let loop = 0
  edges.forEach((edge, i) => {
    const route = routes[i]
    if (!route) {
      const from = places[edge.from]
      const to = places[edge.to]
      if (from === to) {
        const x = from.x + BOX / 2
        const low = from.bottom - 8
        const high = from.top + 9
        arrow(`M${x} ${low}C${x + 22} ${low} ${x + 22} ${high} ${x + 7} ${high}`, x + ' ' + high, 90)
        words.push([x + 20, (low + high) / 2 + 4, edge.label, 'start'])
        return
      }
      // It runs up a rail on the right, and goes between the layers where another box is in the way.
      const rail = middle * 2 + 14 * ++loop
      const start = covered(from) ? `M${from.x + 24} ${from.bottom}v4q0 6 6 6` : `M${from.x + BOX / 2} ${from.bottom - 9}`
      const y1 = covered(from) ? from.bottom + 10 : from.bottom - 9
      const y2 = covered(to) ? to.top - 16 : to.top + 9
      const end = covered(to) ? `H${to.x + 30}q-6 0 -6 6v3` : `H${to.x + BOX / 2 + 7}`
      arrow(`${start}H${rail - 6}q6 0 6 -6V${y2 + 6}q0 -6 -6 -6${end}`,
        covered(to) ? to.x + 24 + ' ' + to.top : to.x + BOX / 2 + ' ' + y2, covered(to) ? 0 : 90)
      words.push([rail + 5, (y1 + y2) / 2 + 4, edge.label, 'start'])
      return
    }
    const last = route.at(-1)
    let d = `M${route[0].x} ${route[0].bottom}`
    for (let n = 1; n < route.length; n++) {
      const start = route[n - 1].bottom
      const end = route[n].top - (route[n] === last ? 7 : 0)
      const half = (start + end) / 2
      d += `C${route[n - 1].x} ${half} ${route[n].x} ${half} ${route[n].x} ${end}`
      if (route[n] !== last) d += 'V' + route[n].bottom
    }
    arrow(d, last.x + ' ' + last.top, 0)
    words.push([(route[0].x + route[1].x) / 2, (route[0].bottom + route[1].top) / 2 + 3, edge.label, 'middle'])
  })
  for (const place of places) {
    node.append(svg('rect', { class: 'box', x: place.x - BOX / 2, y: place.top, width: BOX, height: place.bottom - place.top, rx: 6 }, svg('title', {}, place.name)))
    const first = (place.top + place.bottom - (place.rows.length - 1) * LINE) / 2 + 4
    place.rows.forEach((row, i) => node.append(text(place.x, first + i * LINE, row, { class: 'ink', 'text-anchor': 'middle' })))
  }
  for (const [x, y, label, anchor] of words) if (label) node.append(text(x, y, label, { class: 'halo', 'text-anchor': anchor }))
  return { node }
}

function table(kind, graph) {
  const [head, rows] = kind === 'diagram'
    ? [['From', 'To', 'Label'], graph.edges.length ? graph.edges.map(e => [graph.nodes[e.from], graph.nodes[e.to], e.label])
      : graph.nodes.map(name => [name, '', ''])]
    : [[graph.heading, ...graph.series.map(s => s.name)], graph.labels.map((label, i) => [label, ...graph.series.map(s => full(s.values[i]))])]
  const line = (tag, cells) => el('tr', '', ...cells.map(cell => el(tag, '', cell)))
  return el('details', '', el('summary', '', 'Data'), el('div', 'pane', el('table', kind === 'diagram' ? '' : 'numbers',
    el('thead', '', line('th', head)), el('tbody', '', ...rows.map(cells => line('td', cells))))))
}

const numeric = /^[-+]?[$€£]?\d[\d,.]*\s?(%|[a-z]{1,3})?$/i

function textTable({ head, rows }, title) {
  const right = head.map((_, i) => rows.some(cells => cells[i]) && rows.every(cells => !cells[i] || numeric.test(cells[i])))
  const line = (tag, cells) => el('tr', '', ...cells.map((cell, i) => el(tag, right[i] ? 'number' : '', ...linked(cell))))
  const pane = el('div', 'pane text-table', el('table', '', el('thead', '', line('th', head)),
    el('tbody', '', ...rows.map(cells => line('td', cells)))))
  pane.tabIndex = 0
  pane.setAttribute('role', 'region')
  pane.setAttribute('aria-label', title + ' (table)')
  return pane
}

export function chart(kind, graph, title) {
  if (kind === 'table') return textTable(graph, title)
  const plot = el('div', 'plot')
  const node = el('div', 'chart', plot, table(kind, graph))
  const label = drawing => {
    drawing.setAttribute('role', 'img')
    drawing.setAttribute('aria-label', title + ' (' + kind + ')')
    return drawing
  }
  if (kind === 'diagram') {
    plot.append(label(diagram(graph).node))
    plot.tabIndex = 0
    return node
  }
  const { labels, series } = graph
  if (series.length > 1) node.prepend(el('div', 'legend', ...series.map((s, i) => el('span', '', key(i), s.name))))
  const tip = el('div', 'tip-box')
  tip.setAttribute('role', 'status')
  tip.hidden = true
  let drawing
  let shown = null
  function show(n) {
    shown = n == null ? null : Math.max(0, Math.min(labels.length - 1, n))
    const place = drawing.show(shown)
    tip.hidden = !place
    if (!place) return
    tip.replaceChildren(el('div', 'muted', labels[shown]), ...series.map((s, i) =>
      el('div', '', key(i), el('b', '', full(s.values[shown])), series.length > 1 ? el('span', 'muted', s.name) : '')))
    const [x, y] = place
    const edge = plot.clientWidth - tip.offsetWidth
    tip.style.left = Math.max(0, x > edge ? Math.min(edge, x - tip.offsetWidth - 24) : x) + 'px'
    const under = kind === 'bar' && y + tip.offsetHeight > plot.scrollTop + plot.clientHeight
    tip.style.top = Math.max(0, under ? y - drawing.step - tip.offsetHeight : y) + 'px'
  }
  let width
  new ResizeObserver(() => {
    if (!plot.clientWidth || plot.clientWidth === width) return
    width = plot.clientWidth
    drawing = (kind === 'bar' ? bars : lines)(graph, width)
    label(drawing.node).setAttribute('tabindex', '0')
    drawing.node.onpointermove = drawing.node.onpointerdown = event => {
      const box = drawing.node.getBoundingClientRect()
      show(drawing.find(event.clientX - box.left, event.clientY - box.top))
    }
    drawing.node.onpointerleave = () => show(null)
    drawing.node.onfocus = () => drawing.node.matches(':focus-visible') && show(shown ?? 0)
    drawing.node.onblur = () => show(null)
    drawing.node.onkeydown = event => {
      const move = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key]
      if (!move) return
      event.preventDefault()
      show((shown ?? -1) + move)
    }
    plot.replaceChildren(drawing.node, tip)
    show(null)
  }).observe(plot)
  return node
}
