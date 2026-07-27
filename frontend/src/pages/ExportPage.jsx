import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import api, { downloadBlob, errorMessage } from '../services/api.js'
import { useSession } from '../state/SessionContext.jsx'
import ExportPanel from '../components/ExportPanel.jsx'
import { svgToPdf } from '../lib/clientPdf.js'

const KINDS = ['pdm', 'ldm', 'cdm', 'odm']

export default function ExportPage() {
  const navigate = useNavigate()
  const { session, models, profile, glossary } = useSession()

  const [bundleFormat, setBundleFormat] = useState('json')
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)

  const anyModel = KINDS.some((kind) => models[kind])

  const downloadTurtle = async () => {
    setBusy('turtle')
    try {
      const ttlText = await api.exportTurtle()
      const blob = new Blob([ttlText], { type: 'text/turtle;charset=utf-8' })
      downloadBlob(blob, 'ontology.ttl')
    } catch (exc) {
      setError(errorMessage(exc, 'Turtle export failed.'))
    } finally {
      setBusy(null)
    }
  }

  const downloadAll = async () => {
    setBusy('zip')
    setError(null)
    try {
      const blob = await api.exportAll(bundleFormat)
      downloadBlob(blob, 'data_models.zip')
    } catch (exc) {
      setError(errorMessage(exc, 'The bundle could not be built.'))
    } finally {
      setBusy(null)
    }
  }

  const downloadPdf = async (kind) => {
    setBusy(kind)
    setError(null)
    setNotice(null)
    let svg
    try {
      svg = await api.chartSvg(kind)
    } catch (exc) {
      setError(errorMessage(exc, 'The diagram could not be rendered.'))
      setBusy(null)
      return
    }

    try {
      const blob = await api.exportPdf({ svg, title: `credit_risk_${kind}`, landscape: true })
      downloadBlob(blob, `${kind}.pdf`)
    } catch (exc) {
      if (exc?.response?.status === 501) {
        // The backend has no headless browser. That is a deployment fact, not
        // an error the user can act on, so fall back rather than reporting it.
        try {
          await svgToPdf(svg, `${kind}.pdf`)
          setNotice('Rendered in the browser — the backend has no headless browser available.')
        } catch (fallbackError) {
          setError(fallbackError.message)
        }
      } else {
        setError(errorMessage(exc, 'The PDF could not be generated.'))
      }
    } finally {
      setBusy(null)
    }
  }

  if (!session) {
    return (
      <div className="mx-auto max-w-3xl p-6">
        <div className="card p-6 text-sm text-slate-600">
          Connect a schema source first.
          <button type="button" className="btn-primary ml-3" onClick={() => navigate('/connect')}>
            Go to Connect
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-lg font-semibold text-slate-900">Export</h1>
          <p className="text-sm text-slate-500">
            Serialisation only — nothing here re-derives a model, so an export is the same model
            you reviewed on screen.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            className="input !w-auto !py-1.5 !text-xs"
            value={bundleFormat}
            onChange={(event) => setBundleFormat(event.target.value)}
          >
            <option value="json">JSON bundle</option>
            <option value="yaml">YAML bundle</option>
            <option value="mermaid">Mermaid bundle</option>
          </select>
          <button
            type="button"
            className="btn-primary"
            disabled={!anyModel || busy === 'zip'}
            onClick={downloadAll}
          >
            {busy === 'zip' ? 'Bundling…' : 'Download all (ZIP)'}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-md border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700">
          {notice}
        </div>
      )}

      <div className="card p-4">
        <h2 className="text-sm font-semibold text-slate-900">What the bundle contains</h2>
        <ul className="mt-2 grid gap-1 text-xs text-slate-600 sm:grid-cols-2">
          <li>
            {KINDS.filter((k) => models[k]).length} of 3 models as{' '}
            <span className="font-mono">.{bundleFormat === 'mermaid' ? 'mmd' : bundleFormat}</span>
          </li>
          <li>An SVG diagram per model, under <span className="font-mono">diagrams/</span></li>
          <li>
            {glossary.columns.length > 0
              ? `${glossary.columns.length} glossary column entries as CSV`
              : 'No glossary loaded'}
          </li>
          <li>{profile ? 'The profile report as JSON' : 'No profile run'}</li>
        </ul>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        {KINDS.map((kind) => (
          <div key={kind} className="space-y-2">
            <ExportPanel kind={kind} available={Boolean(models[kind])} />
            <div className="flex justify-end gap-2">
              {kind === 'odm' && (
                <button
                  type="button"
                  className="btn-secondary !py-1.5 !text-xs !bg-purple-50 !text-purple-700 hover:!bg-purple-100"
                  disabled={!models.odm || busy === 'turtle'}
                  onClick={downloadTurtle}
                >
                  {busy === 'turtle' ? 'Exporting…' : 'Export RDF Turtle (.ttl)'}
                </button>
              )}
              <button
                type="button"
                className="btn-secondary !py-1.5 !text-xs"
                disabled={!models[kind] || busy === kind}
                onClick={() => downloadPdf(kind)}
              >
                {busy === kind ? 'Rendering…' : `${kind.toUpperCase()} diagram as PDF`}
              </button>
            </div>
          </div>
        ))}

        {profile && (
          <div className="card p-4">
            <h2 className="text-sm font-semibold text-slate-900">Profile report</h2>
            <p className="mt-1 text-xs text-slate-500">
              {Object.values(profile.row_counts || {}).reduce((a, b) => a + b, 0).toLocaleString()}{' '}
              rows across {Object.keys(profile.row_counts || {}).length} tables, from{' '}
              <span className="font-mono">{profile.source}</span>.
            </p>
            <div className="mt-3 max-h-64 space-y-1.5 overflow-auto">
              {(profile.findings || []).map((finding, index) => (
                <div
                  key={`${finding.target}-${index}`}
                  className={`rounded border px-2 py-1.5 text-[11px] leading-snug ${
                    finding.severity === 'error'
                      ? 'border-red-200 bg-red-50 text-red-800'
                      : finding.severity === 'warning'
                        ? 'border-amber-200 bg-amber-50 text-amber-800'
                        : 'border-slate-200 bg-slate-50 text-slate-600'
                  }`}
                >
                  <span className="font-mono font-semibold">{finding.target}</span>
                  <p className="mt-0.5">{finding.message}</p>
                </div>
              ))}
              {(profile.findings || []).length === 0 && (
                <p className="text-xs text-slate-400">No findings — the data matches the model.</p>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
