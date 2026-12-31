import { state, act } from './app.js'
import { collapsible, prefs, remember } from './monitor.js'
import { el, row, button, input, options, select, list, changed, muted, time } from './ui.js'
import { linked } from './links.js'

const points = (label, items, none, show = linked) => [
  el('h3', '', label), items.length ? el('ul', '', ...items.map(item => el('li', '', ...show(item)))) : muted(none)
]
const question = item => [
  ...linked(item.question), el('p', 'muted', ...item.suggestion ? ['Suggestion: ', ...linked(item.suggestion)] : ['No suggestion'])
]
const details = build => [
  ...points('New features', build.features, 'None listed'),
  ...points('Things to look for', build.checks, 'None listed'),
  ...points('Pending questions', build.questions, 'No pending questions', question),
  el('p', 'muted origin', ...[
    build.room && 'Room ' + build.room, build.branch && 'Branch ' + build.branch, build.commit && 'Commit ' + build.commit,
    build.tested && 'Tested: ' + build.tested, 'Sent by ' + build.updated_by + ', ' + time(build.updated_at)
  ].filter(Boolean).flatMap((part, i) => i ? [' · ', part] : [part]))
]

function buildRow({ id }) {
  const body = changed(el('div', 'about'), details)
  const toggle = collapsible('build.' + id, body, false)
  const release = el('span', 'tag', 'Release')
  const machine = select('Machine to run it on', [])
  const start = button('Start', async () => {
    start.disabled = true
    await act('build_start', { id, machine: machine.value })
    start.disabled = false
    node.update(state.builds.find(build => build.id === id))
  }, 'primary')
  const cancel = button('Cancel', () => act('build_cancel', { id }))
  const note = el('p', 'note')
  note.setAttribute('role', 'status')
  const head = el('div', 'row head', toggle, release, machine, start, cancel)
  // The whole row opens it. The name is the button for the keyboard and for screen readers.
  head.onclick = event => event.target.closest('button, select') || toggle.click()
  const node = el('section', 'build', head, note, body)
  node.update = build => {
    if (!build) return
    const run = state.starts.find(one => one.build === id)
    const waiting = run?.state === 'waiting', running = run?.state === 'running'
    toggle.textContent = build.name
    release.hidden = !build.release
    options(machine, state.machines.map(m => [m.id, m.name + (m.online ? '' : ' (offline)')]), run && (waiting || running) ? run.machine : machine.value)
    machine.disabled = waiting || running
    start.textContent = running ? 'Running' : 'Start'
    start.hidden = waiting
    start.disabled = running || !build.script || !state.machines.find(m => m.id === machine.value)?.online
    start.setAttribute('aria-label', (running ? 'Running ' : 'Start ') + build.name)
    cancel.hidden = !waiting
    cancel.setAttribute('aria-label', 'Cancel the start of ' + build.name)
    const text = run?.note || (build.script ? '' : 'No tested start script has been sent for this build yet.')
    note.hidden = !text
    note.className = 'note ' + (run?.state === 'failed' ? 'danger' : 'muted')
    if (note.textContent !== text) note.textContent = text
    body.update(build)
  }
  machine.onchange = () => node.update(state.builds.find(build => build.id === id))
  return node
}
// Every game has a release row, so a missing release is visible.
function missing() {
  const start = button('Start', null, 'primary')
  start.disabled = true
  return el('section', 'build', row(el('b', '', 'Release'), start),
    el('p', 'note muted', 'No release build has been sent for this game yet.'))
}

function game({ id }) {
  const title = el('h2')
  const builds = el('div')
  const node = el('div', 'game', title, builds)
  node.update = ({ name }) => {
    title.textContent = name
    const found = state.builds.filter(build => build.game === id)
      .sort((a, b) => b.release - a.release || b.updated_at.localeCompare(a.updated_at))
    list(builds, found.some(build => build.release) ? found : [{ id: '' }, ...found], build => build.id,
      build => build.id ? buildRow(build) : missing())
  }
  return node
}

export function builds() {
  const filter = el('fieldset', 'filter')
  filter.setAttribute('aria-label', 'Games to show')
  const games = el('div', 'monitor builds')
  const view = el('div', 'board', el('aside', '', el('h3', '', 'Game'), filter), el('div', 'pane', games))
  view.update = () => {
    list(filter, state.games, item => item.id, ({ id, name }) => {
      const check = input('Show ' + name, 'checkbox')
      check.checked = !prefs.games.includes(id)
      check.onchange = () => {
        remember('games', id, !check.checked)
        view.update()
      }
      return el('label', 'row', check, name)
    })
    list(games, state.games.filter(item => !prefs.games.includes(item.id)), item => item.id, game, 'All games are hidden')
  }
  return view
}
