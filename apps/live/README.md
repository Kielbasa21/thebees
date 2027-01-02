# thebees-live

A local web page for pending work: a ticket board, planning chats, this machine and the thebees rooms.

```bash
thebees live install
thebees live            # http://127.0.0.1:8765/  (--port, --host, --no-open)
```

From a checkout, without installing:

```bash
PYTHONPATH=src:apps/live/src python -m thebees_live.server --no-open
```

## Groups and rooms

The board and planning share one set of groups. Each has a short description of what belongs in it, which the
tracker and planner read to choose a group for a ticket.

The Status and Room checkboxes above the groups filter everything on the board and in Planning: tickets, chats,
visuals, columns and counts. Both pages share the same choices, and each section collapses. Unknown stands for items
without a status or room; visuals have no status, so they count as Unknown there. Planning also lists the two statuses
that only chats have, open and planned. Chats that are done go with Done.

A group can hold subgroups, to any depth. Choosing a group on the board shows the tickets of its subgroups too, and
the counts include them. The arrow beside a group folds its subgroups away.

Deleting a group moves what is inside to the group above. Delete group and contents deletes its subgroups and all their
tickets, chats and visuals too, after a question that counts them. It cannot be undone.

In Planning a group can also hold visuals: a picture (PNG, JPEG, GIF or WebP, up to 4 MB, chosen or pasted), a bar or
line graph from pasted CSV or spreadsheet cells, a diagram from lines such as `Plan -> Build: label`, or a table of any
text. Agents add them with `thebees plan art-add`, and are told to do so instead of drawing one as text in a chat.
Pictures are stored in Redis, so they take up its memory.

Each ticket names the room it comes from and the tickets it waits for. Planning sorts tickets by step: those on step 1
wait for nothing in the plan, and tickets on the same step do not wait for each other.

Planning labels each chat and visual with what it is, such as Chat, Table or Line graph. Planning shows the id of each chat (`PLAN-3`) and group (`g-2`), as the command line uses them. Where a chat message,
summary, group description, caption, ticket activity, room post or worker note names a chat or a ticket that exists,
the id is a link to it. A ticket lists the ones that its own text names under "Mentions". The address of the page works
too: add `#PLAN-3` or `#BEE-12`.

## Jobs

The Machines tab lists the builds, tests and measurements that agents run with `thebees job run`: what is running and
for how long, the queue in order, and the last 200 that finished. The queue and the finished jobs can be collapsed,
searched and filtered, ten to a page. A job that blocks others says how many and why, and a waiting job says what it
waits for. Only titles are shown, never commands.

On the right, the tab lists the agents at work in all rooms, whether or not they run a job: role, task, model, and how
long each has been working. The task is the agent's `--track` title, or else its `--doing` text. Waiting and blocked
agents are in a collapsed list below. The checkboxes at the top show or hide coordinators, workers, artists, reviewers
and researchers; any other role, such as verifier or tester, counts as a worker. Click an agent for its log, notes and posts.

## Builds

The Builds tab lists the builds of each game that can be started, the release build first. A coordinator adds one after
checking that it runs:

    thebees build send --as ID --game hexgame --name "Economy stage 4" --room development --branch B --commit C \
      --script /abs/path/play.sh --tested "started it, played two turns" \
      --feature "Markets" --check "Prices after a trade" --question "Is the tax too high?" "Lower it to 5%"

`--release` marks the game's one release build. Sending the same game and name again changes only the options given; a
list option replaces its whole list, and `""` clears it. `thebees build list`, `show` and `rm` manage them. The tracker
adds features, checks and questions it finds in posts, but workers cannot send a script.

Open a build to answer its questions in the page. Answers are kept with the build, and saving a non-empty answer
posts a message in the build's room (or `live-server` if it has none) waking whoever last updated or created it;
clearing an answer posts nothing. `thebees build show ID` prints them. An answer stays when its question is dropped
or reworded later.

Start runs the script on this machine without arguments, in the script's folder, as you. Use a script that stays in the
foreground until the game closes. If a test or measurement is running there, the build waits and says for which one. A
script that was changed after it was sent does not start until its coordinator sends it again; files that the script
uses are not checked. A game that is open keeps running when the page restarts, but a waiting start is dropped. The
output is in `builds/build-N.log` in the thebees state folder.

## Active Review

The Active Review tab shows a grid of art agents (`role` of `artist` or `visual`) across live rooms, with each card
displaying that agent's latest render alongside its task and state. Retired art agents sit in a collapsed section below.

Click an agent card to open its art catalog. When several agents share one repository, each agent's catalog is scoped
from its edited files, room posts, or matching `art/<area>` folder so unrelated tracks stay separate. Versioned renders
(such as `_v1`/`_v2`, `_r1`/`_r2`, `pass1`/`pass2`, `before`/`after`, or versioned folders) collapse to the latest
version by default, with an option to show older versions when any were hidden. Distinct LODs (`lod0`/`lod1`), camera
distances, and icon sizes are kept separate. Click any piece to inspect it full size with keyboard arrow navigation.
Images are served strictly from inside the agent's recorded workspace.

The Roles sub-tab shows which agents are configured for which work. It is read only and reads its files on every refresh:

- **Your preferences** come from `preferences.yaml` beside thebees' `config.yaml`. They are instructions that agents
  follow, such as who does research; nothing enforces them. Each can name the note it came from and a `quote` from it.
  The page marks a preference when that note no longer contains the quote.
- **Automatic picks** are what `thebees spawn --role` chooses from `config.yaml`, in order, before quota is considered.
- **Page assistants** are the models of the tracker and planner.

```yaml
preferences:
- job: Research
  agents:
  - {step: One per topic, model: gemini-helium-low, effort: low, seat: agy}
  - {step: Check and combine, model: claude-opus-5-6, effort: high, seat: claude}
  note: Optional remark
  source: ~/notes/agents.md
  quote: Research is done by one small agent per topic
```

## Access

The server binds to loopback only. It refuses foreign `Host` and `Origin` headers, and every change needs the
token embedded in the page. Anything done in the page is recorded as the actor `web`. There is no login: other
users of the same machine can open the page.

## Tracker and planner

Both are ordinary thebees workers in the desk room (`live-desk`).

- **tracker** runs on `claude-haiku-5-5`. While it is switched on, the server sends it the new `done`, `question`,
  `verdict`, `blocked` and `msg` posts of the tracked rooms, at most one digest a minute, and it keeps the tickets
  current. Switching it on starts from the newest post, not from old history.
- **planner** is started from a planning chat ("ask the planner"); its model comes from the thebees config.
  It files tickets but starts no agents. Once it has finished, the server posts its untaken tickets to the
  coordinator of their room, once each, and notes that on the ticket. Without a coordinator they wait until one joins.

Their spend shows on the page. Starting them from inside a macOS sandbox fails, as `thebees spawn` does.
