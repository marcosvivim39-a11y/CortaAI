import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { AuthProvider } from './contexts/AuthContext'
import './styles.css'
import './premium.css'
import './premium-extra.css'
import './results-redesign.css'
import './app-redesign.css'
import './editor-timeline.css'
import './neural-kinetic.css'
import './public-kinetic.css'
import './neural-complete.css'
import { applyTheme, getThemePreference } from './services/theme'

applyTheme(getThemePreference())

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <App />
      </AuthProvider>
    </BrowserRouter>
  </React.StrictMode>,
)
