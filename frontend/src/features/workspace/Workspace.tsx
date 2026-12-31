import { useEffect, useState } from 'react'
import { api } from '../../lib/api'
import './workspace.css'
import './module.css'

type Patient = { id: string; external_id: string; first_name: string; last_name: string; birth_year?: number; status: 'active' | 'inactive' | 'archived'; is_synthetic: boolean }
type Summary = { patient_count: number; role: string; data_notice: string }
type WorkspaceOption = { id: string; name: string; role: string }
type WorkloadForecast = { predicted_high_workload: boolean; high_workload_probability: number; synthetic_model: boolean; clinical_decision_support: boolean; clinician_review_required: boolean }
type VoiceSessionItem = { id: string; purpose: string; status: string; simulated: boolean; external_call_placed: boolean }
type VoiceEventItem = { id: string; speaker: string; content: string; event_type: string; simulated: boolean; created_at: string }
type CarePlanItem = { id: string; patient_id: string; title: string; summary: string; status: string }
type CareTaskItem = { id: string; patient_id: string; care_plan_id?: string | null; title: string; details: string; status: string; due_at?: string | null }
type BillingEntryItem = { id: string; description: string; amount_cents: number; period: string; status: string }
type AppointmentItem = { id: string; patient_id: string; scheduled_at: string; duration_minutes: number; reason: string; status: 'requested' | 'scheduled' | 'cancelled' | 'completed' | 'no_show'; synthetic: boolean }
type SyntheticReviewPrediction = { patient_id: string; model_version: string; synthetic_label_probability: number; simulated_review_priority: string; synthetic_model: boolean; clinical_decision_support: boolean; clinician_review_required: boolean; message: string }
const sections = ['Overview', 'Patients', 'RPM monitoring', 'AI analytics', 'Voice agents', 'Clinical assistant', 'Care management', 'Patient portal', 'Billing', 'Integrations']

