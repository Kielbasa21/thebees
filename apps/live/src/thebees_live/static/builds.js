import { state, act } from './app.js'
import { collapsible, prefs, remember } from './monitor.js'
import { el, row, button, input, options, select, form, list, changed, muted, time } from './ui.js'
import { linked } from './links.js'

const points = (label, items, none, show = linked) => [
  el('h3', '', label), items.length ? el('ul', '', ...items.map(item => el('li', '', ...show(item)))) : muted(none)
]
const news = build => [
  ...points('New features', build.features, 'None listed'),
  ...points('Things to look for', build.checks, 'None listed'),
  el('h3', '', 'Questions')
]
const origin = build => [
  el('p', 'muted origin', ...[
    build.room && 'Room ' + build.room, build.branch && 'Branch ' + build.branch, build.commit && 'Commit ' + build.commit,
    build.tested && 'Tested: ' + build.tested, 'Sent by ' + build.updated_by + ', ' + time(build.updated_at)
  ].filter(Boolean).flatMap((part, i) => i ? [' · ', part] : [part]))
]

// The form stays in place while the page updates, so a half-written answer is kept.
function questionRow(build, { question }) {
  const suggestion = changed(el('p', 'muted'), text => text ? ['Suggestion: ', ...linked(text)] : ['No suggestion'])
  const answer = changed(el('p', 'answer'), ({ answer, at }) => [el('b', '', 'Your answer: '), ...linked(answer), ' ', muted(time(at))])
  const text = input('Your answer', 'textarea')
  text.setAttribute('aria-label', 'Your answer to: ' + question)
  let item, editing = false
  const show = on => {
    editing = on
    node.update(item)
  }
  const use = button('Use suggestion', () => {
    text.value = item.suggestion
    text.focus()
  })
  const cancel = button('Cancel', () => {
    show(false)
    change.focus()
  })
  const change = button('Change answer', () => {
    text.value = item.saved.answer
    show(true)
    text.focus()
  })
  const edit = form('Save answer', async () => {
    const sent = text.value
    if (!await act('build_answer', { id: build, question, answer: sent })) return
    if (text.value === sent) {
      text.value = ''
      show(false)
    }
  }, text, use, cancel)
  const node = el('li', '', ...linked(question), suggestion, answer, change, edit)
  node.update = next => {
    item = next
    const { saved } = item
    // An empty answer takes back a saved one.
    text.required = !saved
    suggestion.hidden = item.earlier
    suggestion.update(item.suggestion)
    answer.hidden = change.hidden = !saved || editing
    if (saved) answer.update(saved)
    edit.hidden = !!saved && !editing
    use.hidden = !item.suggestion
    cancel.hidden = !saved
  }
  return node
}
const open = build => build.questions.filter(item => !build.answers[item.question]).length

function buildRow({ id }) {
  const top = changed(el('div'), news), questions = el('ul', 'questions'), end = changed(el('div'), origin)
  const body = el('div', 'about', top, questions, end)
  const toggle = collapsible('build.' + id, body, false)
  const release = el('span', 'tag', 'Release')
  const asks = el('span', 'tag')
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
  const head = el('div', 'row head', toggle, release, asks, machine, start, cancel)
  // The whole row opens it. The name is the button for the keyboard and for screen readers.
  head.onclick = event => event.target.closest('button, select') || toggle.click()
  const node = el('section', 'build', head, note, body)
  node.update = build => {
    if (!build) return
    const run = state.starts.find(one => one.build === id)
    const waiting = run?.state === 'waiting', running = run?.state === 'running'
    toggle.textContent = build.name
    release.hidden = !build.release
    const count = open(build)
    asks.hidden = !count
    asks.textContent = count + (count === 1 ? ' question' : ' questions')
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
    top.update(build)
    end.update(build)
    const asked = new Set(build.questions.map(item => item.question))
    list(questions, [
      ...build.questions.map(item => ({ ...item, saved: build.answers[item.question] })),
      ...Object.entries(build.answers).filter(([question]) => !asked.has(question))
        .map(([question, saved]) => ({ question, saved, earlier: true }))
    ], item => item.question, item => questionRow(id, item), 'No questions')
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
