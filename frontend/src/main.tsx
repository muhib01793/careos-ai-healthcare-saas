import React from 'react'
import ReactDOM from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AuthPage } from './features/auth/AuthPage'
import { Workspace } from './features/workspace/Workspace'
import './styles.css'

const queryClient = new QueryClient()
function App() {
  const [authenticated, setAuthenticated] = React.useState(Boolean(sessionStorage.getItem('careos_access_token')))
  if (!authenticated) return <AuthPage onAuthenticated={() => setAuthenticated(true)} />
  return <Workspace onSignOut={() => { sessionStorage.removeItem('careos_access_token'); sessionStorage.removeItem('careos_organization_id'); setAuthenticated(false) }} />
}

ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><QueryClientProvider client={queryClient}><App /></QueryClientProvider></React.StrictMode>)
