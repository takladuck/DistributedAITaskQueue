import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import * as authApi from '../api/auth'

const useAuthStore = create(
  persist(
    (set) => ({
      user: null,
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,

      login: async (email, password) => {
        const res = await authApi.login(email, password)
        const { access_token, refresh_token, user } = res.data
        localStorage.setItem('access_token', access_token)
        localStorage.setItem('refresh_token', refresh_token)
        set({ user, accessToken: access_token, refreshToken: refresh_token, isAuthenticated: true })
        return user
      },

      register: async (email, password) => {
        const res = await authApi.register(email, password)
        const { access_token, refresh_token, user } = res.data
        localStorage.setItem('access_token', access_token)
        localStorage.setItem('refresh_token', refresh_token)
        set({ user, accessToken: access_token, refreshToken: refresh_token, isAuthenticated: true })
        return user
      },

      logout: () => {
        localStorage.removeItem('access_token')
        localStorage.removeItem('refresh_token')
        set({ user: null, accessToken: null, refreshToken: null, isAuthenticated: false })
      },

      updateAccessToken: (accessToken) => {
        localStorage.setItem('access_token', accessToken)
        set({ accessToken })
      },

      updateUser: (user) => set({ user }),
    }),
    {
      name: 'auth-store',
      merge: (saved, initial) => {
        const accessToken = localStorage.getItem('access_token')
        const refreshToken = localStorage.getItem('refresh_token')
        if (!saved?.isAuthenticated || !saved.user || !accessToken) return initial
        return { ...initial, user: saved.user, accessToken, refreshToken, isAuthenticated: true }
      },
      partialize: (state) => ({
        user: state.user,
        isAuthenticated: state.isAuthenticated,
      }),
    }
  )
)

export default useAuthStore
