/**
 * Session and model state, shared across the four pages.
 *
 * The models live here rather than in each page because the pipeline spans
 * pages: you connect on one, ingest a glossary on another, and generate on a
 * third. Re-fetching on every navigation would be both slower and, for the
 * Claude-backed stages, more expensive.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

import api, { errorMessage, getSessionId, setSessionId } from '../services/api.js'

const SessionContext = createContext(null)

export function SessionProvider({ children }) {
  const [session, setSession] = useState(null)
  const [claudeConfigured, setClaudeConfigured] = useState(false)
  const [models, setModels] = useState({ pdm: null, ldm: null, cdm: null })
  const [profile, setProfile] = useState(null)
  const [glossary, setGlossary] = useState({ terms: [], columns: [], open_questions: [] })
  const [booting, setBooting] = useState(true)

  const refreshSession = useCallback(async () => {
    if (!getSessionId()) {
      setSession(null)
      return null
    }
    try {
      const status = await api.session()
      setSession(status)
      return status
    } catch {
      // An unknown id is a dead id; clearing it avoids every later call
      // failing with the same 401.
      setSessionId('')
      setSession(null)
      return null
    }
  }, [])

  const refreshGlossary = useCallback(async () => {
    try {
      setGlossary(await api.glossary())
    } catch {
      setGlossary({ terms: [], columns: [], open_questions: [] })
    }
  }, [])

  const loadModel = useCallback(async (kind) => {
    try {
      const model = await api.model(kind)
      setModels((current) => ({ ...current, [kind]: model }))
      return model
    } catch {
      return null
    }
  }, [])

  const loadProfile = useCallback(async () => {
    try {
      const report = await api.profile()
      setProfile(report)
      return report
    } catch {
      setProfile(null)
      return null
    }
  }, [])

  // On a page reload the session id survives in localStorage but nothing else
  // does, so rehydrate whatever the backend still holds.
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const health = await api.health()
        if (!cancelled) setClaudeConfigured(Boolean(health.claude_configured))
      } catch {
        /* the backend being down is reported by the first real action */
      }

      const status = await refreshSession()
      if (status && !cancelled) {
        await Promise.all([
          status.has_pdm && loadModel('pdm'),
          status.has_ldm && loadModel('ldm'),
          status.has_cdm && loadModel('cdm'),
          status.glossary_term_count > 0 && refreshGlossary(),
          loadProfile(),
        ])
      }
      if (!cancelled) setBooting(false)
    })()
    return () => {
      cancelled = true
    }
  }, [loadModel, loadProfile, refreshGlossary, refreshSession])

  const connect = useCallback(
    async (file, kind) => {
      const response =
        kind === 'ddl' ? await api.connectDdl(file) : await api.connectServiceAccount(file)
      setSessionId(response.session_id)
      setModels({ pdm: null, ldm: null, cdm: null })
      setProfile(null)
      setGlossary({ terms: [], columns: [], open_questions: [] })
      await refreshSession()
      return response
    },
    [refreshSession],
  )

  const disconnect = useCallback(async () => {
    try {
      await api.disconnect()
    } catch {
      /* dropping a session that is already gone is not an error */
    }
    setSessionId('')
    setSession(null)
    setModels({ pdm: null, ldm: null, cdm: null })
    setProfile(null)
    setGlossary({ terms: [], columns: [], open_questions: [] })
  }, [])

  const setModel = useCallback((kind, model) => {
    setModels((current) => ({ ...current, [kind]: model }))
  }, [])

  const value = useMemo(
    () => ({
      session,
      booting,
      claudeConfigured,
      models,
      profile,
      glossary,
      connect,
      disconnect,
      refreshSession,
      refreshGlossary,
      loadModel,
      loadProfile,
      setModel,
      setProfile,
      errorMessage,
    }),
    [
      session,
      booting,
      claudeConfigured,
      models,
      profile,
      glossary,
      connect,
      disconnect,
      refreshSession,
      refreshGlossary,
      loadModel,
      loadProfile,
      setModel,
    ],
  )

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
}

export function useSession() {
  const context = useContext(SessionContext)
  if (!context) throw new Error('useSession must be used inside a SessionProvider')
  return context
}
