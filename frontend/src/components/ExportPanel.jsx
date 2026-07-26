import { useEffect, useState } from 'react'

import api, { downloadBlob, errorMessage } from '../services/api.js'
import { MODEL_THEME } from '../lib/modelGraph.js'

const FORMATS = [
  { id: 'json', label: 'JSON', extension: 'json' },
  { id: 'yaml', label: 'YAML', extension: 'yaml' },
  { id: 'mermaid', label: 'Mermaid', extension: 'mmd' },
]

/**
 * One model, in one format, with a preview before the download.
 *
 * The preview matters more than it looks: an export is usually pasted into
 * something else, and seeing the first screenful is how you find out whether
 * it is the shape you expected before committing it to a file.
 */
export default function ExportPanel({ kind, available }) {
  const [format, setFormat] = useState('json')
  const [content, setContent] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [copied, setCopied] = useState(false)

  const theme = MODEL_THEME[kind]

  useEffect(() => {
    if (!available) {
      setContent('')
      return undefined
    }
    let cancelled = false
    setLoading(true)
    setError(null)
    api
      .exportModel(kind, format)
      .then((text) => {
        if (cancelled) return
        // JSON comes back parsed by axios; re-serialise it for display.
        setContent(typeof text === 'string' ? text : JSON.stringify(text, null, 2))
      })
      .catch((exc) => !cancelled && setError(errorMessage(exc)))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [kind, format, available])

  const download = async () => {
    try {
      const blob = await api.exportBlob(kind, format)
      const extension = FORMATS.find((f) => f.id === format).extension
      downloadBlob(blob, `${kind}.${extension}`)
    } catch (exc) {
      setError(errorMessage(exc))
    }
  }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(content)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setError('The clipboard is not available in this browser context.')
    }
  }

  return (
    <div className="card flex flex-col overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-3 py-2">
        <span className={`chip ${theme.chip}`}>{kind.toUpperCase()}</span>
        <span className="text-xs text-slate-500">{theme.label} model</span>

        <div className="ml-auto flex items-center gap-1">
          <div className="flex rounded-md border border-slate-300 p-0.5">
            {FORMATS.map((option) => (
              <button
                key={option.id}
                type="button"
                disabled={!available}
                onClick={() => setFormat(option.id)}
                className={`rounded px-2 py-1 text-xs transition-colors disabled:opacity-40 ${
                  format === option.id
                    ? 'bg-slate-800 text-white'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                {option.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn-secondary !px-2 !py-1 !text-xs"
            disabled={!available || !content}
            onClick={copy}
          >
            {copied ? 'Copied' : 'Copy'}
          </button>
          <button
            type="button"
            className="btn-primary !px-2 !py-1 !text-xs"
            disabled={!available}
            onClick={download}
          >
            Download
          </button>
        </div>
      </div>

      <div className="max-h-80 overflow-auto bg-slate-900">
        {!available && (
          <p className="px-4 py-6 text-xs text-slate-400">
            No {kind.toUpperCase()} generated yet.
          </p>
        )}
        {available && loading && <p className="px-4 py-6 text-xs text-slate-400">Loading…</p>}
        {available && error && <p className="px-4 py-6 text-xs text-red-400">{error}</p>}
        {available && !loading && !error && (
          <pre className="px-4 py-3 font-mono text-[11px] leading-relaxed text-slate-100">
            {content}
          </pre>
        )}
      </div>
    </div>
  )
}
