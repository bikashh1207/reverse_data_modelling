import { useMemo, useState } from 'react'

export default function RelationshipsModal({ isOpen, onClose, kind, model, profile, onSelectEntity }) {
  const [search, setSearch] = useState('')

  const relationships = useMemo(() => {
    if (!model) return []

    // Extract relationships based on model kind (pdm, ldm, cdm, odm)
    if (kind === 'pdm' || kind === 'ldm' || kind === 'cdm') {
      return (model.relationships || []).map((rel) => {
        // Find if profile has relationship findings
        const relProfile = (profile?.relationships || []).find(
          (rp) =>
            rp.from_entity === rel.from_entity &&
            rp.from_column === rel.from_column &&
            rp.to_entity === rel.to_entity &&
            rp.to_column === rel.to_column,
        )

        return {
          id: `${rel.from_entity}.${rel.from_column}->${rel.to_entity}.${rel.to_column}`,
          fromEntity: rel.from_entity,
          fromColumn: rel.from_column,
          toEntity: rel.to_entity,
          toColumn: rel.to_column,
          type: rel.type || 'one-to-many',
          name: rel.name || `${rel.from_entity}_${rel.from_column}_fk`,
          enforced: rel.enforced || false,
          orphanCount: relProfile ? relProfile.orphan_count : 0,
          childRows: relProfile ? relProfile.child_row_count : null,
          maxChildren: relProfile ? relProfile.max_children_per_parent : null,
        }
      })
    }

    if (kind === 'odm' && model.object_properties) {
      return model.object_properties.map((prop) => ({
        id: `${prop.domain}->${prop.range}`,
        fromEntity: prop.domain,
        fromColumn: prop.predicate,
        toEntity: prop.range,
        toColumn: 'Class',
        type: 'semantic-predicate',
        name: prop.predicate,
        enforced: true,
        orphanCount: 0,
      }))
    }

    return []
  }, [kind, model, profile])

  const filtered = useMemo(() => {
    if (!search.trim()) return relationships
    const q = search.toLowerCase()
    return relationships.filter(
      (r) =>
        r.fromEntity.toLowerCase().includes(q) ||
        r.fromColumn.toLowerCase().includes(q) ||
        r.toEntity.toLowerCase().includes(q) ||
        r.toColumn.toLowerCase().includes(q) ||
        (r.name && r.name.toLowerCase().includes(q)),
    )
  }, [relationships, search])

  if (!isOpen) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-sm">
      <div className="flex max-h-[85vh] w-full max-w-4xl flex-col rounded-xl border border-slate-200 bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              Model Relationships <span className="text-sm font-normal text-slate-500">({relationships.length} total)</span>
            </h2>
            <p className="text-xs text-slate-500">
              Detailed foreign key constraints, cardinalities, and data profiling orphan analysis for {kind.toUpperCase()}.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            ✕
          </button>
        </div>

        {/* Search Bar */}
        <div className="border-b border-slate-100 bg-slate-50 px-6 py-3">
          <input
            type="text"
            className="input text-xs"
            placeholder="Search by source table, column, target table, or FK name…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>

        {/* Relationships Table */}
        <div className="flex-1 overflow-y-auto p-6">
          {filtered.length === 0 ? (
            <div className="py-12 text-center text-sm text-slate-400">
              No relationships match your search query.
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-100 font-semibold text-slate-700">
                  <tr>
                    <th className="px-4 py-2.5">Source Entity & Column</th>
                    <th className="px-4 py-2.5">Type</th>
                    <th className="px-4 py-2.5">Target Entity & Column</th>
                    <th className="px-4 py-2.5">Constraint</th>
                    <th className="px-4 py-2.5">Profiling Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 bg-white">
                  {filtered.map((rel) => (
                    <tr
                      key={rel.id}
                      className="cursor-pointer transition-colors hover:bg-slate-50"
                      onClick={() => {
                        if (onSelectEntity) onSelectEntity(rel.fromEntity)
                        onClose()
                      }}
                    >
                      <td className="px-4 py-3 font-mono font-medium text-slate-900">
                        <span className="text-blue-600 font-semibold">{rel.fromEntity}</span>
                        <span className="text-slate-400">.</span>
                        <span className="text-slate-700">{rel.fromColumn}</span>
                      </td>

                      <td className="px-4 py-3">
                        <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                          {rel.type === 'one-to-one' ? '1 : 1' : '1 : N'}
                        </span>
                      </td>

                      <td className="px-4 py-3 font-mono font-medium text-slate-900">
                        <span className="text-emerald-600 font-semibold">{rel.toEntity}</span>
                        <span className="text-slate-400">.</span>
                        <span className="text-slate-700">{rel.toColumn}</span>
                      </td>

                      <td className="px-4 py-3 text-slate-600">
                        <div className="flex flex-col gap-0.5">
                          <span className="truncate text-[11px] font-mono text-slate-500" title={rel.name}>
                            {rel.name}
                          </span>
                          <span className="inline-block w-fit rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700 border border-amber-200">
                            {rel.enforced ? 'ENFORCED' : 'NOT ENFORCED'}
                          </span>
                        </div>
                      </td>

                      <td className="px-4 py-3">
                        {rel.orphanCount > 0 ? (
                          <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2.5 py-1 text-[11px] font-semibold text-red-800">
                            ⚠ {rel.orphanCount.toLocaleString()} orphan rows
                          </span>
                        ) : profile ? (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-medium text-emerald-800">
                            ✓ Verified (0 orphans)
                          </span>
                        ) : (
                          <span className="text-[11px] text-slate-400">Not profiled</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-6 py-3 text-xs text-slate-500">
          <span>Click any row to jump to that entity on the diagram canvas.</span>
          <button type="button" className="btn-secondary !py-1.5 !text-xs" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  )
}
