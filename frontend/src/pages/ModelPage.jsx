import { useCallback, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import api, { errorMessage } from '../services/api.js'
import { useSession } from '../state/SessionContext.jsx'
import ModelPanel from '../components/ModelPanel.jsx'
import { MODEL_THEME } from '../lib/modelGraph.js'

const KINDS = ['pdm', 'ldm', 'cdm']

const STATUS_TEXT = {
  pdm: 'Introspecting schema…',
  ldm: 'Mapping to glossary…',
  cdm: 'Abstracting to concepts…',
  profile: 'Profiling data…',
}

function StepIndicator({ state, label }) {
  const marks = {
    pending: { icon: '○', className: 'text-slate-300' },
    running: { icon: '◐', className: 'text-slate-800 animate-pulse' },
    done: { icon: '●', className: 'text-emerald-600' },
    failed: { icon: '×', className: 'text-red-600' },
    skipped: { icon: '–', className: 'text-slate-300' },
  }
  const mark = marks[state] || marks.pending

  return (
    <span className="flex items-center gap-1.5 text-xs">
      <span className={mark.className}>{mark.icon}</span>
      <span className={state === 'pending' ? 'text-slate-400' : 'text-slate-700'}>{label}</span>
    </span>
  )
}

export default function ModelPage() {
  const navigate = useNavigate()
  const { session, models, profile, glossary, claudeConfigured, setModel, setProfile, refreshSession } =
    useSession()

  const [tab, setTab] = useState('pdm')
  const [steps, setSteps] = useState({})
  const [running, setRunning] = useState(false)
  const [current, setCurrent] = useState(null)
  const [error, setError] = useState(null)

  const setStep = (key, state) => setSteps((s) => ({ ...s, [key]: state }))

  const generateAll = useCallback(async () => {
    setRunning(true)
    setError(null)
    setSteps({ pdm: 'pending', ldm: 'pending', cdm: 'pending', profile: 'pending' })

    try {
      // The PDM is regenerated only when there isn't one — it is deterministic,
      // and its scope was chosen on the Connect page rather than here.
      if (!models.pdm) {
        setCurrent('pdm')
        setStep('pdm', 'running')
        throw new Error(
          'No physical model yet. Choose a project, dataset, and tables on the Connect page first.',
        )
      }
      setStep('pdm', 'done')

      setCurrent('ldm')
      setStep('ldm', 'running')
      setModel('ldm', await api.generateLdm())
      setStep('ldm', 'done')

      setCurrent('cdm')
      setStep('cdm', 'running')
      setModel('cdm', await api.generateCdm())
      setStep('cdm', 'done')

      setCurrent('profile')
      setStep('profile', 'running')
      try {
        const report = await api.runProfile({})
        setProfile(report)
        // The PDM picks up observed row counts and nullability, so re-read it.
        setModel('pdm', await api.model('pdm'))
        setStep('profile', 'done')
      } catch {
        // No data to profile is the normal case for a DDL-only session. It is
        // not a pipeline failure, so it must not be reported as one.
        setStep('profile', 'skipped')
      }

      await refreshSession()
      setTab('ldm')
    } catch (exc) {
      setStep(current || 'ldm', 'failed')
      setError(errorMessage(exc, 'Model generation failed.'))
    } finally {
      setCurrent(null)
      setRunning(false)
    }
  }, [current, models.pdm, refreshSession, setModel, setProfile])

  const regenerate = async (kind) => {
    setRunning(true)
    setError(null)
    setStep(kind, 'running')
    try {
      const model = kind === 'ldm' ? await api.generateLdm() : await api.generateCdm()
      setModel(kind, model)
      setStep(kind, 'done')
    } catch (exc) {
      setStep(kind, 'failed')
      setError(errorMessage(exc))
    } finally {
      setRunning(false)
    }
  }

  const findingCounts = useMemo(() => {
    const findings = profile?.findings || []
    return {
      error: findings.filter((f) => f.severity === 'error').length,
      warning: findings.filter((f) => f.severity === 'warning').length,
      info: findings.filter((f) => f.severity === 'info').length,
    }
  }, [profile])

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
    <div className="flex h-full flex-col">
      <div className="border-b border-slate-200 bg-white px-6 py-3">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-1">
            {KINDS.map((kind) => {
              const theme = MODEL_THEME[kind]
              const present = Boolean(models[kind])
              return (
                <button
                  key={kind}
                  type="button"
                  onClick={() => setTab(kind)}
                  className={`flex items-center gap-2 rounded-md px-3 py-1.5 text-sm transition-colors ${
                    tab === kind
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                >
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ background: present ? theme.accent : '#cbd5e1' }}
                  />
                  {kind.toUpperCase()}
                </button>
              )
            })}
          </div>

          <div className="flex flex-wrap items-center gap-4">
            {Object.keys(steps).length > 0 && (
              <div className="flex items-center gap-3">
                {['pdm', 'ldm', 'cdm', 'profile'].map((key) => (
                  <StepIndicator
                    key={key}
                    state={steps[key]}
                    label={steps[key] === 'running' ? STATUS_TEXT[key] : key.toUpperCase()}
                  />
                ))}
              </div>
            )}

            <span className="text-xs text-slate-500">
              {claudeConfigured ? 'Claude configured' : 'Rules engine (no API key)'}
            </span>

            {tab !== 'pdm' && models[tab] && (
              <button
                type="button"
                className="btn-secondary !py-1.5 !text-xs"
                disabled={running}
                onClick={() => regenerate(tab)}
              >
                Regenerate {tab.toUpperCase()}
              </button>
            )}

            <button type="button" className="btn-primary" disabled={running} onClick={generateAll}>
              {running ? STATUS_TEXT[current] || 'Working…' : 'Generate all models'}
            </button>
          </div>
        </div>

        {glossary.terms.length === 0 && (
          <p className="mt-2 text-xs text-amber-700">
            No glossary loaded. The logical model will carry physical names and no business
            definitions — ingest one on the Glossary page for a meaningful LDM.
          </p>
        )}

        {profile && (
          <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
            <span className="text-slate-500">
              Profiled {Object.values(profile.row_counts || {}).reduce((a, b) => a + b, 0).toLocaleString()}{' '}
              rows from {profile.source}
            </span>
            {findingCounts.error > 0 && (
              <span className="chip bg-red-100 text-red-800">{findingCounts.error} errors</span>
            )}
            {findingCounts.warning > 0 && (
              <span className="chip bg-amber-100 text-amber-800">
                {findingCounts.warning} warnings
              </span>
            )}
            {findingCounts.info > 0 && (
              <span className="chip bg-slate-100 text-slate-600">{findingCounts.info} notes</span>
            )}
          </div>
        )}

        {error && (
          <div className="mt-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
            {error}
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1">
        <ModelPanel kind={tab} model={models[tab]} profile={tab === 'pdm' ? profile : null} />
      </div>
    </div>
  )
}
