import { useEffect, useRef, useCallback, useState } from 'react'

const WS_BASE = `ws://${window.location.host}`

/**
 * Maintain a single WebSocket connection for the whole app and subscribe to
 * multiple sessions concurrently. The backend routes broadcasts by session_id,
 * so background sessions keep streaming even when the user has switched views,
 * and a single session can have multiple in-flight tasks at once.
 *
 * @param {number[]} sessionIds  sessions to subscribe to (reactive)
 * @param {(payload: any) => void} onMessage  inbound payload handler
 */
export default function useWebSocket(sessionIds, onMessage) {
  const wsRef = useRef(null)
  const reconnectTimer = useRef(null)
  const subscribedRef = useRef(new Set())
  const onMessageRef = useRef(onMessage)
  const [connected, setConnected] = useState(false)

  // Keep onMessage stable across renders without resubscribing the socket.
  useEffect(() => { onMessageRef.current = onMessage }, [onMessage])

  const sendSubscribe = useCallback((sessionId) => {
    const ws = wsRef.current
    if (!ws || ws.readyState !== WebSocket.OPEN) return
    ws.send(JSON.stringify({ type: 'subscribe', session_id: sessionId }))
  }, [])

  const sendUnsubscribe = useCallback((sessionId) => {
    const ws = wsRef.current
    if (!ws || ws.readyState !== WebSocket.OPEN) return
    ws.send(JSON.stringify({ type: 'unsubscribe', session_id: sessionId }))
  }, [])

  const connect = useCallback(() => {
    if (wsRef.current && wsRef.current.readyState !== WebSocket.CLOSED) return

    const ws = new WebSocket(`${WS_BASE}/ws/chat`)
    wsRef.current = ws

    ws.onopen = () => {
      setConnected(true)
      // Re-subscribe to every active session after a (re)connect.
      subscribedRef.current.forEach(id => sendSubscribe(id))
      console.log('[WS] Connected')
    }

    ws.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data)
        if (data?.type === 'subscribed' || data?.type === 'unsubscribed') return
        onMessageRef.current?.(data)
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
  }, [sendSubscribe])

  // Open the connection once on mount, close on unmount.
  useEffect(() => {
    connect()
    return () => {
      clearTimeout(reconnectTimer.current)
      const ws = wsRef.current
      if (ws) {
        ws.onclose = null // prevent reconnect on intentional close
        ws.close()
      }
      wsRef.current = null
      subscribedRef.current.clear()
    }
  }, [connect])

  // Reconcile desired sessionIds with current subscriptions.
  useEffect(() => {
    const next = new Set((sessionIds || []).filter(id => typeof id === 'number'))
    const current = subscribedRef.current

    // Subscribe to new ones
    next.forEach(id => {
      if (!current.has(id)) {
        current.add(id)
        sendSubscribe(id)
      }
    })

    // Unsubscribe from dropped ones
    Array.from(current).forEach(id => {
      if (!next.has(id)) {
        current.delete(id)
        sendUnsubscribe(id)
      }
    })
  }, [sessionIds, sendSubscribe, sendUnsubscribe, connected])

  const send = useCallback((payload) => {
    const ws = wsRef.current
    if (ws?.readyState !== WebSocket.OPEN) {
      console.warn('[WS] Not connected, cannot send')
      return false
    }
    // Make sure backend knows about this session before broadcasting back.
    if (payload?.session_id && !subscribedRef.current.has(payload.session_id)) {
      subscribedRef.current.add(payload.session_id)
      sendSubscribe(payload.session_id)
    }
    ws.send(JSON.stringify({ type: 'message', ...payload }))
    return true
  }, [sendSubscribe])

  const reconnect = useCallback(() => {
    clearTimeout(reconnectTimer.current)
    const ws = wsRef.current
    if (ws && ws.readyState !== WebSocket.CLOSED) {
      ws.onclose = null
      ws.close()
    }
    wsRef.current = null
    setConnected(false)
    connect()
  }, [connect])

  return { send, connected, reconnect }
}
