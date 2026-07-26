import { useMemo, useState } from 'react'

import { MODEL_THEME, findingsFor, toGraph } from '../lib/modelGraph.js'
import ERDiagram from './ERDiagram.jsx'

/**
 * One model: an entity list beside its diagram.
 *
 * The list is not decoration. A diagram answers "how do these relate"; a list
 * answers "is X in here at all", and scanning a canvas for a named entity is
 * far slower than reading a column of names. Selection is shared, so clicking
 * in one highlights in the other.
 */
export default function ModelPanel({ kind, model, profile }) {
  const [selectedId, setSelectedId] = useState(null)
  const [filter, setFilter] = useState('')
  const graph = useMemo(() => toGraph(kind, model, profile), [kind, model, profile])
  const theme = MODEL_THEME[kind]

  if (!model) {
    return (
      <div className="flex h-full items-center justify-center bg-white text-sm text-slate-400">
        No {kind.toUpperCase()} yet.
      </div>
    )
  }

  const visible = graph.nodes.filter((node) =>
    filter ? node.title.toLowerCase().includes(filter.toLowerCase()) : true,
  )

  return (
    <div className="flex h-full overflow-hidden">
      <div className="hidden w-56 shrink-0 flex-col border-r border-slate-200 bg-white lg:flex">
        <div className="border-b border-slate-200 p-2">
          <input
            className="input !py-1.5 !text-xs"
            placeholder="Find an entity…"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
          />
        </div>
        <ul className="flex-1 overflow-y-auto">
          {visible.map((node) => {
            const problems = findingsFor(profile, node.id).filter((f) => f.severity !== 'info')
            return (
              <li key={node.id}>
                <button
                  type="button"
                  onClick={() => setSelectedId(node.id === selectedId ? null : node.id)}
                  className={`flex w-full items-center gap-2 border-l-2 px-3 py-1.5 text-left text-xs transition-colors ${
                    selectedId === node.id
                      ? 'border-slate-800 bg-slate-100 font-medium text-slate-900'
                      : 'border-transparent text-slate-600 hover:bg-slate-50'
                  }`}
                >
                  <span className="flex-1 truncate">{node.title}</span>
                  {problems.length > 0 && (
                    <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-red-500" title="Has profiling findings" />
                  )}
                  <span className="shrink-0 text-[10px] text-slate-400">{node.rows.length}</span>
                </button>
              </li>
            )
          })}
          {visible.length === 0 && (
            <li className="px-3 py-4 text-xs text-slate-400">Nothing matches.</li>
          )}
        </ul>
        <div className={`border-t border-slate-200 px-3 py-2 text-[10px] ${theme.text}`}>
          {graph.nodes.length} {kind === 'cdm' ? 'concepts' : 'entities'}
        </div>
      </div>

      <div className="min-w-0 flex-1">
        <ERDiagram
          kind={kind}
          model={model}
          profile={profile}
          selectedId={selectedId}
          onSelect={setSelectedId}
        />
      </div>
    </div>
  )
}
