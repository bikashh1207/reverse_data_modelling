import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import api, { errorMessage } from '../services/api.js'
import { useSession } from '../state/SessionContext.jsx'
import FileDrop from '../components/FileDrop.jsx'
import GlossaryTable from '../components/GlossaryTable.jsx'

const TABS = [
  { id: 'upload', label: 'File upload' },
  { id: 'manual', label: 'Manual entry' },
  { id: 'api', label: 'API status' },
]

// The canonical fields a column mapping can target. Aliases are resolved
// server-side, so this is only needed when a file uses headers the backend
// cannot recognise on its own.
const MAPPABLE = ['term', 'definition', 'synonyms', 'source_tables', 'domain']

const EMPTY_TERM = { term: '', definition: '', synonyms: '', source_tables: '', domain: '' }

export default function GlossaryPage() {
  const navigate = useNavigate()
  const { session, glossary, refreshGlossary } = useSession()

  const [tab, setTab] = useState('upload')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)
  const [mapping, setMapping] = useState({})
  const [showMapping, setShowMapping] = useState(false)
  const [draft, setDraft] = useState(EMPTY_TERM)

  const hasSession = Boolean(session)

  const upload = async (file) => {
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      const clean = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v))
      const response = await api.uploadGlossary(file, clean)
      setResult(response)
      await refreshGlossary()
    } catch (exc) {
      setError(errorMessage(exc, 'The glossary could not be ingested.'))
    } finally {
      setBusy(false)
    }
  }

  const addTerm = async (event) => {
    event.preventDefault()
    if (!draft.term.trim()) return
    setBusy(true)
    setError(null)
    try {
      const response = await api.manualGlossary({
        terms: [
          {
            term: draft.term.trim(),
            definition: draft.definition.trim(),
            domain: draft.domain.trim(),
            synonyms: splitList(draft.synonyms),
            source_tables: splitList(draft.source_tables),
          },
        ],
        replace: false,
      })
      setResult(response)
      setDraft(EMPTY_TERM)
      await refreshGlossary()
    } catch (exc) {
      setError(errorMessage(exc, 'The term could not be saved.'))
    } finally {
      setBusy(false)
    }
  }

  const deleteTerm = async (term) => {
    try {
      await api.deleteTerm(term)
      await refreshGlossary()
    } catch (exc) {
      setError(errorMessage(exc))
    }
  }

  if (!hasSession) {
    return (
      <div className="mx-auto max-w-3xl p-6">
        <div className="card p-6 text-sm text-slate-600">
          Connect a schema source first — the glossary is stored against a session.
          <button type="button" className="btn-primary ml-3" onClick={() => navigate('/connect')}>
            Go to Connect
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      <div>
        <h1 className="text-lg font-semibold text-slate-900">Business glossary</h1>
        <p className="text-sm text-slate-500">
          The glossary supplies what a schema cannot: business names, domains, and which columns
          are genuinely mandatory. The logical and conceptual stages read it directly.
        </p>
      </div>

      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}

      <div className="card overflow-hidden">
        <div className="flex border-b border-slate-200">
          {TABS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`px-4 py-2.5 text-sm transition-colors ${
                tab === item.id
                  ? 'border-b-2 border-slate-800 font-medium text-slate-900'
                  : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="p-5">
          {tab === 'upload' && (
            <div className="space-y-4">
              <FileDrop
                accept=".csv,.xlsx,.xls,.json"
                label="Drop a CSV, Excel, or JSON glossary"
                hint="Column-level and term-level files are both accepted; the shape is detected from the headers."
                onFile={upload}
                busy={busy}
              />

              <div>
                <button
                  type="button"
                  onClick={() => setShowMapping((current) => !current)}
                  className="text-xs text-slate-500 hover:underline"
                >
                  {showMapping ? 'Hide' : 'Show'} column mapping
                </button>
                {showMapping && (
                  <div className="mt-3 grid gap-3 rounded-md border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2 lg:grid-cols-3">
                    <p className="col-span-full text-xs text-slate-500">
                      Only needed for headers the backend cannot recognise. Leave blank to let it
                      detect them.
                    </p>
                    {MAPPABLE.map((field) => (
                      <div key={field}>
                        <label className="label" htmlFor={`map-${field}`}>
                          {field.replace('_', ' ')}
                        </label>
                        <input
                          id={`map-${field}`}
                          className="input !py-1.5 !text-xs"
                          placeholder="header in your file"
                          value={mapping[field] || ''}
                          onChange={(event) =>
                            setMapping((current) => ({ ...current, [field]: event.target.value }))
                          }
                        />
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {tab === 'manual' && (
            <form onSubmit={addTerm} className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="label" htmlFor="term">
                  Term *
                </label>
                <input
                  id="term"
                  className="input"
                  required
                  value={draft.term}
                  onChange={(event) => setDraft({ ...draft, term: event.target.value })}
                  placeholder="Customer"
                />
              </div>
              <div>
                <label className="label" htmlFor="domain">
                  Domain
                </label>
                <input
                  id="domain"
                  className="input"
                  value={draft.domain}
                  onChange={(event) => setDraft({ ...draft, domain: event.target.value })}
                  placeholder="Counterparty"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="label" htmlFor="definition">
                  Definition
                </label>
                <textarea
                  id="definition"
                  className="input h-24 resize-y"
                  value={draft.definition}
                  onChange={(event) => setDraft({ ...draft, definition: event.target.value })}
                  placeholder="A party to whom the bank has extended, or may extend, credit."
                />
              </div>
              <div>
                <label className="label" htmlFor="synonyms">
                  Synonyms
                </label>
                <input
                  id="synonyms"
                  className="input"
                  value={draft.synonyms}
                  onChange={(event) => setDraft({ ...draft, synonyms: event.target.value })}
                  placeholder="Client, Counterparty, Borrower"
                />
              </div>
              <div>
                <label className="label" htmlFor="source_tables">
                  Source tables
                </label>
                <input
                  id="source_tables"
                  className="input"
                  value={draft.source_tables}
                  onChange={(event) => setDraft({ ...draft, source_tables: event.target.value })}
                  placeholder="customer, credit_facility"
                />
              </div>
              <div className="sm:col-span-2 flex justify-end">
                <button type="submit" className="btn-primary" disabled={busy}>
                  {busy ? 'Saving…' : 'Add term'}
                </button>
              </div>
            </form>
          )}

          {tab === 'api' && (
            <div className="space-y-3 text-sm text-slate-600">
              <p>
                A glossary can also be pushed straight to the API, which is how it would arrive
                from a data-catalogue integration rather than a person with a spreadsheet.
              </p>
              <pre className="overflow-x-auto rounded-md bg-slate-900 p-4 text-xs text-slate-100">
                {`POST /api/glossary/manual
X-Session-Id: ${session.session_id}
Content-Type: application/json

{
  "terms": [
    {
      "term": "Credit Exposure",
      "definition": "The amount at risk to a counterparty.",
      "domain": "Exposure",
      "synonyms": ["Exposure"],
      "source_tables": ["credit_exposure"]
    }
  ],
  "replace": false
}`}
              </pre>
              <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Stat label="Terms stored" value={glossary.terms.length} />
                <Stat label="Column entries" value={glossary.columns.length} />
                <Stat label="Open questions" value={glossary.open_questions.length} />
                <Stat
                  label="Tagged columns"
                  value={glossary.columns.filter((c) => c.regulatory_tag).length}
                />
              </dl>
            </div>
          )}
        </div>
      </div>

      {result && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
          Ingested as a <strong>{result.shape}</strong> glossary: {result.rows_read} rows read,{' '}
          {result.terms_stored} terms and {result.columns_stored} column entries stored.
          {result.warnings?.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-xs">
              {result.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <GlossaryTable
        terms={glossary.terms}
        columns={glossary.columns}
        openQuestions={glossary.open_questions}
        onDeleteTerm={deleteTerm}
      />

      <div className="flex items-center justify-end gap-3">
        <span className="text-xs text-slate-500">
          {glossary.terms.length === 0
            ? 'Without a glossary the logical model carries physical names and no definitions.'
            : `${glossary.terms.length} terms ready.`}
        </span>
        <button type="button" className="btn-primary" onClick={() => navigate('/models')}>
          Confirm glossary &amp; continue
        </button>
      </div>
    </div>
  )
}

function Stat({ label, value }) {
  return (
    <div className="rounded-md border border-slate-200 bg-white px-3 py-2">
      <dt className="text-[10px] uppercase tracking-wide text-slate-400">{label}</dt>
      <dd className="text-lg font-semibold text-slate-900">{value}</dd>
    </div>
  )
}

function splitList(value) {
  return value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}
