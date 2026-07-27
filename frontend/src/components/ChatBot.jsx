import { useState, useRef, useEffect } from 'react'
import api from '../services/api.js'

export default function ChatBot() {
  const [isOpen, setIsOpen] = useState(false)
  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      content:
        'Hello! I am your **AI Data Modeling Assistant**. Ask me anything about your physical, logical, conceptual, or ontology models, tables, relationships, or profiling findings.',
    },
  ])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const messagesEndRef = useRef(null)

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }

  useEffect(() => {
    if (isOpen) scrollToBottom()
  }, [messages, isOpen])

  const send = async (textToSend) => {
    const prompt = (textToSend || input).trim()
    if (!prompt || loading) return

    const userMsg = { role: 'user', content: prompt }
    setMessages((prev) => [...prev, userMsg])
    if (!textToSend) setInput('')
    setLoading(true)

    try {
      const historyToSend = messages.slice(-6).map((m) => ({ role: m.role, content: m.content }))
      const res = await api.askChat(prompt, historyToSend)
      setMessages((prev) => [...prev, { role: 'assistant', content: res.reply }])
    } catch (exc) {
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: 'Sorry, I encountered an error querying the model assistant. Please try again.',
        },
      ])
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="fixed bottom-5 right-5 z-40">
      {/* Floating Toggle Button */}
      {!isOpen && (
        <button
          type="button"
          onClick={() => setIsOpen(true)}
          className="flex items-center gap-2 rounded-full bg-slate-900 px-4 py-2.5 text-xs font-semibold text-white shadow-xl ring-2 ring-indigo-500/50 transition-all hover:bg-slate-800 hover:scale-105"
        >
          <span className="text-base">🤖</span>
          <span>AI Model Assistant</span>
        </button>
      )}

      {/* Expandable Chat Drawer */}
      {isOpen && (
        <div className="flex h-[520px] w-96 flex-col rounded-xl border border-slate-200 bg-white shadow-2xl overflow-hidden animate-in fade-in slide-in-from-bottom-5">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-slate-200 bg-gradient-to-r from-slate-900 to-indigo-950 px-4 py-3 text-white">
            <div className="flex items-center gap-2">
              <span className="text-base">🤖</span>
              <div>
                <h3 className="text-xs font-bold">AI Model Assistant</h3>
                <p className="text-[10px] text-slate-300">Natural language schema & lineage QA</p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setIsOpen(false)}
              className="rounded p-1 text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              ✕
            </button>
          </div>

          {/* Quick Prompts */}
          <div className="flex gap-1.5 overflow-x-auto border-b border-slate-100 bg-slate-50 px-3 py-2 text-[10px]">
            <button
              type="button"
              onClick={() => send('Summarize the model schema')}
              className="shrink-0 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-slate-600 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
            >
              📊 Summarize
            </button>
            <button
              type="button"
              onClick={() => send('List all foreign key relationships')}
              className="shrink-0 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-slate-600 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
            >
              🔗 Foreign Keys
            </button>
            <button
              type="button"
              onClick={() => send('Show data profiling defects')}
              className="shrink-0 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-slate-600 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
            >
              ⚠️ Defects
            </button>
          </div>

          {/* Message History */}
          <div className="flex-1 overflow-y-auto p-4 space-y-3">
            {messages.map((msg, idx) => (
              <div
                key={idx}
                className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                <div
                  className={`max-w-[85%] rounded-lg px-3 py-2 text-xs whitespace-pre-wrap leading-relaxed ${
                    msg.role === 'user'
                      ? 'bg-indigo-600 text-white font-medium'
                      : 'bg-slate-100 text-slate-800 border border-slate-200'
                  }`}
                >
                  {msg.content}
                </div>
              </div>
            ))}
            {loading && (
              <div className="flex justify-start">
                <div className="rounded-lg bg-slate-100 px-3 py-2 text-xs text-slate-500 animate-pulse">
                  Analyzing model schema…
                </div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>

          {/* Input Box */}
          <form
            onSubmit={(e) => {
              e.preventDefault()
              send()
            }}
            className="flex items-center gap-2 border-t border-slate-200 bg-white p-3"
          >
            <input
              type="text"
              className="input text-xs flex-1 !py-2"
              placeholder="Ask about tables, columns, relationships…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={loading}
            />
            <button
              type="submit"
              disabled={loading || !input.trim()}
              className="btn-primary !px-3 !py-2 !text-xs shrink-0"
            >
              Send
            </button>
          </form>
        </div>
      )}
    </div>
  )
}
