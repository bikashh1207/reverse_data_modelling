import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import api, { errorMessage } from '../services/api.js'
import { useSession } from '../state/SessionContext.jsx'
import FileDrop from '../components/FileDrop.jsx'

const SOURCES = [
  {
    id: 'ddl',
    title: 'DDL file',
    blurb: 'A .sql script of CREATE TABLE statements. No credentials, no network, no query cost.',
    accept: '.sql,.txt,text/plain',
    label: 'Drop a .sql file, or click to browse',
  },
  {
    id: 'bigquery',
    title: 'BigQuery',
    blurb: 'A service-account key. Held in memory for the session only, never written to disk.',
    accept: '.json,application/json',
    label: 'Drop a service-account JSON key, or click to browse',
  },
]

function Section({ title, children, description }) {
  return (
    <section className="card p-5">
      <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
      {description && <p className="mt-0.5 text-xs text-slate-500">{description}</p>}
      <div className="mt-4">{children}</div>
    </section>
  )
}

export default function ConnectionPage() {
  const navigate = useNavigate()
  const { session, connect, setModel, refreshSession } = useSession()

  const [source, setSource] = useState('ddl')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)

  const [projects, setProjects] = useState([])
  const [datasets, setDatasets] = useState([])
  const [tables, setTables] = useState([])
  const [project, setProject] = useState('')
  const [dataset, setDataset] = useState('')
  const [selected, setSelected] = useState(new Set())
  const [filter, setFilter] = useState('')
  const [generating, setGenerating] = useState(false)

  const connected = Boolean(session?.connected)

  // -- discovery -----------------------------------------------------------

  useEffect(() => {
    if (!connected) {
      setProjects([])
      return
    }
    api
      .projects()
      .then((list) => {
        setProjects(list)
        setProject((current) => current || list[0]?.project_id || '')
      })
      .catch((exc) => setError(errorMessage(exc)))
  }, [connected])

  useEffect(() => {
    if (!connected || !project) return
    api
      .datasets(project)
      .then((list) => {
        setDatasets(list)
        setDataset((current) =>
          list.some((d) => d.dataset_id === current) ? current : list[0]?.dataset_id || '',
        )
      })
      .catch((exc) => setError(errorMessage(exc)))
  }, [connected, project])

  useEffect(() => {
    if (!connected || !project || !dataset) {
      setTables([])
      return
    }
    api
      .tables(project, dataset)
      .then((list) => {
        setTables(list)
        // Everything selected by default: the common case is the whole dataset,
        // and starting from nothing makes that the slowest path.
        setSelected(new Set(list.map((t) => t.table_id)))
      })
      .catch((exc) => setError(errorMessage(exc)))
  }, [connected, project, dataset])

  // -- actions -------------------------------------------------------------

  const onFile = useCallback(
    async (file) => {
      setBusy(true)
      setError(null)
      setNotice(null)
      try {
        const response = await connect(file, source)
        setProject(response.project_id || '')
        setNotice(
          source === 'ddl'
            ? `Parsed ${file.name}. Structure only — row counts need a live warehouse.`
            : `Connected as ${response.service_account_email}.`,
        )
      } catch (exc) {
        setError(errorMessage(exc, 'Could not open a session with that file.'))
      } finally {
        setBusy(false)
      }
    },
    [connect, source],
  )

  const toggle = (tableId) => {
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(tableId)) next.delete(tableId)
      else next.add(tableId)
      return next
    })
  }

  const introspect = async () => {
    setGenerating(true)
    setError(null)
    try {
      const pdm = await api.generatePdm({
        project_id: project,
        dataset_id: dataset,
        // An empty list means "everything", which is also what the backend
        // does with it — so send it rather than enumerating every table.
        table_ids: selected.size === tables.length ? [] : [...selected],
      })
      setModel('pdm', pdm)
      await refreshSession()
      navigate('/models')
    } catch (exc) {
      setError(errorMessage(exc, 'Schema introspection failed.'))
    } finally {
      setGenerating(false)
    }
  }

  const visible = tables.filter((t) =>
    filter ? t.table_id.toLowerCase().includes(filter.toLowerCase()) : true,
  )

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      {/* Hero Overview Header */}
      <div className="rounded-xl border border-slate-200 bg-gradient-to-r from-slate-900 via-slate-800 to-indigo-950 p-6 text-white shadow-lg">
        <div className="flex flex-col gap-3">
          <div className="flex items-center gap-2">
            <span className="rounded-full bg-indigo-500/20 px-3 py-1 text-xs font-semibold text-indigo-300 ring-1 ring-inset ring-indigo-500/30">
              Enterprise Data Architecture
            </span>
            <span className="rounded-full bg-emerald-500/20 px-3 py-1 text-xs font-semibold text-emerald-300 ring-1 ring-inset ring-emerald-500/30">
              AI-Powered Pipeline
            </span>
          </div>
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">
            Reverse Data Modeling Studio
          </h1>
          <p className="max-w-2xl text-sm leading-relaxed text-slate-300">
            Reverse-engineer verified <strong>Physical (PDM)</strong>, <strong>Logical (LDM)</strong>, 
            <strong>Conceptual (CDM)</strong>, and <strong>Ontology Knowledge Graph (ODM)</strong> models 
            from live BigQuery datasets or offline SQL DDL files — enriched with business glossaries.
          </p>
        </div>

        <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg border border-slate-700/60 bg-slate-800/60 p-3.5 backdrop-blur">
            <div className="flex items-center gap-2 text-xs font-semibold text-blue-400">
              <span className="h-2 w-2 rounded-full bg-blue-400" />
              1. Physical (PDM)
            </div>
            <p className="mt-1 text-[11px] text-slate-300">
              Deterministic schema introspection. Extracts tables, types, PKs, and FK constraints without hallucination.
            </p>
          </div>

          <div className="rounded-lg border border-slate-700/60 bg-slate-800/60 p-3.5 backdrop-blur">
            <div className="flex items-center gap-2 text-xs font-semibold text-emerald-400">
              <span className="h-2 w-2 rounded-full bg-emerald-400" />
              2. Logical (LDM)
            </div>
            <p className="mt-1 text-[11px] text-slate-300">
              Business terminology alignment using Claude LLM or rules engine with business glossary definitions.
            </p>
          </div>

          <div className="rounded-lg border border-slate-700/60 bg-slate-800/60 p-3.5 backdrop-blur">
            <div className="flex items-center gap-2 text-xs font-semibold text-amber-400">
              <span className="h-2 w-2 rounded-full bg-amber-400" />
              3. Conceptual (CDM)
            </div>
            <p className="mt-1 text-[11px] text-slate-300">
              Domain concept aggregation clustering entities into high-level enterprise business domains.
            </p>
          </div>

          <div className="rounded-lg border border-slate-700/60 bg-slate-800/60 p-3.5 backdrop-blur">
            <div className="flex items-center gap-2 text-xs font-semibold text-purple-400">
              <span className="h-2 w-2 rounded-full bg-purple-400" />
              4. Ontology (ODM)
            </div>
            <p className="mt-1 text-[11px] text-slate-300">
              Semantic RDF/OWL Knowledge Graph generation with class hierarchy and property predicates.
            </p>
          </div>
        </div>
      </div>

        <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {notice}
        </div>
      )}

      <Section title="1. Source">
        <div className="grid gap-3 sm:grid-cols-2">
          {SOURCES.map((option) => (
            <button
              key={option.id}
              type="button"
              onClick={() => setSource(option.id)}
              className={`rounded-lg border p-3 text-left transition-colors ${
                source === option.id
                  ? 'border-slate-800 bg-slate-50 ring-1 ring-slate-800'
                  : 'border-slate-200 hover:border-slate-400'
              }`}
            >
              <div className="text-sm font-medium text-slate-900">{option.title}</div>
              <p className="mt-1 text-xs leading-relaxed text-slate-500">{option.blurb}</p>
            </button>
          ))}
        </div>

        <div className="mt-4">
          <FileDrop
            accept={SOURCES.find((s) => s.id === source).accept}
            label={SOURCES.find((s) => s.id === source).label}
            hint={
              source === 'bigquery'
                ? 'The key is never written to disk, returned in a response, or written to a log.'
                : 'Metadata tables such as data_glossary are skipped automatically.'
            }
            onFile={onFile}
            busy={busy}
          />
        </div>
      </Section>

      {session && !session.connected && (
        <div className="rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          This session&apos;s credentials are no longer in memory. Your glossary and generated
          models are intact — re-upload the key above to continue.
        </div>
      )}

      {connected && (
        <>
          <Section title="2. Scope" description="Project, dataset, and which tables to introspect.">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="label" htmlFor="project">
                  Project
                </label>
                <select
                  id="project"
                  className="input"
                  value={project}
                  onChange={(event) => setProject(event.target.value)}
                >
                  {projects.map((item) => (
                    <option key={item.project_id} value={item.project_id}>
                      {item.project_id}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="dataset">
                  Dataset
                </label>
                <select
                  id="dataset"
                  className="input"
                  value={dataset}
                  onChange={(event) => setDataset(event.target.value)}
                >
                  {datasets.map((item) => (
                    <option key={item.dataset_id} value={item.dataset_id}>
                      {item.dataset_id}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="mt-5">
              <div className="mb-2 flex items-center justify-between gap-3">
                <label className="label mb-0" htmlFor="table-filter">
                  Tables ({selected.size} of {tables.length} selected)
                </label>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    className="text-xs text-slate-500 hover:underline"
                    onClick={() => setSelected(new Set(tables.map((t) => t.table_id)))}
                  >
                    All
                  </button>
                  <button
                    type="button"
                    className="text-xs text-slate-500 hover:underline"
                    onClick={() => setSelected(new Set())}
                  >
                    None
                  </button>
                </div>
              </div>

              <input
                id="table-filter"
                className="input mb-2"
                placeholder="Filter tables…"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
              />

              <div className="max-h-72 overflow-y-auto rounded-md border border-slate-200">
                {visible.map((table) => (
                  <label
                    key={table.table_id}
                    className="flex cursor-pointer items-center gap-3 border-b border-slate-100 px-3 py-2 last:border-0 hover:bg-slate-50"
                  >
                    <input
                      type="checkbox"
                      checked={selected.has(table.table_id)}
                      onChange={() => toggle(table.table_id)}
                      className="h-4 w-4 rounded border-slate-300"
                    />
                    <span className="flex-1 truncate text-sm text-slate-800">
                      {table.table_id}
                    </span>
                    <span className="shrink-0 text-xs text-slate-400">
                      {table.row_count != null
                        ? `${table.row_count.toLocaleString()} rows`
                        : 'row count unavailable'}
                    </span>
                  </label>
                ))}
                {visible.length === 0 && (
                  <p className="px-3 py-4 text-sm text-slate-400">No tables match that filter.</p>
                )}
              </div>
            </div>
          </Section>

          <div className="flex items-center justify-end gap-3">
            <span className="text-xs text-slate-500">
              {selected.size === 0 ? 'Select at least one table.' : 'Deterministic — no LLM involved.'}
            </span>
            <button
              type="button"
              className="btn-primary"
              disabled={generating || selected.size === 0}
              onClick={introspect}
            >
              {generating ? 'Introspecting…' : 'Introspect schema'}
            </button>
          </div>
        </>
      )}
    </div>
  )
}
