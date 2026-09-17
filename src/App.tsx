import { Routes, Route, Navigate } from 'react-router-dom'
import Landing from './pages/Landing'
import Login from './pages/Login'
import Signup from './pages/Signup'
import Dashboard from './pages/Dashboard'
import NewProject from './pages/NewProject'
import Processing from './pages/Processing'
import Results from './pages/Results'
import Editor from './pages/Editor'
import Scheduler from './pages/Scheduler'
import Settings from './pages/Settings'
import Maintenance from './pages/Maintenance'
import Radar from './pages/Radar'
import AppLayout from './layouts/AppLayout'
import ProtectedRoute from './components/ProtectedRoute'
import Privacy from './pages/Privacy'
import Terms from './pages/Terms'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/login" element={<Login />} />
      <Route path="/signup" element={<Signup />} />
      <Route path="/privacy" element={<Privacy />} />
      <Route path="/terms" element={<Terms />} />

      <Route element={<ProtectedRoute />}>
        <Route element={<AppLayout />}>
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/radar" element={<Radar />} />
          <Route path="/projects/new" element={<NewProject />} />
          <Route path="/projects/:id/processing" element={<Processing />} />
          <Route path="/projects/:id/results" element={<Results />} />
          <Route path="/projects/:id/clips/:clipId/edit" element={<Editor />} />
          <Route path="/schedule" element={<Scheduler />} />
          <Route path="/maintenance" element={<Maintenance />} />
          <Route path="/settings" element={<Settings />} />
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
