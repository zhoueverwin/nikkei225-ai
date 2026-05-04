import { StrictMode, Component, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import './App.css'
import App from './App.tsx'
import { AuthProvider } from './context/AuthContext'
import { LoginModal } from './components/auth/LoginModal'
import { PaywallModal } from './components/auth/PaywallModal'

class ErrorBoundary extends Component<{ children: ReactNode }, { error: string | null }> {
  state = { error: null as string | null };
  static getDerivedStateFromError(error: Error) {
    return { error: error.message + '\n' + error.stack };
  }
  render() {
    if (this.state.error) {
      return <pre style={{ padding: 20, color: 'red', fontSize: 12, whiteSpace: 'pre-wrap' }}>{this.state.error}</pre>;
    }
    return this.props.children;
  }
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ErrorBoundary>
      <AuthProvider>
        <App />
        <LoginModal />
        <PaywallModal />
      </AuthProvider>
    </ErrorBoundary>
  </StrictMode>,
)
