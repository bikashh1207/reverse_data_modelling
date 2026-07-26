import { useMemo, useState } from 'react'

/**
 * The glossary, in whichever of its two shapes the user is looking at.
 *
 * A column glossary is keyed by (table, column); a term glossary is keyed by
 * business term. One upload populates both — the column rows are rolled up
 * into terms — so both views are always available and the tabs are a reading
 * choice rather than a consequence of what was uploaded.
 */
export default function GlossaryTable({ terms, columns, openQuestions, onDeleteTerm }) {
  const [view, setView] = useState('terms')
  const [search, setSearch] = useState('')
  const [domain, setDomain] = useState('')

  const domains = useMemo(
    () => [...new Set(terms.map((t) => t.domain).filter(Boolean))].sort(),
    [terms],
  )

  const filteredTerms = useMemo(() => {
    const needle = search.toLowerCase()
    return terms.filter(
      (term) =>
        (!domain || term.domain === domain) &&
        (!needle ||
          term.term.toLowerCase().includes(needle) ||
          (term.definition || '').toLowerCase().includes(needle) ||
          (term.synonyms || []).some((s) => s.toLowerCase().includes(needle))),
    )
  }, [terms, search, domain])

  const filteredColumns = useMemo(() => {
    const needle = search.toLowerCase()
    return columns.filter(
      (row) =>
        (!domain || row.regulatory_tag === domain || row.business_entity === domain) &&
        (!needle ||
          row.physical_column.toLowerCase().includes(needle) ||
          row.table_name.toLowerCase().includes(needle) ||
          row.business_term.toLowerCase().includes(needle) ||
          row.definition.toLowerCase().includes(needle)),
    )
  }, [columns, search, domain])

  const tabs = [
    { id: 'terms', label: `Business terms (${terms.length})` },
    { id: 'columns', label: `Columns (${columns.length})` },
    { id: 'questions', label: `Open questions (${openQuestions.length})` },
  ]

  return (
    <div className="card overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-3 py-2">
        <div className="flex rounded-md border border-slate-300 p-0.5">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setView(tab.id)}
              className={`rounded px-2.5 py-1 text-xs transition-colors ${
                view === tab.id ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <input
          className="input ml-auto max-w-xs !py-1.5 !text-xs"
          placeholder="Search…"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        {domains.length > 0 && (
          <select
            className="input max-w-[12rem] !py-1.5 !text-xs"
            value={domain}
            onChange={(event) => setDomain(event.target.value)}
          >
            <option value="">All domains</option>
            {domains.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        )}
      </div>

      <div className="max-h-[28rem] overflow-auto">
        {view === 'terms' && (
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-3 py-2 font-semibold">Term</th>
                <th className="px-3 py-2 font-semibold">Domain</th>
                <th className="px-3 py-2 font-semibold">Definition</th>
                <th className="px-3 py-2 font-semibold">Source tables</th>
                <th className="w-8" />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredTerms.map((term) => (
                <tr key={term.term} className="align-top hover:bg-slate-50">
                  <td className="px-3 py-2 font-medium text-slate-900">
                    {term.term}
                    {term.synonyms?.length > 0 && (
                      <div className="text-[10px] font-normal text-slate-400">
                        aka {term.synonyms.join(', ')}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2 text-slate-600">{term.domain || '—'}</td>
                  <td className="max-w-md px-3 py-2 leading-relaxed text-slate-600">
                    {term.definition || '—'}
                  </td>
                  <td className="px-3 py-2 font-mono text-[10px] text-slate-500">
                    {term.source_tables?.join(', ') || '—'}
                  </td>
                  <td className="px-2 py-2">
                    {onDeleteTerm && (
                      <button
                        type="button"
                        onClick={() => onDeleteTerm(term.term)}
                        className="text-slate-300 hover:text-red-600"
                        title={`Delete ${term.term}`}
                      >
                        &times;
                      </button>
                    )}
                  </td>
                </tr>
              ))}
              {filteredTerms.length === 0 && <EmptyRow colSpan={5} />}
            </tbody>
          </table>
        )}

        {view === 'columns' && (
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-3 py-2 font-semibold">Table</th>
                <th className="px-3 py-2 font-semibold">Column</th>
                <th className="px-3 py-2 font-semibold">Type</th>
                <th className="px-3 py-2 font-semibold">Business term</th>
                <th className="px-3 py-2 font-semibold">Tag</th>
                <th className="px-3 py-2 font-semibold">Definition</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredColumns.map((row) => (
                <tr
                  key={`${row.table_name}.${row.physical_column}`}
                  className="align-top hover:bg-slate-50"
                >
                  <td className="px-3 py-2 font-mono text-[10px] text-slate-500">
                    {row.table_name}
                  </td>
                  <td className="px-3 py-2 font-medium text-slate-900">
                    {row.physical_column || <em className="text-slate-400">entity</em>}
                  </td>
                  <td className="px-3 py-2 font-mono text-[10px] text-slate-500">
                    {row.data_type}
                    {row.is_nullable && (
                      <span className="ml-1 text-slate-300">
                        {row.is_nullable === 'NO' ? 'not null' : 'null'}
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-slate-700">{row.business_term || '—'}</td>
                  <td className="px-3 py-2">
                    {row.regulatory_tag && (
                      <span className="chip bg-slate-100 text-[10px] text-slate-600">
                        {row.regulatory_tag}
                      </span>
                    )}
                  </td>
                  <td className="max-w-md px-3 py-2 leading-relaxed text-slate-600">
                    {row.definition || '—'}
                  </td>
                </tr>
              ))}
              {filteredColumns.length === 0 && <EmptyRow colSpan={6} />}
            </tbody>
          </table>
        )}

        {view === 'questions' && (
          <div className="divide-y divide-slate-100">
            {openQuestions.map((row) => (
              <div key={`${row.table_name}.${row.physical_column}`} className="px-4 py-3">
                <p className="font-mono text-[11px] text-slate-500">
                  {row.table_name}.{row.physical_column}
                </p>
                <p className="mt-0.5 text-xs leading-relaxed text-slate-700">{row.open_question}</p>
              </div>
            ))}
            {openQuestions.length === 0 && (
              <p className="px-4 py-6 text-xs text-slate-400">
                No open questions. A glossary that raises none has either been fully reviewed or
                was not written by someone reading the schema closely.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

function EmptyRow({ colSpan }) {
  return (
    <tr>
      <td colSpan={colSpan} className="px-3 py-6 text-center text-xs text-slate-400">
        Nothing matches those filters.
      </td>
    </tr>
  )
}
