import axios from 'axios'
import useAuthStore from '../store/authStore'

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'
const client = axios.create({ baseURL: API_URL })
const publicPaths = new Set(['/auth/login', '/auth/register', '/auth/refresh'])

client.interceptors.request.use((config) => {
  if (!publicPaths.has(config.url)) {
    const token = localStorage.getItem('access_token')
    config.session = localStorage.getItem('refresh_token')
    if (token) config.headers.Authorization = `Bearer ${token}`
    else delete config.headers.Authorization
  }
  return config
})

let pendingRefresh

async function renewSession(session) {
  try {
    const { data } = await axios.post(`${API_URL}/auth/refresh`, {
      refresh_token: session,
    })
    if (!data.access_token) throw new Error('Invalid refresh response')
    if (session === localStorage.getItem('refresh_token')) {
      useAuthStore.getState().updateAccessToken(data.access_token)
    }
  } catch (error) {
    if (session === localStorage.getItem('refresh_token') &&
        [400, 401, 403, 422].includes(error.response?.status)) {
      useAuthStore.getState().logout()
    }
    throw error
  } finally {
    if (pendingRefresh?.session === session) pendingRefresh = undefined
  }
}

client.interceptors.response.use(
  response => response,
  async error => {
    const request = error.config
    const message = error.response?.data?.detail || error.message || 'An error occurred'
    if (error.response?.status !== 401 || !request || publicPaths.has(request.url)) {
      throw new Error(message)
    }

    const session = localStorage.getItem('refresh_token')
    // A late response from a previous login must never replay under another user.
    if (request.session !== session) throw new Error(message)
    if (!session || request._retry) {
      useAuthStore.getState().logout()
      throw new Error(message)
    }

    request._retry = true
    const currentToken = localStorage.getItem('access_token')
    if (!currentToken || request.headers.Authorization === `Bearer ${currentToken}`) {
      if (pendingRefresh?.session !== session) {
        pendingRefresh = { session, promise: renewSession(session) }
      }
      await pendingRefresh.promise
    }
    if (session !== localStorage.getItem('refresh_token')) throw new Error(message)
    return client(request)
  }
)

export default client