export function Workspace({ onSignOut }: { onSignOut: () => void }) {
  const [section, setSection] = useState('Overview')
  const [summary, setSummary] = useState<Summary | null>(null)
  const [workspaces, setWorkspaces] = useState<WorkspaceOption[]>([])
  const [selectedWorkspace, setSelectedWorkspace] = useState('')
  const [patients, setPatients] = useState<Patient[]>([])
  const [patientSearch, setPatientSearch] = useState('')
  const [moduleData, setModuleData] = useState<unknown>(null)
  const [workloadForecast, setWorkloadForecast] = useState<WorkloadForecast | null>(null)
  const [syntheticReviewPrediction, setSyntheticReviewPrediction] = useState<SyntheticReviewPrediction | null>(null)
  const [reviewPatientId, setReviewPatientId] = useState('')
  const [staffAvailable, setStaffAvailable] = useState(true)
  const [voiceSessions, setVoiceSessions] = useState<VoiceSessionItem[]>([])
  const [voiceSessionId, setVoiceSessionId] = useState('')
  const [voiceEvents, setVoiceEvents] = useState<VoiceEventItem[]>([])
  const [voiceEventText, setVoiceEventText] = useState('')
  const [carePlans, setCarePlans] = useState<CarePlanItem[]>([])
  const [careTasks, setCareTasks] = useState<CareTaskItem[]>([])
  const [carePatientId, setCarePatientId] = useState('')
  const [careTitle, setCareTitle] = useState('Synthetic follow-up plan')
  const [appointments, setAppointments] = useState<AppointmentItem[]>([])
  const [appointmentAt, setAppointmentAt] = useState('')
  const [appointmentReason, setAppointmentReason] = useState('Synthetic follow-up')
  const [portalPatientId, setPortalPatientId] = useState('')
  const [portalAppointments, setPortalAppointments] = useState<AppointmentItem[]>([])
  const [portalAuthorized, setPortalAuthorized] = useState(false)
  const [assistantMode, setAssistantMode] = useState('local_extractive')
  const [billingEntries, setBillingEntries] = useState<BillingEntryItem[]>([])
  const [ehrExportPreview, setEhrExportPreview] = useState<unknown>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [question, setQuestion] = useState('')
  const [portalEmail, setPortalEmail] = useState('')

  async function refresh() {
    try {
      const available = (await api.get('/workspaces')).data as WorkspaceOption[]
      setWorkspaces(available)
      const preferred = sessionStorage.getItem('careos_organization_id')
      const selected = available.find(item => item.id === preferred) ?? available[0]
      if (!selected) throw new Error('No organization is associated with this account')
      sessionStorage.setItem('careos_organization_id', selected.id)
      setSelectedWorkspace(selected.id)
      const [workspace, records] = await Promise.all([api.get('/workspace'), api.get('/patients')])
      setSummary(workspace.data)
      setPatients(records.data)
      if (!carePatientId && records.data.length) setCarePatientId(records.data[0].id)
      if (!portalPatientId && records.data.length) setPortalPatientId(records.data[0].id)
      if (!reviewPatientId && records.data.length) setReviewPatientId(records.data[0].id)
      setError('')
    } catch {
      setError('Your session could not be verified. Sign in again to continue.')
    }
  }

  async function loadVoiceWorkspace(preferredSessionId?: string) {
    const [status, sessions] = await Promise.all([api.get('/voice/status'), api.get('/voice/sessions')])
    const rows = sessions.data as VoiceSessionItem[]
    const selected = rows.find(item => item.id === (preferredSessionId ?? voiceSessionId)) ?? rows[0]
    setVoiceSessions(rows)
    setVoiceSessionId(selected?.id ?? '')
    const history = selected ? await api.get(`/voice/sessions/${selected.id}/events`) : { data: [] }
    setVoiceEvents(history.data)
    setModuleData({ status: status.data, simulated_sessions: rows.length, selected_session_id: selected?.id ?? null })
  }

  async function loadCareManagement() {
    const [plans, tasks, appointmentRows] = await Promise.all([api.get('/care/plans'), api.get('/care/tasks'), api.get('/appointments')])
    setCarePlans(plans.data)
    setCareTasks(tasks.data)
    setAppointments(appointmentRows.data)
    setModuleData({ synthetic: true, plan_count: plans.data.length, task_count: tasks.data.length, appointment_count: appointmentRows.data.length })
  }

  async function createCareSample() {
    if (!carePatientId) { setError('Create a synthetic patient before adding a care plan.'); return }
    setBusy(true)
    try {
      const plan = await api.post('/care/plans', { patient_id: carePatientId, title: careTitle.trim(), summary: 'Synthetic follow-up workflow; clinician review required.' })
      await api.post('/care/tasks', { patient_id: carePatientId, care_plan_id: plan.data.id, title: `Review: ${careTitle.trim()}`, details: 'Synthetic task for the assigned care team.' })
      await loadCareManagement()
      setError('')
    } catch { setError('Could not create the synthetic care plan and task. Check your role and API connection.') }
    finally { setBusy(false) }
  }

  async function updateCareTask(taskId: string, status: string) {
    try {
      await api.patch(`/care/tasks/${taskId}`, { status })
      await loadCareManagement()
      setError('')
    } catch { setError('Care task status could not be updated.') }
  }

  async function scheduleAppointment() {
    if (!carePatientId || !appointmentAt) { setError('Choose a synthetic patient and appointment time.'); return }
    try {
      await api.post('/appointments', { patient_id: carePatientId, scheduled_at: new Date(appointmentAt).toISOString(), duration_minutes: 30, reason: appointmentReason.trim() })
      await loadCareManagement()
      setError('')
    } catch { setError('Appointment could not be scheduled. Choose a future time and check your role.') }
  }

  async function updateAppointment(appointmentId: string, status: AppointmentItem['status']) {
    try {
      await api.patch(`/appointments/${appointmentId}`, { status })
      await loadCareManagement()
      setError('')
    } catch { setError('Appointment status could not be updated.') }
  }

  async function predictSyntheticReviewPriority() {
    if (!reviewPatientId) { setError('Create a synthetic patient before running this experiment.'); return }
    try {
      const result = await api.post(`/analytics/synthetic-review-priority/${reviewPatientId}`)
      setSyntheticReviewPrediction(result.data)
      setError('')
    } catch { setError('Synthetic review-priority experiment needs recent simulated heart rate, oxygen saturation, and systolic blood-pressure observations.') }
  }

  async function requestPortalAppointment() {
    if (!appointmentAt) { setError('Choose a future appointment time.'); return }
    try {
      const result = await api.post('/portal/me/appointments', { scheduled_at: new Date(appointmentAt).toISOString(), duration_minutes: 30, reason: appointmentReason.trim() })
      setPortalAppointments(rows => [...rows, result.data])
      setError('Appointment request sent for care-team review.')
    } catch { setError('Appointment request could not be submitted. Check linked portal access and choose a future time.') }
  }

  async function cancelPortalAppointment(appointmentId: string) {
    try {
      await api.post(`/portal/me/appointments/${appointmentId}/cancel`)
      const result = await api.get('/portal/me/appointments')
      setPortalAppointments(result.data.appointments)
      setError('Appointment cancelled.')
    } catch { setError('Appointment could not be cancelled.') }
  }

  async function revokePortalAccess() {
    if (!portalPatientId) return
    try {
      await api.delete(`/portal/access/${portalPatientId}`)
      setError('Portal access revoked for the selected synthetic patient.')
    } catch { setError('Portal access could not be revoked for that patient in this organization.') }
  }

  async function updateInvoice(entryId: string, status: string) {
    try {
      await api.patch(`/billing/entries/${entryId}`, { status })
      const result = await api.get('/billing/summary')
      setBillingEntries(result.data.entries)
      setModuleData(result.data)
      setError('')
    } catch { setError('Simulated invoice status could not be updated.') }
  }

  async function previewFHIRExport() {
    if (!patients.length) { setError('Create a synthetic patient before previewing an export.'); return }
    try {
      const result = await api.get(`/ehr/patients/${patients[0].id}/export-preview`)
      setEhrExportPreview(result.data)
      setError('')
    } catch { setError('FHIR-shaped export preview could not be generated.') }
  }

  async function selectVoiceSession(id: string) {
    setVoiceSessionId(id)
    try { const history = id ? await api.get(`/voice/sessions/${id}/events`) : { data: [] }; setVoiceEvents(history.data) }
    catch { setError('Simulated conversation history could not be loaded.') }
  }

  async function transitionVoiceSession(status: string) {
    if (!voiceSessionId) return
    try { await api.post(`/voice/sessions/${voiceSessionId}/transition`, { status }); await loadVoiceWorkspace(); setError('') }
    catch { setError('Simulated workflow status could not be changed.') }
  }

  async function addSyntheticVoiceNote() {
    if (!voiceSessionId || !voiceEventText.trim()) return
    try {
      await api.post(`/voice/sessions/${voiceSessionId}/events`, { speaker: 'clinician', content: voiceEventText.trim() })
      setVoiceEventText('')
      await loadVoiceWorkspace(voiceSessionId)
      setError('')
    } catch { setError('Synthetic workflow history could not be saved.') }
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

  async function updatePatientStatus(patient: Patient, status: Patient['status']) {
    setBusy(true)
    try {
      await api.patch(`/patients/${patient.id}`, { status })
      const records = await api.get('/patients', { params: patientSearch.trim() ? { q: patientSearch.trim() } : {} })
      setPatients(records.data)
      setError('')
    } catch { setError('Patient status could not be updated. Check your role and API connection.') }
    finally { setBusy(false) }
  }

  async function showSection(name: string) {
    setSection(name)
    setModuleData(null)
    setError('')
    if (name === 'RPM monitoring') {
      try {
        const [observations, alerts, devices, thresholds] = await Promise.all([api.get('/rpm/observations'), api.get('/rpm/alerts'), api.get('/rpm/devices'), api.get('/rpm/thresholds')])
        setModuleData({ observations: observations.data, alerts: alerts.data, devices: devices.data, thresholds: thresholds.data, simulated: true })
      }
      catch { setError('RPM data could not be loaded.') }
    }
    if (name === 'AI analytics') {
      try { const [summaryResult, priorities, model, reviewModel] = await Promise.all([api.get('/analytics/summary'), api.get('/analytics/monitoring-priorities'), api.get('/analytics/workload-model'), api.get('/analytics/synthetic-review-model')]); setModuleData({ summary: summaryResult.data, monitoring_priorities: priorities.data, workload_model: model.data, synthetic_review_model: reviewModel.data }); setWorkloadForecast(null); setSyntheticReviewPrediction(null) }
      catch { setError('Analytics summary could not be loaded.') }
    }
    if (name === 'Voice agents') {
      try { await loadVoiceWorkspace() }
      catch { setError('Voice workflow status could not be loaded.') }
    }
    if (name === 'Clinical assistant') {
      try { const [result, provider] = await Promise.all([api.get('/knowledge/documents'), api.get('/assistant/status')]); setAssistantMode(provider.data.provider); setModuleData({ documents: result.data, provider: provider.data, retrieval: 'tenant-scoped local BM25', clinician_review_required: true }) }
      catch { setError('Assistant status could not be loaded.') }
    }
    if (name === 'Patient portal') {
      try { const [profile, care, scheduled] = await Promise.all([api.get('/portal/me'), api.get('/portal/me/care'), api.get('/portal/me/appointments')]); setPortalAppointments(scheduled.data.appointments); setPortalAuthorized(true); setModuleData({ ...profile.data, care: care.data }) }
      catch { setPortalAuthorized(false); setError('No linked patient identity was found for this account. A clinician or administrator must grant access.') }
    }
    if (name === 'Care management') {
      try { await loadCareManagement() }
      catch { setError('Care plans and tasks could not be loaded.') }
    }
    if (name === 'Billing') {
      try { const result = await api.get('/billing/summary'); setBillingEntries(result.data.entries); setModuleData(result.data) }
      catch { setError('Billing status could not be loaded.') }
    }
    if (name === 'Integrations') {
      try { const [integrations, mappings, audit] = await Promise.all([api.get('/integrations'), api.get('/ehr/mappings'), summary?.role === 'admin' ? api.get('/audit/events') : Promise.resolve({ data: [] })]); setModuleData({ integrations: integrations.data, ehr_mappings: mappings.data, audit_events: audit.data, external_sync_enabled: false }); setEhrExportPreview(null) }
      catch { setError('Integration status could not be loaded.') }
    }
  }

  async function addSectionSample() {
    setBusy(true)
    try {
      if (section === 'Patients') { await addDemoPatient(); return }
      if (section === 'RPM monitoring') {
        if (!patients.length) { setError('Add a synthetic patient before enrolling a simulated device.'); return }
        const key = `SIM-${Math.random().toString(36).slice(2, 8).toUpperCase()}`
        await api.post('/rpm/devices', { patient_id: patients[0].id, device_key: key, device_type: 'vital_signs_monitor' })
        await api.post('/rpm/thresholds', { kind: 'heart_rate', operator: 'gt', threshold: 120, unit: 'bpm' }).catch(() => undefined)
        await showSection(section)
      } else if (section === 'Voice agents') {
        const created = await api.post('/voice/sessions', { patient_id: patients[0]?.id ?? null, purpose: 'check_in' })
        await loadVoiceWorkspace(created.data.id)
      } else if (section === 'Clinical assistant') {
        await api.post('/knowledge/documents', { title: 'Synthetic care operations guide', source_label: 'CareOS demo content', content: 'Synthetic patient onboarding workflow is reviewed by the care team. This example is operational training content and contains no medical guidance.' })
        await showSection(section)
      } else if (section === 'Billing') {
        await api.post('/billing/entries', { description: 'Synthetic development usage', amount_cents: 1299, period: '2026-12' })
        await showSection(section)
      } else if (section === 'Integrations') {
        await api.post('/integrations', { category: 'ehr', provider: 'FHIR adapter demo' })
        await showSection(section)
      } else if (section === 'Patient portal') {
        if (!portalPatientId || !portalEmail.trim()) { setError('Choose a synthetic patient and enter the existing portal user email.'); return }
        await api.post('/portal/access', { patient_id: portalPatientId, user_email: portalEmail.trim() })
        setPortalEmail('')
        setError('Patient portal access was linked to the selected synthetic record.')
      }
    } catch { setError(`Could not add the simulated ${section.toLowerCase()} item. Check the organization role and API connection.`) }
    finally { setBusy(false) }
  }

  const selectedVoiceSession = voiceSessions.find(session => session.id === voiceSessionId)
  return <div className="app-shell">
    <aside className="sidebar"><div className="brand"><span className="brand-mark">c</span><span>CareOS <em>AI</em></span></div>
      <div className="workspace-label">WORKSPACE</div><nav>{sections.map((item, index) => <button key={item} className={section === item ? 'nav-item active' : 'nav-item'} onClick={() => void showSection(item)}><span className="nav-icon">{['⌂','○','⌁','◫','◉','✳','✓','♡','$','↗'][index]}</span>{item}</button>)}</nav>
      <div className="sidebar-bottom"><div className="secure-chip"><span className="status-dot"/> Development environment</div><button className="sign-out" onClick={onSignOut}>Sign out</button></div>
    </aside>
    <main className="workspace-main"><header className="topbar"><div><span className="eyebrow">CARE OPERATIONS</span><h1>{section}</h1></div><div className="profile-chip"><span className="avatar">{summary?.role?.slice(0, 1).toUpperCase() ?? 'C'}</span><span>{summary?.role ?? 'Loading'} <small>workspace role</small></span><select aria-label="Select organization workspace" value={selectedWorkspace} onChange={event => { sessionStorage.setItem('careos_organization_id', event.target.value); setSelectedWorkspace(event.target.value); void refresh() }}>{workspaces.map(workspace => <option key={workspace.id} value={workspace.id}>{workspace.name} · {workspace.role}</option>)}</select></div></header>
      <div className="content-area"><div className="notice-banner"><span>ⓘ</span><div><strong>Synthetic data environment</strong><p>{summary?.data_notice ?? 'Loading organization workspace…'}</p></div></div>
        {error && <div className="workspace-message" role="status">{error}<button onClick={() => setError('')} aria-label="Dismiss">×</button></div>}
        <div className="welcome-row"><div><div className="eyebrow">YOUR ORGANIZATION</div><h2>Care operations at a glance</h2><p>Manage synthetic patient records and review platform capabilities.</p></div><button className="primary-action" onClick={() => void addDemoPatient()} disabled={busy}>{busy ? 'Adding…' : '+ Add sample patient'}</button></div>
        <div className="metric-grid"><article className="metric-card"><span>Patient records</span><strong>{summary?.patient_count ?? '—'}</strong><small>In this organization</small></article><article className="metric-card"><span>Monitoring devices</span><strong>0</strong><small>No provider connected</small></article><article className="metric-card"><span>Open alerts</span><strong>0</strong><small>No alert rules configured</small></article><article className="metric-card"><span>Connected services</span><strong>0</strong><small>Integration setup required</small></article></div>
        {(section === 'Overview' || section === 'Patients') && <section className="panel"><div className="panel-heading"><div><h3>Patient directory</h3><p>Records are synthetic and scoped to your organization.</p></div><button className="plain-action" onClick={() => void refresh()}>Refresh</button></div>
          <form className="module-form patient-search" onSubmit={async event => { event.preventDefault(); try { const result = await api.get('/patients', { params: patientSearch.trim() ? { q: patientSearch.trim() } : {} }); setPatients(result.data); setError('') } catch { setError('Patient search could not be completed.') } }}>
            <input aria-label="Search patients" value={patientSearch} onChange={event => setPatientSearch(event.target.value)} placeholder="Search name or reference" maxLength={100} />
            <button className="plain-action" type="submit">Search</button>
            <button className="plain-action" type="button" onClick={() => { setPatientSearch(''); void refresh() }}>Clear</button>
          </form>
          {patients.length ? <div className="table-wrap"><table><thead><tr><th>Patient</th><th>Reference</th><th>Birth year</th><th>Data type</th><th>Status</th></tr></thead><tbody>{patients.map(patient => <tr key={patient.id}><td><span className="patient-avatar">{patient.first_name[0]}{patient.last_name[0]}</span><strong>{patient.first_name} {patient.last_name}</strong></td><td>{patient.external_id}</td><td>{patient.birth_year ?? '—'}</td><td><span className="tag">Synthetic</span></td><td>{['admin', 'clinician'].includes(summary?.role ?? '') ? <select className="patient-status-select" aria-label={`Status for ${patient.first_name} ${patient.last_name}`} value={patient.status} disabled={busy} onChange={event => void updatePatientStatus(patient, event.target.value as Patient['status'])}><option value="active">Active</option><option value="inactive">Inactive</option><option value="archived">Archived</option></select> : <span className={patient.status === 'active' ? 'active-status' : 'tag'}>{patient.status}</span>}</td></tr>)}</tbody></table></div> : <div className="empty-state"><span className="empty-icon">○</span><strong>{patientSearch ? 'No matching patients' : 'No patient records yet'}</strong><p>{patientSearch ? 'Try a different name or reference.' : 'Add a synthetic sample to explore the patient directory.'}</p></div>}
        </section>}
        {section !== 'Overview' && section !== 'Patients' && <section className="panel module-panel"><div className="panel-heading"><div><h3>{section} workspace</h3><p>Organization-scoped results. External services are marked simulated.</p></div>{['RPM monitoring','Voice agents','Clinical assistant','Billing','Integrations'].includes(section) && <button className="primary-action" disabled={busy} onClick={() => void addSectionSample()}>{busy ? 'Working…' : section === 'RPM monitoring' ? '+ Enroll simulated device' : section === 'Voice agents' ? '+ Queue check-in' : section === 'Clinical assistant' ? '+ Add sample source' : section === 'Billing' ? '+ Add simulated entry' : '+ Add demo connection'}</button>}</div>
          {section === 'Clinical assistant' && <form className="module-form" onSubmit={async event => { event.preventDefault(); try { const result = await api.post('/assistant/query', { question }); setModuleData(result.data); setError('') } catch { setError('Assistant request failed. The configured provider may be unavailable; no clinical output should be used.') } }}><input aria-label="Question for source retrieval" value={question} onChange={event => setQuestion(event.target.value)} placeholder="Search organization-approved sources" maxLength={2000} /><button className="plain-action" type="submit">Retrieve sources</button><button className="plain-action" type="button" onClick={async () => { try { const result = await api.post('/assistant/note-draft', { question }); setModuleData(result.data); setError('') } catch { setError('Review draft could not be prepared. The configured provider may be unavailable.') } }}>Build review draft</button><small>Provider: {assistantMode}. Retrieved organization sources are the only grounded inputs. All output requires clinician review and is not clinical guidance. Use synthetic content only.</small></form>}
          {section === 'AI analytics' && <form className="module-form" onSubmit={async event => { event.preventDefault(); try { const result = await api.post('/analytics/workload-forecast', { staff_available: staffAvailable }); setWorkloadForecast(result.data); setError('') } catch { setError('Synthetic workload forecast could not be generated.') } }}><label className="workload-staff-toggle"><input type="checkbox" checked={staffAvailable} onChange={event => setStaffAvailable(event.target.checked)} /> Care team available for workload scenario</label><button className="plain-action" type="submit">Run workload forecast</button><small>Generated logistic model; organization aggregates only. This is not patient risk, diagnosis, treatment, or clinical triage. Clinician review is required.</small></form>}
          {section === 'AI analytics' && workloadForecast && <div className="workload-result" role="status"><strong>Simulated operations workload: {workloadForecast.predicted_high_workload ? 'Higher' : 'Lower'}</strong><p>Model probability: {(workloadForecast.high_workload_probability * 100).toFixed(1)}%. Synthetic model: {workloadForecast.synthetic_model ? 'yes' : 'no'}. Clinical decision support: no. Clinician review required.</p></div>}
          {section === 'AI analytics' && <div className="module-form"><label>Synthetic patient for RPM review-priority experiment<select className="voice-session-select" aria-label="Select synthetic patient for review priority" value={reviewPatientId} onChange={event => setReviewPatientId(event.target.value)}><option value="">No patient selected</option>{patients.filter(patient => patient.is_synthetic).map(patient => <option key={patient.id} value={patient.id}>{patient.first_name} {patient.last_name} · {patient.external_id}</option>)}</select></label><button className="plain-action" disabled={!reviewPatientId || summary?.role === 'viewer'} onClick={() => void predictSyntheticReviewPriority()}>Run synthetic review-priority experiment</button><small>Model fits invented synthetic labels only. It is not a clinical risk estimate or decision-support tool. Recent simulated heart rate, SpO₂ and systolic blood pressure are required.</small>{syntheticReviewPrediction && <div className="workload-result" role="status"><strong>Synthetic result: {syntheticReviewPrediction.simulated_review_priority.replace(/_/g, ' ')}</strong><p>Generated-label probability: {(syntheticReviewPrediction.synthetic_label_probability * 100).toFixed(1)}%. Model: {syntheticReviewPrediction.model_version}. Clinician review required. {syntheticReviewPrediction.message}</p></div>}</div>}
          {section === 'Voice agents' && <><div className="module-form"><label>Simulated workflow<select className="voice-session-select" aria-label="Select simulated voice workflow" value={voiceSessionId} onChange={event => void selectVoiceSession(event.target.value)}><option value="">No workflow selected</option>{voiceSessions.map(session => <option key={session.id} value={session.id}>{session.purpose} · {session.status}</option>)}</select></label><button className="plain-action" disabled={!voiceSessionId || summary?.role === 'viewer' || selectedVoiceSession?.status !== 'simulated_queued'} onClick={() => void transitionVoiceSession('simulated_in_progress')}>Start simulated workflow</button><button className="plain-action" disabled={!voiceSessionId || summary?.role === 'viewer' || selectedVoiceSession?.status !== 'simulated_in_progress'} onClick={() => void transitionVoiceSession('simulated_completed')}>Complete simulated workflow</button><button className="plain-action" disabled={!voiceSessionId || summary?.role === 'viewer' || !['simulated_queued', 'simulated_in_progress'].includes(selectedVoiceSession?.status ?? '')} onClick={() => void transitionVoiceSession('simulated_cancelled')}>Cancel simulated workflow</button><input aria-label="Synthetic clinician conversation note" value={voiceEventText} onChange={event => setVoiceEventText(event.target.value)} placeholder="Synthetic clinician note" maxLength={2000} /><button className="plain-action" disabled={!voiceSessionId || summary?.role === 'viewer' || !voiceEventText.trim() || !['simulated_queued', 'simulated_in_progress'].includes(selectedVoiceSession?.status ?? '')} onClick={() => void addSyntheticVoiceNote()}>Add synthetic history note</button><small>Provider boundary is simulated. No phone calls, audio, or external messages are sent. Enter synthetic notes only.</small></div><div className="voice-history">{voiceEvents.length ? voiceEvents.map(event => <article key={event.id}><strong>{event.speaker} · {event.event_type}</strong><p>{event.content}</p><small>Simulated history · {event.created_at}</small></article>) : <p>No simulated conversation events for this workflow.</p>}</div></>}
          {section === 'Care management' && <><div className="module-form"><label>Synthetic patient<select className="voice-session-select" aria-label="Select synthetic care patient" value={carePatientId} onChange={event => setCarePatientId(event.target.value)}><option value="">No patient selected</option>{patients.map(patient => <option key={patient.id} value={patient.id}>{patient.first_name} {patient.last_name} · {patient.external_id}</option>)}</select></label><input aria-label="Care plan title" value={careTitle} onChange={event => setCareTitle(event.target.value)} maxLength={200} /><button className="plain-action" disabled={busy || summary?.role === 'viewer' || !careTitle.trim()} onClick={() => void createCareSample()}>Create plan and follow-up task</button><small>Creates synthetic operational records for the selected patient. Clinicians must review any care plan before use.</small></div><div className="care-list"><h4>Care plans</h4>{carePlans.length ? carePlans.map(plan => <article key={plan.id}><strong>{plan.title}</strong><span>{plan.status}</span><p>{plan.summary}</p></article>) : <p>No care plans in this organization.</p>}<h4>Follow-up tasks</h4>{careTasks.length ? careTasks.map(task => <article key={task.id}><strong>{task.title}</strong><select aria-label={`Status for ${task.title}`} value={task.status} disabled={summary?.role === 'viewer'} onChange={event => void updateCareTask(task.id, event.target.value)}><option value="open">Open</option><option value="in_progress">In progress</option><option value="completed">Completed</option><option value="cancelled">Cancelled</option></select><p>{task.details}</p></article>) : <p>No follow-up tasks in this organization.</p>}</div></>}
          {section === 'Care management' && <div className="care-list"><h4>Appointments</h4><div className="module-form"><input aria-label="Appointment time" type="datetime-local" value={appointmentAt} onChange={event => setAppointmentAt(event.target.value)} /><input aria-label="Appointment reason" value={appointmentReason} onChange={event => setAppointmentReason(event.target.value)} maxLength={200} /><button className="plain-action" disabled={summary?.role === 'viewer' || !carePatientId || !appointmentAt} onClick={() => void scheduleAppointment()}>Schedule for selected patient</button><small>Uses synthetic appointments. Times must be in the future; clinicians can review portal requests.</small></div>{appointments.length ? appointments.map(appointment => <article key={appointment.id}><strong>{new Date(appointment.scheduled_at).toLocaleString()}</strong><span>{patients.find(patient => patient.id === appointment.patient_id)?.first_name ?? 'Patient'} · {appointment.duration_minutes} min · {appointment.status}</span><p>{appointment.reason || 'No reason supplied'} · Synthetic appointment</p>{['requested', 'scheduled'].includes(appointment.status) && <select aria-label={`Appointment status ${appointment.id}`} value={appointment.status} disabled={summary?.role === 'viewer'} onChange={event => void updateAppointment(appointment.id, event.target.value as AppointmentItem['status'])}><option value="requested" disabled={appointment.status !== 'requested'}>Requested</option><option value="scheduled">Scheduled</option><option value="cancelled">Cancelled</option>{appointment.status === 'scheduled' && <><option value="completed">Completed</option><option value="no_show">No show</option></>}</select>}</article>) : <p>No appointments in this organization.</p>}</div>}
          {section === 'Billing' && <div className="billing-list"><strong>Simulated invoices</strong><small>No payments are collected and no processor is connected.</small>{billingEntries.length ? billingEntries.map(entry => <article key={entry.id}><div><b>{entry.description}</b><span>{entry.period} · ${(entry.amount_cents / 100).toFixed(2)} · {entry.status}</span></div>{['simulated_draft', 'simulated'].includes(entry.status) && <button className="plain-action" disabled={summary?.role !== 'admin'} onClick={() => void updateInvoice(entry.id, 'simulated_issued')}>Mark simulated issued</button>}{['simulated_draft', 'simulated', 'simulated_issued'].includes(entry.status) && <button className="plain-action" disabled={summary?.role !== 'admin'} onClick={() => void updateInvoice(entry.id, 'simulated_void')}>Void</button>}</article>) : <p>No simulated invoice entries.</p>}</div>}
          {section === 'Integrations' && <><div className="module-form"><button className="plain-action" disabled={!patients.length} onClick={() => void previewFHIRExport()}>Preview synthetic FHIR export</button><small>FHIR-shaped local preview only. It does not contact an EHR or synchronize records.</small></div>{ehrExportPreview && <pre>{JSON.stringify(ehrExportPreview, null, 2)}</pre>}</>}
          {section === 'Patient portal' && summary && ['admin', 'clinician'].includes(summary.role) && <div className="module-form"><label>Synthetic patient<select className="voice-session-select" aria-label="Select patient for portal access" value={portalPatientId} onChange={event => setPortalPatientId(event.target.value)}><option value="">No patient selected</option>{patients.map(patient => <option key={patient.id} value={patient.id}>{patient.first_name} {patient.last_name} · {patient.external_id}</option>)}</select></label><input aria-label="Portal user email" type="email" value={portalEmail} onChange={event => setPortalEmail(event.target.value)} placeholder="Existing account email to link" /><button className="plain-action" disabled={busy || !portalPatientId || !portalEmail.trim()} onClick={() => void addSectionSample()}>Grant or restore access</button><button className="plain-action" disabled={!portalPatientId} onClick={() => void revokePortalAccess()}>Revoke access</button><small>Access is limited to the selected synthetic patient. Revocation blocks portal profile, care, and appointment routes.</small></div>}
          {section === 'Patient portal' && portalAuthorized && <div className="care-list"><h4>My synthetic appointments</h4><div className="module-form"><input aria-label="Requested appointment time" type="datetime-local" value={appointmentAt} onChange={event => setAppointmentAt(event.target.value)} /><input aria-label="Requested appointment reason" value={appointmentReason} onChange={event => setAppointmentReason(event.target.value)} maxLength={200} /><button className="plain-action" disabled={!appointmentAt} onClick={() => void requestPortalAppointment()}>Request appointment</button><small>Requests are synthetic and await the care team. Only the linked patient can see or cancel them.</small></div>{portalAppointments.length ? portalAppointments.map(appointment => <article key={appointment.id}><strong>{new Date(appointment.scheduled_at).toLocaleString()}</strong><span>{appointment.duration_minutes} min · {appointment.status}</span><p>{appointment.reason || 'No reason supplied'}</p>{['requested', 'scheduled'].includes(appointment.status) && <button className="plain-action" onClick={() => void cancelPortalAppointment(appointment.id)}>Cancel appointment</button>}</article>) : <p>No appointments linked to this portal account.</p>}</div>}
          <pre>{moduleData ? JSON.stringify(moduleData, null, 2) : 'Loading module data…'}</pre></section>}
        <div className="capability-note"><strong>Platform services</strong><p>Voice, clinical retrieval, patient portal, billing and external EHR/device connections are currently simulated or unavailable. Analytics include a synthetic non-clinical workload forecast; no clinical predictions are provided.</p></div>
      </div>
    </main>
  </div>
}
