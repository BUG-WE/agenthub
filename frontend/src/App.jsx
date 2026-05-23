import { useState, useEffect, useCallback } from 'react'
import SessionList from './components/SessionList'
import ChatPanel from './components/ChatPanel'
import AgentPicker from './components/AgentPicker'
import ArtifactDrawer from './artifacts/ArtifactDrawer'
import { fetchSessions, createSession, fetchMessages } from './api'
import useWebSocket from './hooks/useWebSocket'

export default function App() {
  const [sessions, setSessions] = useState([])
  const [activeSessionId, setActiveSessionId] = useState(null)
  const [messages, setMessages] = useState([])
  const [drawerArtifact, setDrawerArtifact] = useState(null)
  const [showPicker, setShowPicker] = useState(false)

  const activeSession = sessions.find(s => s.id === activeSessionId) || null

  // ─── Load sessions on mount ─────────────────────────────────────────────────
  useEffect(() => {
    fetchSessions()
      .then(data => {
        setSessions(data)
        if (data.length > 0 && !activeSessionId) {
          setActiveSessionId(data[0].id)
        }
      })
      .catch(err => console.error('Failed to load sessions:', err))
  }, [])

  // ─── Load messages when session changes ─────────────────────────────────────
  useEffect(() => {
    if (!activeSessionId) {
      setMessages([])
      return
    }
    fetchMessages(activeSessionId)
      .then(data => setMessages(data.map(normalizeMessage)))
      .catch(err => console.error('Failed to load messages:', err))
  }, [activeSessionId])

  // ─── WebSocket: handle incoming messages ────────────────────────────────────
  const handleWsMessage = useCallback((data) => {
    // data is a serialized message from backend: { id, session_id, sender, avatar, content, is_user, task_status, artifact, deployment }
    if (data.type === 'error') {
      console.error('[WS Error]', data.message)
      return
    }

    setMessages(prev => {
      // Check if this message id already exists (update in place for streaming)
      const idx = prev.findIndex(m => m.id === data.id)
      if (idx >= 0) {
        const updated = [...prev]
        updated[idx] = normalizeMessage(data)
        return updated
      }
      return [...prev, normalizeMessage(data)]
    })

    // Update session preview in sidebar
    if (data.content) {
      setSessions(prev =>
        prev.map(s =>
          s.id === data.session_id
            ? { ...s, preview: data.content.slice(0, 80) }
            : s
        )
      )
    }
  }, [])

  const { send: wsSend, connected } = useWebSocket(activeSessionId, handleWsMessage)

  // ─── Normalize backend message to frontend format ───────────────────────────
  function normalizeMessage(msg) {
    return {
      id: msg.id,
      sender: msg.sender,
      avatar: msg.avatar,
      content: msg.content,
      isUser: msg.is_user,
      taskStatus: msg.task_status?.steps || null,
      artifact: msg.artifact || null,
      deployment: msg.deployment || null,
    }
  }

  // ─── Send message via WebSocket ─────────────────────────────────────────────
  const handleSend = (text) => {
    wsSend({
      session_id: activeSessionId,
      content: text,
    })
  }

  // ─── Create new session ─────────────────────────────────────────────────────
  const handleOpenPicker = () => {
    setShowPicker(true)
  }

  const handleAgentSelect = async (agent) => {
    setShowPicker(false)
    try {
      const newSession = await createSession(
        `与 ${agent.name} 的对话`,
        'single',
        [agent.name]
      )
      setSessions(prev => [newSession, ...prev])
      setActiveSessionId(newSession.id)
    } catch (err) {
      console.error('Failed to create session:', err)
    }
  }

  // ─── Select session ─────────────────────────────────────────────────────────
  const handleSelectSession = (id) => {
    setActiveSessionId(id)
    setDrawerArtifact(null)
  }

  // ─── Artifact / Preview handlers ────────────────────────────────────────────
  const handleOpenArtifact = (artifact) => {
    setDrawerArtifact(artifact)
  }

  const handleOpenPreview = (deployment) => {
    const codeMsg = messages.find(m => m.artifact?.type === 'code')
    if (codeMsg) {
      setDrawerArtifact({ ...codeMsg.artifact, title: `预览 - ${deployment.url}` })
    }
  }

  const handleUpdateArtifact = (updated) => {
    setDrawerArtifact(updated)
  }

  return (
    <div className="flex h-screen overflow-hidden bg-white">
      <SessionList
        sessions={sessions}
        activeId={activeSessionId}
        onSelect={handleSelectSession}
        onCreate={handleOpenPicker}
      />
      {showPicker && (
        <AgentPicker
          onSelect={handleAgentSelect}
          onClose={() => setShowPicker(false)}
        />
      )}
      <ChatPanel
        session={activeSession}
        messages={messages}
        onSend={handleSend}
        onOpenArtifact={handleOpenArtifact}
        onOpenPreview={handleOpenPreview}
        connected={connected}
      />
      {drawerArtifact && (
        <ArtifactDrawer
          artifact={drawerArtifact}
          onClose={() => setDrawerArtifact(null)}
          onUpdate={handleUpdateArtifact}
        />
      )}
    </div>
  )
}
