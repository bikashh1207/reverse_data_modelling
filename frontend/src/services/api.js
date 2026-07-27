/**
 * Backend API client.
 *
 * The session id is kept in localStorage and sent as `X-Session-Id`. The
 * backend also sets an HttpOnly cookie, but relying on the header means the
 * app works unchanged when the frontend is served from a different origin
 * than the API — which is the normal deployment, not the dev proxy.
 *
 * Credentials never pass through here twice: the service-account file is
 * uploaded once and the browser keeps no copy of it.
 */
import axios from 'axios'

const SESSION_KEY = 'rdm.session_id'

export const getSessionId = () => localStorage.getItem(SESSION_KEY) || ''
export const setSessionId = (id) => {
  if (id) localStorage.setItem(SESSION_KEY, id)
  else localStorage.removeItem(SESSION_KEY)
}

const client = axios.create({
  baseURL: import.meta.env.VITE_API_BASE || '/api',
  withCredentials: true,
})

client.interceptors.request.use((config) => {
  const id = getSessionId()
  if (id) config.headers['X-Session-Id'] = id
  return config
})

/** Turn FastAPI's several error shapes into one readable string. */
export function errorMessage(error, fallback = 'Something went wrong.') {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail?.message) return detail.message
  if (Array.isArray(detail) && detail.length) {
    return detail.map((d) => `${(d.loc || []).slice(1).join('.')}: ${d.msg}`).join('; ')
  }
  return error?.message || fallback
}

/** True when the session exists but its BigQuery credentials have expired. */
export function isCredentialsExpired(error) {
  return error?.response?.data?.detail?.reason === 'credentials_expired'
}

const upload = (path, file, fieldName = 'file') => {
  const form = new FormData()
  form.append(fieldName, file)
  return client.post(path, form)
}

export const api = {
  health: () => client.get('/health').then((r) => r.data),

  // -- connection ----------------------------------------------------------
  connectServiceAccount: (file) => upload('/connect', file).then((r) => r.data),
  connectDdl: (file) => upload('/connect/ddl', file).then((r) => r.data),
  disconnect: () => client.post('/disconnect'),
  session: () => client.get('/session').then((r) => r.data),
  projects: () => client.get('/projects').then((r) => r.data),
  datasets: (project) => client.get('/datasets', { params: { project } }).then((r) => r.data),
  tables: (project, dataset) =>
    client.get('/tables', { params: { project, dataset } }).then((r) => r.data),

  // -- glossary ------------------------------------------------------------
  uploadGlossary: (file, mapping, replace = true) => {
    const form = new FormData()
    form.append('file', file)
    if (mapping && Object.keys(mapping).length) {
      form.append('column_mapping', JSON.stringify(mapping))
    }
    form.append('replace', String(replace))
    return client.post('/glossary/upload', form).then((r) => r.data)
  },
  manualGlossary: (payload) => client.post('/glossary/manual', payload).then((r) => r.data),
  glossary: (params = {}) => client.get('/glossary', { params }).then((r) => r.data),
  deleteTerm: (term) => client.delete(`/glossary/${encodeURIComponent(term)}`),

  // -- models --------------------------------------------------------------
  generatePdm: (body) => client.post('/pdm/generate', body).then((r) => r.data),
  generateLdm: (useClaude) =>
    client
      .post('/ldm/generate', null, {
        params: useClaude === undefined ? {} : { use_claude: useClaude },
      })
      .then((r) => r.data),
  generateCdm: (useClaude) =>
    client
      .post('/cdm/generate', null, {
        params: useClaude === undefined ? {} : { use_claude: useClaude },
      })
      .then((r) => r.data),
  model: (kind) => client.get(`/${kind}`).then((r) => r.data),

  // -- profiling -----------------------------------------------------------
  runProfile: (body = {}) => client.post('/profile/run', body).then((r) => r.data),
  estimateProfile: (body = {}) => client.post('/profile/estimate', body).then((r) => r.data),
  profile: () => client.get('/profile').then((r) => r.data),

  // -- charts and export ---------------------------------------------------
  chartUrl: (model, format = 'svg') =>
    `${client.defaults.baseURL}/charts/${model}?format=${format}`,
  chartSvg: (model) =>
    client.get(`/charts/${model}`, { params: { format: 'svg' } }).then((r) => r.data),
  exportModel: (model, format) =>
    client.get(`/export/${model}`, { params: { format }, responseType: 'text' }).then((r) => r.data),
  exportBlob: (model, format) =>
    client
      .get(`/export/${model}`, { params: { format, download: true }, responseType: 'blob' })
      .then((r) => r.data),
  exportAll: (format = 'json') =>
    client.get('/export/all', { params: { format }, responseType: 'blob' }).then((r) => r.data),
  exportPdf: (payload) =>
    client.post('/export/pdf', payload, { responseType: 'blob' }).then((r) => r.data),

  // -- chat assistant ------------------------------------------------------
  askChat: (message, history = []) =>
    client.post('/chat', { message, history }).then((r) => r.data),

  // -- ontology (ODM) ------------------------------------------------------
  generateOdm: () => client.post('/ontology/generate').then((r) => r.data),
  getOdm: () => client.get('/ontology').then((r) => r.data),
  exportTurtle: () => client.get('/ontology/turtle', { responseType: 'text' }).then((r) => r.data),
}

/** Save a Blob under a filename, the only way a browser can "write a file". */
export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  // Revoking immediately can cancel the download in some browsers; one tick is
  // enough for the click to have been consumed.
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export default api
