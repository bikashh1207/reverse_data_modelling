import { memo } from 'react'
import { Handle, Position } from 'reactflow'

import { MODEL_THEME, VISIBLE_ROWS } from '../lib/modelGraph.js'
import { NODE_WIDTH } from '../lib/layout.js'

/**
 * One entity, concept, or table as a card.
 *
 * The card deliberately shows only the first few attributes — an eight-entity
 * model with thirty columns each is a wall of text at any zoom level. The full
 * list is one click away in the detail sidebar, which is where someone reading
 * attribute by attribute actually wants to be.
 */
function EntityNode({ data, selected }) {
  const theme = MODEL_THEME[data.kind] || MODEL_THEME.pdm
  const rows = data.rows || []
  const shown = rows.slice(0, VISIBLE_ROWS)
  const hidden = rows.length - shown.length

  return (
    <div
      style={{ width: NODE_WIDTH, borderColor: theme.border }}
      className={`overflow-hidden rounded-md border-2 bg-white shadow-sm transition-shadow ${
        selected ? `shadow-lg ring-2 ${theme.ring}` : ''
      }`}
    >
      {/* Handles on both sides so edges can enter and leave either way. */}
      <Handle type="target" position={Position.Left} className="!h-2 !w-2 !bg-slate-400" />
      <Handle type="source" position={Position.Right} className="!h-2 !w-2 !bg-slate-400" />

      <div style={{ background: theme.header }} className="px-2.5 py-1.5">
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[13px] font-semibold text-slate-900">{data.title}</span>
          {data.badge && (
            <span className="chip bg-white/70 text-[10px] text-slate-600">{data.badge}</span>
          )}
        </div>
        {data.subtitle && (
          <div className="truncate text-[10px] text-slate-500">{data.subtitle}</div>
        )}
      </div>

      <div className="divide-y divide-slate-100">
        {shown.map((row) => (
          <div key={row.name} className="flex items-center gap-1.5 px-2.5 py-[3px] text-[11px]">
            <span className="w-6 shrink-0 font-mono text-[9px] font-bold text-slate-400">
              {row.isPrimaryKey ? 'PK' : row.isForeignKey ? 'FK' : ''}
            </span>
            <span
              className={`flex-1 truncate ${
                row.isPrimaryKey ? 'font-semibold text-slate-900' : 'text-slate-700'
              }`}
            >
              {row.name}
            </span>
            {row.type && (
              <span className="shrink-0 font-mono text-[9px] text-slate-400">{row.type}</span>
            )}
          </div>
        ))}
        {hidden > 0 && (
          <div className="px-2.5 py-[3px] text-[10px] italic text-slate-400">
            +{hidden} more attribute{hidden === 1 ? '' : 's'}
          </div>
        )}
        {rows.length === 0 && (
          <div className="px-2.5 py-2 text-[10px] italic text-slate-400">No attributes</div>
        )}
      </div>

      {data.findingCount > 0 && (
        <div className="border-t border-red-200 bg-red-50 px-2.5 py-1 text-[10px] font-medium text-red-700">
          {data.findingCount} profiling finding{data.findingCount === 1 ? '' : 's'}
        </div>
      )}
    </div>
  )
}

export default memo(EntityNode)
