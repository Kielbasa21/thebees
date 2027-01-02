import { detail } from './app.js'
import { el, muted, empty } from './ui.js'

const line = (...parts) => el('p', '', ...parts)
const agentLine = a => line(a.step ? a.step + ': ' : '', el('b', '', a.model),
  muted([a.effort && ` ${a.effort} effort`, a.seat && ` via ${a.seat}`].filter(Boolean).join(',')))

function table(heads, rows) {
  const cells = (tag, items) => el('tr', '', ...items.map(item => el(tag, '', ...[item].flat())))
  return el('table', '', el('thead', '', cells('th', heads)), el('tbody', '', ...rows.map(items => cells('td', items))))
}
const section = (title, about, ...body) => el('section', '', el('h2', '', title), muted(about), ...body)
const problem = text => el('p', 'danger', text)

const sourceStates = {
  changed: 'This note no longer says this. The preference may be out of date.',
  missing: 'This note cannot be read.'
}
function source(item) {
  if (!item.source) return muted('No note given')
  const warning = sourceStates[item.source_state]
  return [line(el('code', '', item.source)), item.quote ? line(muted(`“${item.quote}”`)) : '',
    warning ? line(el('span', 'tag danger', item.source_state === 'changed' ? 'Changed' : 'Missing'), ' ' + warning) : '']
}

const steps = [['first', 'First choice'], ['then', 'Otherwise, by free quota'], ['last', 'Only if nothing else can run']]
function picks(role) {
  if (role.problem) return problem(role.problem)
  const all = [...role.first, ...role.then, ...role.last]
  if (all.length === 1) return all.map(agentLine)
  return steps.filter(([key]) => role[key].length).flatMap(([key, label]) =>
    [line(muted(key === 'then' && !role.first.length ? 'By free quota' : label)), ...role[key].map(agentLine)])
}

export function roles() {
  const page = detail('roles', {}, (host, { written, automatic, assistants }) => host.replaceChildren(
    section('Your preferences', `Instructions agents follow. Nothing enforces them. From ${written.path}`,
      ...written.problems.map(problem),
      written.items.length
        ? table(['Work', 'Agents', 'Where it is written'], written.items.map(item => [
          [line(el('b', '', item.job)), item.note ? line(muted(item.note)) : ''],
          item.agents.length ? item.agents.map(agentLine) : muted('No agent named'),
          source(item)
        ]))
        : empty('No written preferences yet')),
    section('Automatic picks', `What thebees spawn chooses when only a role is given. From ${automatic.path}`,
      automatic.problem ? problem(automatic.problem) : automatic.roles.length
        ? table(['Role', 'Agents', 'Access'], automatic.roles.map(role => [
          [line(el('b', '', role.role)), role.about ? line(muted(role.about)) : ''],
          picks(role),
          role.writes ? 'Can change files' : 'May be read only'
        ]))
        : empty('No roles are configured')),
    section('Page assistants', 'The agents this page starts',
      table(['Assistant', 'Agent'], assistants.map(a => [
        el('b', '', a.name), a.agent ? agentLine(a.agent) : `Picked like the ${a.role} role`
      ])))
  ))
  const node = el('div', 'monitor review-page roles-page', page)
  node.update = page.update
  return node
}
