import { useEffect, useRef, useCallback, useState } from 'react'

const WS_BASE = `ws://${window.location.host}`

export default function useWebSocket(sessionId, onMessage) {
  const wsRef = useRef(null)
  const reconnectTimer = useRef(null)
  const [connected, setConnected] = useState(false)

  const connect = useCallback(() => {
    if (!sessionId) return

    const url = `${WS_BASE}/ws/chat?session_id=${sessionId}`
    const ws = new WebSocket(url)
    wsRef.current = ws

    ws.onopen = () => {
      setConnected(true)
      console.log(`[WS] Connected to session ${sessionId}`)
    }

    ws.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data)
        onMessage(data)
      } catch (err) {
        console.warn('[WS] Failed to parse message:', err)
      }
    }

    ws.onclose = () => {
      setConnected(false)
      console.log('[WS] Disconnected, will reconnect in 2s...')
      reconnectTimer.current = setTimeout(connect, 2000)
    }

    ws.onerror = (err) => {
      console.error('[WS] Error:', err)
      ws.close()
    }
  }, [sessionId, onMessage])

  useEffect(() => {
    connect()
    return () => {
      clearTimeout(reconnectTimer.current)
      if (wsRef.current) {
        wsRef.current.onclose = null // prevent reconnect on intentional close
        wsRef.current.close()
      }
    }
  }, [connect])

  const send = useCallback((payload) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(payload))
      return true
    }
    console.warn('[WS] Not connected, cannot send')
    return false
  }, [])

  return { send, connected }
}
