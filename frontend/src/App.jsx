import { NavLink, Navigate, Route, Routes } from 'react-router-dom'

import { useSession } from './state/SessionContext.jsx'
import ConnectionPage from './pages/ConnectionPage.jsx'
import GlossaryPage from './pages/GlossaryPage.jsx'
import ModelPage from './pages/ModelPage.jsx'
import ExportPage from './pages/ExportPage.jsx'

const STEPS = [
  { to: '/connect', label: 'Connect', step: 1 },
  { to: '/glossary', label: 'Glossary', step: 2 },
  { to: '/models', label: 'Models', step: 3 },
  { to: '/export', label: 'Export', step: 4 },
]

function StatusBadge() {
  const { session, disconnect } = useSession()

  if (!session) {
    return <span className="chip bg-slate-200 text-slate-600">Not connected</span>
  }

  return (
    <div className="flex items-center gap-3">
      <span
        className={`chip ${
          session.connected ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'
        }`}
      >
        <span
          className={`mr-1.5 h-1.5 w-1.5 rounded-full ${
            session.connected ? 'bg-emerald-500' : 'bg-amber-500'
          }`}
        />
        {session.connected ? session.project_id : 'Credentials expired'}
      </span>
      <button type="button" onClick={disconnect} className="text-xs text-slate-500 hover:underline">
        Disconnect
      </button>
    </div>
  )
}

export default function App() {
  const { booting } = useSession()

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[1600px] items-center justify-between px-6 py-3">
          <div className="flex items-center gap-8">
            <div>
              <h1 className="text-sm font-bold text-slate-900">Modaliq AI</h1>
              <p className="text-[11px] text-slate-500">Physical &rarr; Logical &rarr; Conceptual &rarr; Ontology</p>
            </div>
            <nav className="flex items-center gap-1">
              {STEPS.map(({ to, label, step }) => (
                <NavLink
                  key={to}
                  to={to}
                  className={({ isActive }) =>
                    `flex items-center gap-2 rounded-md px-3 py-1.5 text-sm transition-colors ${
                      isActive
                        ? 'bg-slate-900 text-white'
                        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                    }`
                  }
                >
                  {({ isActive }) => (
                    <>
                      <span
                        className={`flex h-5 w-5 items-center justify-center rounded-full text-[11px] font-semibold ${
                          isActive ? 'bg-white/20 text-white' : 'bg-slate-200 text-slate-600'
                        }`}
                      >
                        {step}
                      </span>
                      {label}
                    </>
                  )}
                </NavLink>
              ))}
            </nav>
          </div>
          <StatusBadge />
        </div>
      </header>

      <main className="flex-1 overflow-auto">
        {booting ? (
          <div className="p-10 text-sm text-slate-500">Restoring session&hellip;</div>
        ) : (
          <Routes>
            <Route path="/" element={<Navigate to="/connect" replace />} />
            <Route path="/connect" element={<ConnectionPage />} />
            <Route path="/glossary" element={<GlossaryPage />} />
            <Route path="/models" element={<ModelPage />} />
            <Route path="/export" element={<ExportPage />} />
            <Route path="*" element={<Navigate to="/connect" replace />} />
          </Routes>
        )}
      </main>
    </div>
  )
}
