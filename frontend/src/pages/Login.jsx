import { useState, useEffect } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import axios from 'axios'
import useAuthStore from '../store/authStore'

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

export default function Login() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [backendState, setBackendState] = useState({ status: 'waking', workers: 0 })
  const { login } = useAuthStore()
  const navigate = useNavigate()

  useEffect(() => {
    const controller = new AbortController()
    let timer
    async function checkHealth() {
      try {
        const { data } = await axios.get(`${API_URL}/health`, { timeout: 90000, signal: controller.signal })
        if (controller.signal.aborted) return
        const workers = data?.active_workers ?? 0
        const online = data?.status === 'ok' && workers > 0
        setBackendState({ status: online ? 'online' : 'degraded', workers })
        if (online) return
      } catch {
        if (controller.signal.aborted) return
        setBackendState({ status: 'offline', workers: 0 })
      }
      timer = setTimeout(checkHealth, 15000)
    }
    checkHealth()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [])

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      await login(email, password)
      navigate('/dashboard')
    } catch (err) {
      setError(err.message || 'Login failed')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-brand-950 via-gray-900 to-gray-950 p-4">
      <div className="w-full max-w-md animate-slide-up">
        {/* Logo */}
        <div className="text-center mb-6">
          <div className="w-16 h-16 mx-auto rounded-2xl bg-gradient-to-br from-brand-500 to-brand-700 flex items-center justify-center text-3xl shadow-2xl mb-4">
            ⚙
          </div>
          <h1 className="text-2xl font-bold text-white">AI Task Queue</h1>
          <p className="text-gray-400 text-sm mt-1">Sign in to manage your AI tasks</p>

          {/* Cold-start / Health status pill */}
          <div className="mt-3 flex justify-center">
            {backendState.status === 'waking' && (
              <span className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs bg-yellow-900/40 border border-yellow-700/50 text-yellow-300">
                <span className="w-2 h-2 rounded-full bg-yellow-400 animate-pulse" />
                Waking up cloud backend (cold start)...
              </span>
            )}
            {backendState.status === 'online' && (
              <span className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs bg-green-900/40 border border-green-700/50 text-green-300">
                <span className="w-2 h-2 rounded-full bg-green-400" />
                Backend Online · {backendState.workers} {backendState.workers === 1 ? 'Worker' : 'Workers'} Ready
              </span>
            )}
            {backendState.status === 'degraded' && (
              <span className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs bg-yellow-900/40 border border-yellow-700/50 text-yellow-300">
                <span className="w-2 h-2 rounded-full bg-yellow-400" />
                Waiting for database, Redis or workers
              </span>
            )}
            {backendState.status === 'offline' && (
              <span className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs bg-red-900/40 border border-red-700/50 text-red-300">
                <span className="w-2 h-2 rounded-full bg-red-400" />
                Backend unreachable ? Retrying
              </span>
            )}
          </div>
        </div>

        <div className="card p-8 bg-gray-900/80 border-gray-800 backdrop-blur">
          <h2 className="text-xl font-bold text-white mb-6">Welcome back</h2>

          {error && (
            <div className="mb-4 p-3 rounded-xl bg-red-900/30 border border-red-800/50 text-red-400 text-sm">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-300 mb-1.5">Email</label>
              <input
                id="login-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="input"
                placeholder="you@example.com"
                required
                autoComplete="email"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-300 mb-1.5">Password</label>
              <input
                id="login-password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="input"
                placeholder="••••••••"
                required
                autoComplete="current-password"
              />
            </div>
            <button
              id="login-submit"
              type="submit"
              disabled={loading}
              className="btn-primary w-full justify-center py-3 text-base"
            >
              {loading ? <span className="spinner w-5 h-5" /> : 'Sign In'}
            </button>
          </form>
          <Link to="/demo" className="block mt-5 text-center text-brand-300 underline">Try the queue simulator</Link>

          <p className="text-center text-sm text-gray-400 mt-6">
            Don't have an account?{' '}
            <Link to="/register" className="text-brand-400 hover:text-brand-300 font-medium transition-colors">
              Create one
            </Link>
          </p>
        </div>
      </div>
    </div>
  )
}
