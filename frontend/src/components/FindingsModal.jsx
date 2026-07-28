import { useMemo, useState } from 'react'

export default function FindingsModal({ profile, initialSeverity = 'all', onClose }) {
  const [activeTab, setActiveTab] = useState(initialSeverity)
  const [filterText, setFilterText] = useState('')

  const findings = useMemo(() => profile?.findings || [], [profile])

  const counts = useMemo(() => {
    return {
      all: findings.length,
      error: findings.filter((f) => f.severity === 'error').length,
      warning: findings.filter((f) => f.severity === 'warning').length,
      info: findings.filter((f) => f.severity === 'info').length,
    }
  }, [findings])

  const filteredFindings = useMemo(() => {
    return findings.filter((f) => {
      const matchesTab = activeTab === 'all' || f.severity === activeTab
      const query = filterText.trim().toLowerCase()
      const matchesQuery =
        !query ||
        f.target.toLowerCase().includes(query) ||
        f.message.toLowerCase().includes(query) ||
        (f.category && f.category.toLowerCase().includes(query))
      return matchesTab && matchesQuery
    })
  }, [findings, activeTab, filterText])

  const severityBadge = (severity) => {
    switch (severity) {
      case 'error':
        return <span className="chip bg-red-100 text-red-800 font-semibold uppercase text-[10px]">Error</span>
      case 'warning':
        return <span className="chip bg-amber-100 text-amber-800 font-semibold uppercase text-[10px]">Warning</span>
      case 'info':
      default:
        return <span className="chip bg-slate-100 text-slate-700 font-semibold uppercase text-[10px]">Note</span>
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-sm animate-fadeIn">
      <div
        className="flex max-h-[85vh] w-full max-w-3xl flex-col rounded-xl bg-white shadow-2xl ring-1 ring-slate-900/10 overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-6 py-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Data Profiling Findings ({counts.all})
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Discovered from {profile?.source || 'data source'} inspecting row counts, foreign key integrity, and nullability.
            </p>
          </div>
          <button
            type="button"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700 transition-colors"
            onClick={onClose}
          >
            ✕
          </button>
        </div>

        {/* Filters & Search */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-6 py-3 bg-white">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setActiveTab('all')}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                activeTab === 'all'
                  ? 'bg-slate-900 text-white'
                  : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              All ({counts.all})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('error')}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                activeTab === 'error'
                  ? 'bg-red-700 text-white'
                  : 'text-red-700 hover:bg-red-50'
              }`}
            >
              Errors ({counts.error})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('warning')}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                activeTab === 'warning'
                  ? 'bg-amber-600 text-white'
                  : 'text-amber-700 hover:bg-amber-50'
              }`}
            >
              Warnings ({counts.warning})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('info')}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                activeTab === 'info'
                  ? 'bg-slate-700 text-white'
                  : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              Notes ({counts.info})
            </button>
          </div>

          <input
            type="text"
            placeholder="Filter target or message…"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            className="input !w-48 !py-1 !text-xs"
          />
        </div>

        {/* Findings List */}
        <div className="flex-1 overflow-y-auto p-6 space-y-3 bg-slate-50/50">
          {filteredFindings.length === 0 ? (
            <div className="py-12 text-center text-xs text-slate-400">
              No profiling findings match the selected filter.
            </div>
          ) : (
            filteredFindings.map((finding, idx) => (
              <div
                key={`${finding.target}-${idx}`}
                className={`rounded-lg border bg-white p-4 shadow-sm transition-all ${
                  finding.severity === 'error'
                    ? 'border-red-200 hover:border-red-300'
                    : finding.severity === 'warning'
                    ? 'border-amber-200 hover:border-amber-300'
                    : 'border-slate-200 hover:border-slate-300'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {severityBadge(finding.severity)}
                    <span className="font-mono text-xs font-semibold text-slate-900">
                      {finding.target}
                    </span>
                  </div>
                  {finding.category && (
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] text-slate-500">
                      {finding.category}
                    </span>
                  )}
                </div>

                <p className="mt-2 text-xs leading-relaxed text-slate-700">
                  {finding.message}
                </p>

                {finding.details && (
                  <div className="mt-2 rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-600 border border-slate-100">
                    {typeof finding.details === 'object'
                      ? JSON.stringify(finding.details, null, 2)
                      : String(finding.details)}
                  </div>
                )}
              </div>
            ))
          )}
        </div>

        {/* Footer */}
        <div className="flex justify-end border-t border-slate-200 bg-slate-50 px-6 py-3">
          <button type="button" className="btn-secondary !py-1.5 !text-xs" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  )
}
