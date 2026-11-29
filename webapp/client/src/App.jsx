import { useState, useEffect } from 'react'
import Dashboard from './pages/Dashboard'
import ImportLinks from './pages/ImportLinks'
import UsefulLinks from './pages/UsefulLinks'
import Kanban from './pages/Kanban'
import Outreach from './pages/Outreach'
import EmailReview from './pages/EmailReview'
import ApplyQueue from './pages/ApplyQueue'
import Analytics from './pages/Analytics'
import AddJob from './pages/AddJob'
import Settings from './pages/Settings'
import CodeMap from './pages/CodeMap'
import './App.css'

export default function App() {
  const [page, setPage]         = useState('dashboard')
  const [anonymize, setAnonymize] = useState(false)
  // Active search track (Core / Security / General / Drone), remembered between visits
  const [track, setTrack] = useState(() => { try { return localStorage.getItem('activeTrack') || 'Core' } catch { return 'Core' } })
  const [tracks, setTracks] = useState([])
  useEffect(() => { fetch('http://localhost:5300/api/tracks').then(r => r.json()).then(setTracks).catch(() => {}) }, [])
  const changeTrack = t => { setTrack(t); try { localStorage.setItem('activeTrack', t) } catch { /* ignore */ } }

  return (
    <div className="app">
      <nav className="app-nav">
        <span className="nav-brand">Job Search DB</span>
        <button className={page === 'dashboard' ? 'nav-link active' : 'nav-link'} onClick={() => setPage('dashboard')}>Dashboard</button>
        <button className={page === 'queue'     ? 'nav-link active' : 'nav-link'} onClick={() => setPage('queue')}>Apply Queue</button>
        <button className={page === 'kanban'    ? 'nav-link active' : 'nav-link'} onClick={() => setPage('kanban')}>Pipeline</button>
        <button className={page === 'analytics'    ? 'nav-link active' : 'nav-link'} onClick={() => setPage('analytics')}>Analytics</button>
        <button className={page === 'outreach'  ? 'nav-link active' : 'nav-link'} onClick={() => setPage('outreach')}>Outreach</button>
        <button className={page === 'emailreview' ? 'nav-link active' : 'nav-link'} onClick={() => setPage('emailreview')}>Email Review</button>
        <button className={page === 'add'       ? 'nav-link active' : 'nav-link'} onClick={() => setPage('add')}>Add Job</button>
        <button className={page === 'import'    ? 'nav-link active' : 'nav-link'} onClick={() => setPage('import')}>Import Links</button>
        <button className={page === 'useful'    ? 'nav-link active' : 'nav-link'} onClick={() => setPage('useful')}>Useful Links</button>
        <button className={page === 'developer' ? 'nav-link active' : 'nav-link'} onClick={() => setPage('developer')}>Developer</button>
        <button className={page === 'settings'  ? 'nav-link active' : 'nav-link'} onClick={() => setPage('settings')}>Settings</button>
        <label className="anon-toggle nav-anon">
          <span>Track</span>
          <select value={track} onChange={e => changeTrack(e.target.value)}>
            {(tracks.length ? tracks : [{ name: 'Core' }]).map(t => <option key={t.name} value={t.name}>{t.name}</option>)}
          </select>
        </label>
        <label className="anon-toggle nav-anon">
          <input type="checkbox" checked={anonymize} onChange={e => setAnonymize(e.target.checked)} />
          <span>Anonymize</span>
        </label>
      </nav>

      {page === 'dashboard' && <Dashboard anonymize={anonymize} />}
      {page === 'queue' && <ApplyQueue track={track} />}
      {page === 'analytics' && <Analytics track={track} />}
      {page === 'kanban' && <Kanban anonymize={anonymize} track={track} />}
      {page === 'outreach' && <Outreach anonymize={anonymize} />}
      {page === 'emailreview' && <EmailReview />}
      {page === 'add'    && <AddJob track={track} />}
      {page === 'import' && <ImportLinks />}
      {page === 'useful' && <UsefulLinks />}
      {page === 'developer' && <CodeMap />}
      {page === 'settings' && <Settings />}
    </div>
  )
}
