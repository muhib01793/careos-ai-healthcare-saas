import { useEffect, useState } from 'react'
import { api } from '../../lib/api'
import './workspace.css'

type Patient = { id: string; external_id: string; first_name: string; last_name: string; birth_year?: number; is_synthetic: boolean }
type Summary = { patient_count: number; role: string; data_notice: string }
const sections = ['Overview', 'Patients', 'RPM monitoring', 'AI analytics', 'Voice agents', 'Clinical assistant', 'Patient portal', 'Billing', 'Integrations']

export function Workspace({ onSignOut }: { onSignOut: () => void }) {
  const [section, setSection] = useState('Overview')
  const [summary, setSummary] = useState<Summary | null>(null)
  const [patients, setPatients] = useState<Patient[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function refresh() {
    try {
      const [workspace, records] = await Promise.all([api.get('/workspace'), api.get('/patients')])
      setSummary(workspace.data)
      setPatients(records.data)
      setError('')
    } catch {
      setError('Your session could not be verified. Sign in again to continue.')
    }
  }
  useEffect(() => { void refresh() }, [])

  async function addDemoPatient() {
    setBusy(true)
    try {
      const suffix = Math.random().toString(36).slice(2, 8).toUpperCase()
      await api.post('/patients', { external_id: `SYN-${suffix}`, first_name: 'Jordan', last_name: 'Sample', birth_year: 1988 })
      await refresh()
    } catch { setError('Could not add the synthetic sample patient. Check your role and API connection.') }
    finally { setBusy(false) }
  }

  async function showSection(name: string) {
    setSection(name)
    if (name === 'RPM monitoring') {
      try { const result = await api.get('/rpm/observations'); setError(`${result.data.length} recorded observations. Device feeds are simulated and no devices are connected.`) }
      catch { setError('RPM data could not be loaded.') }
    }
    if (name === 'AI analytics') {
      try { const result = await api.get('/analytics/summary'); setError(result.data.message) }
      catch { setError('Analytics summary could not be loaded.') }
    }
    if (name === 'Voice agents') {
      const result = await api.get('/voice/status'); setError(result.data.message)
    }
    if (name === 'Clinical assistant') {
      try { const result = await api.post('/assistant/query', { question: 'What clinical knowledge services are configured?' }); setError(result.data.answer) }
      catch { setError('Assistant status could not be loaded.') }
    }
    if (name === 'Patient portal') {
      try { const result = await api.get('/portal/me'); setError(result.data.message) }
      catch { setError('Portal status could not be loaded.') }
    }
    if (name === 'Billing') {
      try { const result = await api.get('/billing/summary'); setError(result.data.message) }
      catch { setError('Billing status could not be loaded.') }
    }
    if (name === 'Integrations') {
      try { const result = await api.get('/integrations'); setError(`${result.data.length} integration configurations. External connections are simulated.`) }
      catch { setError('Integration status could not be loaded.') }
    }
  }

  return <div className="app-shell">
    <aside className="sidebar"><div className="brand"><span className="brand-mark">c</span><span>CareOS <em>AI</em></span></div>
      <div className="workspace-label">WORKSPACE</div><nav>{sections.map((item, index) => <button key={item} className={section === item ? 'nav-item active' : 'nav-item'} onClick={() => void showSection(item)}><span className="nav-icon">{['⌂','○','⌁','◫','◉','✳','♡','$','↗'][index]}</span>{item}</button>)}</nav>
      <div className="sidebar-bottom"><div className="secure-chip"><span className="status-dot"/> Development environment</div><button className="sign-out" onClick={onSignOut}>Sign out</button></div>
    </aside>
    <main className="workspace-main"><header className="topbar"><div><span className="eyebrow">CARE OPERATIONS</span><h1>{section}</h1></div><div className="profile-chip"><span className="avatar">{summary?.role?.slice(0, 1).toUpperCase() ?? 'C'}</span><span>{summary?.role ?? 'Loading'} <small>workspace role</small></span></div></header>
      <div className="content-area"><div className="notice-banner"><span>ⓘ</span><div><strong>Synthetic data environment</strong><p>{summary?.data_notice ?? 'Loading organization workspace…'}</p></div></div>
        {error && <div className="workspace-message" role="status">{error}<button onClick={() => setError('')} aria-label="Dismiss">×</button></div>}
        <div className="welcome-row"><div><div className="eyebrow">YOUR ORGANIZATION</div><h2>Care operations at a glance</h2><p>Manage synthetic patient records and review platform capabilities.</p></div><button className="primary-action" onClick={() => void addDemoPatient()} disabled={busy}>{busy ? 'Adding…' : '+ Add sample patient'}</button></div>
        <div className="metric-grid"><article className="metric-card"><span>Patient records</span><strong>{summary?.patient_count ?? '—'}</strong><small>In this organization</small></article><article className="metric-card"><span>Monitoring devices</span><strong>0</strong><small>No provider connected</small></article><article className="metric-card"><span>Open alerts</span><strong>0</strong><small>No alert rules configured</small></article><article className="metric-card"><span>Connected services</span><strong>0</strong><small>Integration setup required</small></article></div>
        <section className="panel"><div className="panel-heading"><div><h3>Patient directory</h3><p>Records are synthetic and scoped to your organization.</p></div><button className="plain-action" onClick={() => void refresh()}>Refresh</button></div>
          {patients.length ? <div className="table-wrap"><table><thead><tr><th>Patient</th><th>Reference</th><th>Birth year</th><th>Data type</th><th>Status</th></tr></thead><tbody>{patients.map(patient => <tr key={patient.id}><td><span className="patient-avatar">{patient.first_name[0]}{patient.last_name[0]}</span><strong>{patient.first_name} {patient.last_name}</strong></td><td>{patient.external_id}</td><td>{patient.birth_year ?? '—'}</td><td><span className="tag">Synthetic</span></td><td><span className="active-status">Active</span></td></tr>)}</tbody></table></div> : <div className="empty-state"><span className="empty-icon">○</span><strong>No patient records yet</strong><p>Add a synthetic sample to explore the patient directory.</p></div>}
        </section>
        <div className="capability-note"><strong>Platform services</strong><p>Voice, clinical retrieval, patient portal, billing and external EHR/device connections are currently simulated or unavailable. Analytics are operational counts only, not clinical predictions.</p></div>
      </div>
    </main>
  </div>
}
