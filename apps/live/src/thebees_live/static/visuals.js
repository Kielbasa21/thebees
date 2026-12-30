import { el, button, input, select, form, row, muted, list, changed, time } from './ui.js'
import { act, panel, closePanel, report } from './app.js'
import { groupOptions, roomNames } from './groups.js'
import { chart } from './charts.js'
import { linked } from './links.js'

const MAX_PICTURE = 4 * 1024 * 1024
const kinds = [['bar', 'Bar graph'], ['line', 'Line graph'], ['diagram', 'Diagram'], ['table', 'Table']]
const kindNames = { picture: 'Picture', ...Object.fromEntries(kinds) }
const table = 'First line: a heading for the labels, then the name of each series. Then one line for each label. ' +
  'Cells pasted from a spreadsheet work too.'
const help = {
  bar: [table, 'Week,Opened,Closed\nMay 4,12,9\nMay 11,8,14'],
  line: [table, 'Tiles,Frame time (ms)\n50,4.1\n100,7.9\n200,16.2'],
  diagram: ['One arrow a line. A label can follow a colon.', 'Plan -> Build -> Check\nCheck -> Build: fixes needed\nCheck -> Ship'],
  table: ['First line: the name of each column. Then one line for each row, with any text. Markdown tables work too.',
    'Option,Cost,Notes\nRedis,Low,Already installed\nPostgres,Medium,"Needs setup, backups"']
}

function encoded(file) {
  return new Promise((done, fail) => {
    const reader = new FileReader()
    reader.onload = () => done(reader.result.slice(reader.result.indexOf(',') + 1))
    reader.onerror = () => fail(reader.error)
    reader.readAsDataURL(file)
  })
}

export function visualEditor(picture, item = {}, defaults = {}) {
  const { id } = item
  const value = key => item[key] ?? defaults[key] ?? ''
  const fields = {
    title: input('Title'),
    group: select('Group', groupOptions(), value('group')),
    room: select('Room', [['', id ? 'No room' : 'Choose a room'], ...roomNames()], value('room')),
    caption: input('Caption', 'textarea')
  }
  fields.title.value = value('title')
  fields.title.required = true
  fields.title.maxLength = 200
  fields.room.required = !id && roomNames().length > 0
  fields.caption.value = value('caption')
  const labels = [el('label', 'wide', 'Title', fields.title), el('label', '', 'Group', fields.group), el('label', '', 'Room', fields.room)]
  let file
  if (picture && !id) {
    const choose = input('Picture', 'file')
    choose.accept = 'image/png,image/jpeg,image/gif,image/webp'
    choose.required = true
    choose.onchange = () => {
      file = choose.files[0]
      if (file && !fields.title.value) fields.title.value = file.name.replace(/\.\w+$/, '')
    }
    labels.unshift(el('label', 'wide', 'Picture · choose a file, or paste one here', choose))
    labels.paste = event => {
      if (!event.clipboardData.files.length) return
      event.preventDefault()
      choose.files = event.clipboardData.files
      choose.onchange()
    }
  } else if (!picture) {
    fields.kind = select('Kind', kinds, value('kind') || 'bar')
    fields.data = input('Data', 'textarea')
    fields.data.value = value('data')
    fields.data.required = true
    fields.data.rows = 9
    const hint = el('span')
    fields.kind.onchange = () => [hint.textContent, fields.data.placeholder] = help[fields.kind.value]
    fields.kind.onchange()
    labels.push(el('label', 'wide', 'Kind', fields.kind), el('label', 'wide', 'Data', fields.data, hint))
  }
  labels.push(el('label', 'wide', 'Caption', fields.caption))
  const initial = Object.fromEntries(Object.entries(fields).map(([key, field]) => [key, field.value]))
  const edit = form(id ? 'Save changes' : 'Add', async () => {
    const values = {}
    for (const [key, field] of Object.entries(fields)) if (!id || field.value !== initial[key]) values[key] = field.value
    if (file) {
      if (file.size > MAX_PICTURE) return report('A picture can be at most 4 MB')
      try {
        Object.assign(values, { kind: 'picture', picture: await encoded(file) })
      } catch (e) {
        return report(e.message)
      }
    }
    if (!Object.keys(values).length || await act(id ? 'artifact_update' : 'artifact_add', id ? { id, fields: values } : values)) {
      if (edit.isConnected) closePanel()
    }
  }, el('div', 'fields', ...labels))
  if (labels.paste) edit.onpaste = labels.paste
  const name = picture ? 'picture' : !id ? 'graph or table' : item.kind === 'table' ? 'table' : 'graph'
  const body = panel((id ? 'Edit ' : 'New ') + name, edit)
  edit.querySelector('input').focus()
  if (id) body.append(muted('Added by ' + item.created_by + ' · ' + time(item.created_at)), el('p', '', button('Delete ' + name, async () => {
    if (confirm('Delete ' + item.title + '?') && await act('artifact_delete', { id }) && body.isConnected) closePanel()
  }, 'danger')))
}

function visual({ id }) {
  return changed(el('figure', ''), item => {
    const picture = item.kind === 'picture'
    const { title, caption } = item
    let content
    if (picture) {
      const image = el('img')
      image.src = item.src || '/api/picture?id=' + id
      image.alt = caption || title
      image.loading = 'lazy'
      content = el('a', 'picture', image)
      content.href = image.src
      content.target = '_blank'
      content.title = 'Open full size'
    } else content = chart(item.kind, item.graph, title)
    return [row(el('span', 'tag', kindNames[item.kind] || 'Visual'), el('b', '', title), button('···', () => visualEditor(picture, item), 'plain', 'Edit ' + title)), content,
      ...caption ? [el('figcaption', 'muted', ...linked(caption))] : []]
  })
}

export function gallery() {
  const node = el('div', 'gallery')
  node.update = items => list(node, items, item => item.id, visual)
  return node
}
