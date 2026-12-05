import { useEffect, useRef, useCallback, useState } from 'react'

const WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8000'
const MAX_BACKOFF = 30000

export function useWebSocket(path, onMessage) {
  const wsRef = useRef(null)
  const retryRef = useRef(0)
  const timerRef = useRef(null)
  const pingRef = useRef(null)
  const unmountedRef = useRef(false)
  const onMessageRef = useRef(onMessage)
  const [connected, setConnected] = useState(false)

  // Keep latest callback without forcing WebSocket reconnects on every render
  useEffect(() => {
    onMessageRef.current = onMessage
  }, [onMessage])

  const connect = useCallback(() => {
    if (unmountedRef.current) return
    if (
      wsRef.current?.readyState === WebSocket.OPEN ||
      wsRef.current?.readyState === WebSocket.CONNECTING
    ) {
      return
    }

    const token = localStorage.getItem('access_token')
    if (!token) return

    const separator = path.includes('?') ? '&' : '?'
    const ws = new WebSocket(`${WS_URL}${path}${separator}token=${encodeURIComponent(token)}`)
    wsRef.current = ws

    ws.onopen = () => {
      setConnected(true)
      retryRef.current = 0
      pingRef.current = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send('ping')
      }, 30000)
    }

    ws.onmessage = (event) => {
      if (event.data === 'pong') return
      try {
        const data = JSON.parse(event.data)
        onMessageRef.current?.(data)
      } catch {
        // ignore non-JSON
      }
    }

    ws.onclose = (event) => {
      setConnected(false)
      clearInterval(pingRef.current)
      if (unmountedRef.current) return
      // Don't tight-loop on explicit auth/not-found rejections
      if (event.code === 4401 || event.code === 4404) return

      const delay = Math.min(1000 * Math.pow(2, retryRef.current), MAX_BACKOFF)
      retryRef.current++
      timerRef.current = setTimeout(connect, delay)
    }

    ws.onerror = () => {
      ws.close()
    }
  }, [path])

  useEffect(() => {
    unmountedRef.current = false
    connect()
    return () => {
      unmountedRef.current = true
      clearTimeout(timerRef.current)
      clearInterval(pingRef.current)
      wsRef.current?.close()
    }
  }, [connect])

  return { connected }
}

export function useJobWebSocket(jobId, onUpdate) {
  return useWebSocket(`/ws/jobs/${jobId}`, onUpdate)
}

export function useDashboardWebSocket(onUpdate) {
  return useWebSocket('/ws/dashboard', onUpdate)
}
