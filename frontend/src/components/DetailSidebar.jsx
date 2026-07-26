import { MODEL_THEME } from '../lib/modelGraph.js'

const SEVERITY_STYLES = {
  error: 'border-red-200 bg-red-50 text-red-800',
  warning: 'border-amber-200 bg-amber-50 text-amber-800',
  info: 'border-slate-200 bg-slate-50 text-slate-600',
}

/**
 * Everything about one node, opened by clicking it in the diagram.
 *
 * This is where the full attribute list lives. The node card shows a summary
 * because a card that shows everything cannot be read at the zoom level where
 * the relationships are visible.
 */
export default function DetailSidebar({ kind, node, findings = [], onClose }) {
  const theme = MODEL_THEME[kind] || MODEL_THEME.pdm

  if (!node) {
    return (
      <aside className="hidden w-72 shrink-0 border-l border-slate-200 bg-white p-4 xl:block">
        <p className="text-sm text-slate-400">
          Select an entity in the diagram to see its full attribute list.
        </p>
      </aside>
    )
  }

  return (
    <aside className="w-80 shrink-0 overflow-y-auto border-l border-slate-200 bg-white">
      <div style={{ background: theme.header }} className="sticky top-0 px-4 py-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-slate-900">{node.title}</h3>
            {node.subtitle && <p className="truncate text-xs text-slate-600">{node.subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="shrink-0 text-lg leading-none text-slate-500 hover:text-slate-800"
            aria-label="Close details"
          >
            &times;
          </button>
        </div>
      </div>

      <div className="space-y-4 p-4">
        {node.definition && (
          <p className="text-xs leading-relaxed text-slate-600">{node.definition}</p>
        )}

        {node.meta?.length > 0 && (
          <ul className="space-y-1">
            {node.meta.map((item) => (
              <li key={item} className="text-[11px] text-slate-500">
                {item}
              </li>
            ))}
          </ul>
        )}

        {findings.length > 0 && (
          <div className="space-y-1.5">
            <h4 className="label">Profiling findings</h4>
            {findings.map((finding, index) => (
              <div
                key={`${finding.target}-${index}`}
                className={`rounded border px-2 py-1.5 text-[11px] leading-snug ${
                  SEVERITY_STYLES[finding.severity] || SEVERITY_STYLES.info
                }`}
              >
                <span className="font-mono font-semibold">{finding.target}</span>
                <p className="mt-0.5">{finding.message}</p>
              </div>
            ))}
          </div>
        )}

        <div>
          <h4 className="label">
            Attributes <span className="normal-case text-slate-400">({node.rows.length})</span>
          </h4>
          <div className="divide-y divide-slate-100 rounded border border-slate-200">
            {node.rows.map((row) => (
              <div key={row.name} className="px-2 py-1.5">
                <div className="flex items-baseline gap-1.5">
                  <span className="w-6 shrink-0 font-mono text-[9px] font-bold text-slate-400">
                    {row.isPrimaryKey ? 'PK' : row.isForeignKey ? 'FK' : ''}
                  </span>
                  <span className="flex-1 break-all text-[11px] font-medium text-slate-800">
                    {row.name}
                  </span>
                  {row.type && (
                    <span className="font-mono text-[9px] text-slate-400">{row.type}</span>
                  )}
                </div>
                <div className="ml-[30px] space-y-0.5">
                  {row.references && (
                    <p className="text-[10px] text-slate-500">
                      &rarr; {row.references.table}.{row.references.column}
                    </p>
                  )}
                  {row.sourceColumn && row.sourceColumn !== row.name && (
                    <p className="text-[10px] text-slate-400">from {row.sourceColumn}</p>
                  )}
                  {row.provenance && (
                    <p className="text-[10px] text-slate-400">key: {row.provenance}</p>
                  )}
                  {row.description && (
                    <p className="text-[10px] leading-snug text-slate-500">{row.description}</p>
                  )}
                </div>
              </div>
            ))}
            {node.rows.length === 0 && (
              <p className="px-2 py-2 text-[11px] italic text-slate-400">No attributes.</p>
            )}
          </div>
        </div>
      </div>
    </aside>
  )
}
