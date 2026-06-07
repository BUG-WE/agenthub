import { useEffect, useRef, useCallback, useState } from 'react'

const WS_BASE = `ws://${window.location.host}`
const HEARTBEAT_INTERVAL_MS = 15000
const HEARTBEAT_TIMEOUT_MS = 8000
const RECONNECT_BASE_DELAY_MS = 1000
const RECONNECT_MAX_DELAY_MS = 30000

function jitterDelay(delay) {
  const jitter = delay * 0.25
  return Math.round(delay - jitter + Math.random() * jitter * 2)
}

function makeStatus(overrides = {}) {
  return {
    phase: 'idle',
    connected: false,
    manualReconnect: false,
    reconnectAttempt: 0,
    nextRetryAt: null,
    lastConnectedAt: null,
    lastDisconnectedAt: null,
    lastError: '',
    ...overrides,
  }
}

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
  const reconnectTimerRef = useRef(null)
  const heartbeatTimerRef = useRef(null)
  const heartbeatTimeoutRef = useRef(null)
  const subscribedRef = useRef(new Set())
  const onMessageRef = useRef(onMessage)
  const reconnectAttemptRef = useRef(0)
  const manualReconnectRef = useRef(false)
  const intentionalCloseRef = useRef(false)
  const connectRef = useRef(null)
  const [status, setStatus] = useState(() => makeStatus())

  const connected = status.connected

  useEffect(() => { onMessageRef.current = onMessage }, [onMessage])

  const clearReconnectTimer = useCallback(() => {
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current)
      reconnectTimerRef.current = null
    }
  }, [])

  const clearHeartbeat = useCallback(() => {
    if (heartbeatTimerRef.current !== null) {
      window.clearInterval(heartbeatTimerRef.current)
      heartbeatTimerRef.current = null
    }
    if (heartbeatTimeoutRef.current !== null) {
      window.clearTimeout(heartbeatTimeoutRef.current)
      heartbeatTimeoutRef.current = null
    }
  }, [])

  const isOpen = useCallback(() => wsRef.current?.readyState === WebSocket.OPEN, [])

  const safeSendJson = useCallback((payload) => {
    const ws = wsRef.current
    if (ws?.readyState !== WebSocket.OPEN) return false
    try {
      ws.send(JSON.stringify(payload))
      return true
    } catch (err) {
      console.warn('[WS] Send failed:', err)
      return false
    }
  }, [])

  const sendSubscribe = useCallback((sessionId) => {
    safeSendJson({ type: 'subscribe', session_id: sessionId })
  }, [safeSendJson])

  const sendUnsubscribe = useCallback((sessionId) => {
    safeSendJson({ type: 'unsubscribe', session_id: sessionId })
  }, [safeSendJson])

  const startHeartbeat = useCallback(() => {
    clearHeartbeat()
    heartbeatTimerRef.current = window.setInterval(() => {
      const ws = wsRef.current
      if (ws?.readyState !== WebSocket.OPEN) return

      if (heartbeatTimeoutRef.current !== null) {
        window.clearTimeout(heartbeatTimeoutRef.current)
      }

      const sent = safeSendJson({ type: 'ping', ts: Date.now() })
      if (!sent) return

      heartbeatTimeoutRef.current = window.setTimeout(() => {
        if (wsRef.current === ws && ws.readyState === WebSocket.OPEN) {
          setStatus(prev => makeStatus({
            ...prev,
            phase: 'stale',
            connected: false,
            lastError: 'Heartbeat timeout',
          }))
          ws.close()
        }
      }, HEARTBEAT_TIMEOUT_MS)
    }, HEARTBEAT_INTERVAL_MS)
  }, [clearHeartbeat, safeSendJson])

  const scheduleReconnect = useCallback((reason = '') => {
    clearReconnectTimer()
    clearHeartbeat()

    if (intentionalCloseRef.current) return
    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      setStatus(prev => makeStatus({
        ...prev,
        phase: 'offline',
        connected: false,
        lastDisconnectedAt: Date.now(),
        lastError: reason || prev.lastError || 'Browser is offline',
      }))
      return
    }

    reconnectAttemptRef.current += 1
    const attempt = reconnectAttemptRef.current
    const rawDelay = Math.min(
      RECONNECT_MAX_DELAY_MS,
      RECONNECT_BASE_DELAY_MS * (2 ** Math.max(0, attempt - 1)),
    )
    const delay = jitterDelay(rawDelay)
    const nextRetryAt = Date.now() + delay

    setStatus(prev => makeStatus({
      ...prev,
      phase: 'reconnecting',
      connected: false,
      manualReconnect: manualReconnectRef.current,
      reconnectAttempt: attempt,
      nextRetryAt,
      lastDisconnectedAt: Date.now(),
      lastError: reason || prev.lastError,
    }))

    reconnectTimerRef.current = window.setTimeout(() => {
      reconnectTimerRef.current = null
      connectRef.current?.()
    }, delay)
  }, [clearHeartbeat, clearReconnectTimer])

  const connect = useCallback(() => {
    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      scheduleReconnect('Browser is offline')
      return
    }

    const current = wsRef.current
    if (
      current &&
      (current.readyState === WebSocket.OPEN || current.readyState === WebSocket.CONNECTING)
    ) {
      return
    }

    clearReconnectTimer()
    intentionalCloseRef.current = false

    const manualReconnect = manualReconnectRef.current
    setStatus(prev => makeStatus({
      ...prev,
      phase: manualReconnect ? 'manual_reconnecting' : 'connecting',
      connected: false,
      manualReconnect,
      nextRetryAt: null,
    }))

    const ws = new WebSocket(`${WS_BASE}/ws/chat`)
    wsRef.current = ws

    ws.onopen = () => {
      if (wsRef.current !== ws) return
      reconnectAttemptRef.current = 0
      manualReconnectRef.current = false
      setStatus(prev => makeStatus({
        ...prev,
        phase: 'connected',
        connected: true,
        manualReconnect: false,
        reconnectAttempt: 0,
        nextRetryAt: null,
        lastConnectedAt: Date.now(),
        lastError: '',
      }))
      subscribedRef.current.forEach(id => sendSubscribe(id))
      startHeartbeat()
      console.log('[WS] Connected')
    }

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        if (data?.type === 'pong') {
          if (heartbeatTimeoutRef.current !== null) {
            window.clearTimeout(heartbeatTimeoutRef.current)
            heartbeatTimeoutRef.current = null
          }
          return
        }
        if (data?.type === 'subscribed' || data?.type === 'unsubscribed') return
        onMessageRef.current?.(data)
      } catch (err) {
        console.warn('[WS] Failed to parse message:', err)
      }
    }

    ws.onclose = (event) => {
      if (wsRef.current === ws) wsRef.current = null
      clearHeartbeat()
      if (intentionalCloseRef.current) return
      const reason = event.reason || `closed ${event.code || ''}`.trim()
      console.log('[WS] Disconnected:', reason)
      scheduleReconnect(reason)
    }

    ws.onerror = () => {
      if (wsRef.current !== ws) return
      setStatus(prev => makeStatus({
        ...prev,
        phase: 'error',
        connected: false,
        lastError: 'WebSocket error',
      }))
      ws.close()
    }
  }, [clearHeartbeat, clearReconnectTimer, scheduleReconnect, sendSubscribe, startHeartbeat])

  useEffect(() => {
    connectRef.current = connect
  }, [connect])

  useEffect(() => {
    connect()

    const handleOnline = () => {
      reconnectAttemptRef.current = 0
      manualReconnectRef.current = false
      connectRef.current?.()
    }
    const handleOffline = () => {
      clearReconnectTimer()
      clearHeartbeat()
      const ws = wsRef.current
      if (ws && ws.readyState !== WebSocket.CLOSED) {
        ws.onclose = null
        ws.close()
      }
      wsRef.current = null
      setStatus(prev => makeStatus({
        ...prev,
        phase: 'offline',
        connected: false,
        nextRetryAt: null,
        lastDisconnectedAt: Date.now(),
        lastError: 'Browser is offline',
      }))
    }
    const handleVisibilityChange = () => {
      if (document.visibilityState !== 'visible') return
      const ws = wsRef.current
      if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
        connectRef.current?.()
      } else if (ws.readyState === WebSocket.OPEN) {
        safeSendJson({ type: 'ping', ts: Date.now() })
      }
    }

    window.addEventListener('online', handleOnline)
    window.addEventListener('offline', handleOffline)
    document.addEventListener('visibilitychange', handleVisibilityChange)

    return () => {
      intentionalCloseRef.current = true
      clearReconnectTimer()
      clearHeartbeat()
      window.removeEventListener('online', handleOnline)
      window.removeEventListener('offline', handleOffline)
      document.removeEventListener('visibilitychange', handleVisibilityChange)
      const ws = wsRef.current
      if (ws) {
        ws.onclose = null
        ws.close()
      }
      wsRef.current = null
      subscribedRef.current.clear()
    }
  }, [clearHeartbeat, clearReconnectTimer, connect, safeSendJson])

  useEffect(() => {
    const next = new Set((sessionIds || []).filter(id => typeof id === 'number'))
    const current = subscribedRef.current

    next.forEach(id => {
      if (!current.has(id)) {
        current.add(id)
        sendSubscribe(id)
      }
    })

    Array.from(current).forEach(id => {
      if (!next.has(id)) {
        current.delete(id)
        sendUnsubscribe(id)
      }
    })
  }, [sessionIds, sendSubscribe, sendUnsubscribe, connected])

  const send = useCallback((payload) => {
    if (!isOpen()) {
      console.warn('[WS] Not connected, cannot send')
      return {
        ok: false,
        reason: status.phase === 'offline' ? 'offline' : 'disconnected',
        message: status.phase === 'offline'
          ? '浏览器离线，消息未发送。'
          : 'WebSocket 未连接，消息未发送。',
      }
    }

    if (payload?.session_id && !subscribedRef.current.has(payload.session_id)) {
      subscribedRef.current.add(payload.session_id)
      sendSubscribe(payload.session_id)
    }

    const ok = safeSendJson({ type: payload?.type || 'message', ...payload })
    return ok
      ? { ok: true }
      : { ok: false, reason: 'send_failed', message: '消息发送失败，请重连后再试。' }
  }, [isOpen, safeSendJson, sendSubscribe, status.phase])

  const reconnect = useCallback(() => {
    manualReconnectRef.current = true
    reconnectAttemptRef.current = 0
    clearReconnectTimer()
    clearHeartbeat()
    intentionalCloseRef.current = false
    const ws = wsRef.current
    if (ws && ws.readyState !== WebSocket.CLOSED) {
      ws.onclose = null
      ws.close()
    }
    wsRef.current = null
    setStatus(prev => makeStatus({
      ...prev,
      phase: 'manual_reconnecting',
      connected: false,
      manualReconnect: true,
      reconnectAttempt: 0,
      nextRetryAt: null,
      lastError: '',
    }))
    connectRef.current?.()
  }, [clearHeartbeat, clearReconnectTimer])

  return { send, connected, reconnect, status }
}
