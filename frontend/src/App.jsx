import { useCallback, useEffect, useMemo, useState } from 'react'
import SessionList from './components/SessionList'
import ChatPanel from './components/ChatPanel'
import ArtifactDrawer from './artifacts/ArtifactDrawer'
import { createAgent, createSession, deleteSession, fetchAgents, fetchMessages, fetchRuntimeAgentConfig, fetchSessions, testAgentConnection, testSavedAgentConnection, updateAgent, updateMessageArtifact, updateRuntimeAgentConfig, updateSession } from './api'
import useWebSocket from './hooks/useWebSocket'

const AGENT_TAGS = {
  BugWe: ['代码生成', 'Bug修复'],
  Claude: ['深度推理', '长文理解'],
  Codex: ['代码审查', 'Diff分析'],
  'Claude Code': ['Claude Code', 'CLI Agent'],
  'Codex CLI': ['Codex', 'CLI Agent'],
  'Gemini CLI': ['Gemini', 'CLI Agent'],
  Qwen: ['中文对话', '知识问答'],
  Orchestrator: ['任务拆解', '群聊调度'],
}

function agentIdForName(name) {
  return name === 'Orchestrator' ? 'orchestrator_group' : String(name || '').toLowerCase()
}

function agentNameForId(id, agents) {
  if (id === 'orchestrator_group') return 'Orchestrator'
  return agents.find(agent => agent.id === id)?.name || id
}

function normalizeAgent(agent) {
  return {
    id: agentIdForName(agent.name),
    name: agent.name,
    emoji: agent.avatar,
    avatar: agent.avatar,
    tags: agent.tags?.length ? agent.tags : (AGENT_TAGS[agent.name] || [agent.provider]),
    desc: agent.description,
    description: agent.description,
    provider: agent.provider,
    model: agent.model || '',
    apiBase: agent.apiBase || '',
    systemPrompt: agent.systemPrompt || '',
    custom: Boolean(agent.custom),
    groupChain: agent.groupChain,
  }
}

function attachMessageIdToArtifact(artifact, messageId) {
  if (!artifact) return null
  if (artifact.type === 'collection' && Array.isArray(artifact.items)) {
    return {
      ...artifact,
      messageId,
      items: artifact.items.map(item => ({ ...item, messageId })),
    }
  }
  return { ...artifact, messageId }
}

function attachMessageIdToDeployment(deployment, messageId) {
  if (!deployment) return null
  return {
    ...deployment,
    artifact: attachMessageIdToArtifact(deployment.artifact, messageId),
  }
}

function stripArtifactClientFields(artifact) {
  if (!artifact) return artifact
  if (artifact.type === 'collection' && Array.isArray(artifact.items)) {
    const { messageId, ...rest } = artifact
    return {
      ...rest,
      items: artifact.items.map(stripArtifactClientFields),
    }
  }
  const { messageId, ...rest } = artifact
  return rest
}

function sameArtifactItem(a, b) {
  if (!a || !b) return false
  if (a.id && b.id) return a.id === b.id
  return a.type === b.type && a.title === b.title && a.filename === b.filename
}

function replaceArtifactItem(currentArtifact, updatedItem) {
  if (!currentArtifact) return stripArtifactClientFields(updatedItem)
  if (currentArtifact.type === 'collection' && Array.isArray(currentArtifact.items)) {
    return {
      ...stripArtifactClientFields(currentArtifact),
      items: currentArtifact.items.map(item =>
        sameArtifactItem(item, updatedItem) ? stripArtifactClientFields(updatedItem) : stripArtifactClientFields(item),
      ),
    }
  }
  return stripArtifactClientFields(updatedItem)
}

function findArtifactForDeployment(messages, deployment) {
  const artifactId = deployment?.artifactId
  for (const message of messages) {
    const artifact = message.artifact
    if (!artifact) continue
    if (artifact.type === 'collection' && Array.isArray(artifact.items)) {
      const found = artifact.items.find(item => item.id === artifactId || item.type === 'html')
      if (found) return found
    }
    if (artifact.id === artifactId || artifact.type === 'html') return artifact
  }
  if (deployment?.artifact) return deployment.artifact
  return null
}

function normalizeMessage(message) {
  return {
    id: message.id,
    sender: message.sender,
    avatar: message.avatar,
    content: message.content,
    isUser: message.is_user,
    taskStatus: message.task_status?.steps || null,
    artifact: attachMessageIdToArtifact(message.artifact, message.id),
    deployment: attachMessageIdToDeployment(message.deployment, message.id),
  }
}

function normalizeSession(session) {
  const agentNames = session.agents || []
  const isGroup = session.type === 'group'
  const primaryAgent = agentNames.find(name => name !== 'Orchestrator') || agentNames[0] || 'BugWe'

  return {
    ...session,
    title: session.title || session.name,
    parent_agent_id: isGroup ? 'orchestrator_group' : agentIdForName(primaryAgent),
    group_agents: isGroup
      ? agentNames.filter(name => name !== 'Orchestrator').map(agentIdForName)
      : [],
    status: session.status || 'active',
    pinned: Boolean(session.pinned),
    archived_at: session.archived_at || null,
    task_status: session.status === 'archived' ? 'success' : 'idle',
    messages: [],
  }
}

export default function App() {
  const [agents, setAgents] = useState([])
  const [sessions, setSessions] = useState([])
  const [activeSessionId, setActiveSessionId] = useState(null)
  const [messages, setMessages] = useState([])
  const [drawerArtifact, setDrawerArtifact] = useState(null)
  const [expandedAgentId, setExpandedAgentId] = useState('bugwe')
  const [runtimeAgentConfig, setRuntimeAgentConfig] = useState({ claudeCodeCommand: '', codexCommand: '', geminiCommand: '' })

  const contactAgents = useMemo(
    () => agents.filter(agent => agent.name !== 'Orchestrator'),
    [agents],
  )

  useEffect(() => {
    let cancelled = false

    async function loadInitialData() {
      try {
        const [agentData, sessionData, runtimeConfig] = await Promise.all([
          fetchAgents(),
          fetchSessions(),
          fetchRuntimeAgentConfig().catch(() => ({ claudeCodeCommand: '', codexCommand: '', geminiCommand: '' })),
        ])
        if (cancelled) return

        const normalizedAgents = agentData.map(normalizeAgent)
        const normalizedSessions = sessionData.map(normalizeSession)

        setAgents(normalizedAgents)
        setSessions(normalizedSessions)
        setRuntimeAgentConfig(runtimeConfig || { claudeCodeCommand: '', codexCommand: '', geminiCommand: '' })

        if (normalizedSessions.length > 0) {
          const first = normalizedSessions[0]
          setActiveSessionId(first.id)
          setExpandedAgentId(first.parent_agent_id)
        }
      } catch (err) {
        console.error('Failed to load AgentHub data:', err)
      }
    }

    loadInitialData()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!activeSessionId) {
      setMessages([])
      return
    }

    let cancelled = false
    fetchMessages(activeSessionId)
      .then(data => {
        if (!cancelled) {
          setMessages(data.map(normalizeMessage))
        }
      })
      .catch(err => console.error('Failed to load messages:', err))

    return () => {
      cancelled = true
    }
  }, [activeSessionId])

  const updateSessionStatus = useCallback((sessionId, status) => {
    setSessions(prev =>
      prev.map(session =>
        session.id === sessionId
          ? {
              ...session,
              task_status: status,
              ...(status === 'processing' ? { status: 'active', archived_at: null } : {}),
            }
          : session,
      ),
    )
  }, [])

  const handleWsMessage = useCallback((data) => {
    if (data.type === 'error') {
      console.error('[WS Error]', data.message, data.detail || data.errors || '')
      if (activeSessionId) updateSessionStatus(activeSessionId, 'failed')
      return
    }

    const normalized = normalizeMessage(data)

    setMessages(prev => {
      const idx = prev.findIndex(message => message.id === normalized.id)
      if (idx >= 0) {
        const next = [...prev]
        next[idx] = normalized
        return next
      }
      return [...prev, normalized]
    })

    if (!data.is_user) {
      updateSessionStatus(data.session_id, data.content ? 'success' : 'processing')
    }

    if (data.content) {
      setSessions(prev =>
        prev.map(session =>
          session.id === data.session_id
            ? { ...session, preview: data.content.slice(0, 160), status: 'active', archived_at: null }
            : session,
        ),
      )
    }
  }, [activeSessionId, updateSessionStatus])

  const { send: wsSend, connected } = useWebSocket(activeSessionId, handleWsMessage)

  const activeSession = useMemo(() => {
    const session = sessions.find(item => item.id === activeSessionId)
    return session ? { ...session, messages } : null
  }, [activeSessionId, messages, sessions])

  const handleSelectSession = (id) => {
    const session = sessions.find(item => item.id === id)
    setActiveSessionId(id)
    setDrawerArtifact(null)
    if (session) setExpandedAgentId(session.parent_agent_id)
  }

  const handleToggleAgent = (agentId) => {
    setExpandedAgentId(prev => (prev === agentId ? null : agentId))
  }

  const handleStartChat = async (agentId) => {
    const agentName = agentNameForId(agentId, agents)
    try {
      const created = await createSession(`与 ${agentName} 的对话`, 'single', [agentName])
      const normalized = normalizeSession(created)
      setSessions(prev => [normalized, ...prev])
      setExpandedAgentId(normalized.parent_agent_id)
      setActiveSessionId(normalized.id)
      setMessages([])
    } catch (err) {
      console.error('Failed to create chat session:', err)
    }
  }

  const handleCreateTask = async (agentId, title) => {
    const agentName = agentNameForId(agentId, agents)
    try {
      const created = await createSession(title, 'single', [agentName])
      const normalized = normalizeSession(created)
      setSessions(prev => [normalized, ...prev])
      setExpandedAgentId(normalized.parent_agent_id)
      setActiveSessionId(normalized.id)
      setMessages([])
    } catch (err) {
      console.error('Failed to create task:', err)
    }
  }

  const handleCreateGroup = async (agentIds, title) => {
    const selectedAgentNames = agentIds.map(id => agentNameForId(id, agents))
    const uniqueAgentNames = ['Orchestrator', ...selectedAgentNames.filter(name => name !== 'Orchestrator')]

    try {
      const created = await createSession(title, 'group', uniqueAgentNames)
      const normalized = normalizeSession(created)
      setSessions(prev => [normalized, ...prev])
      setExpandedAgentId('orchestrator_group')
      setActiveSessionId(normalized.id)
      setMessages([])
    } catch (err) {
      console.error('Failed to create group chat:', err)
    }
  }

  const handleAddAgent = async (agent) => {
    try {
      const created = await createAgent(agent)
      const normalized = normalizeAgent(created)
      setAgents(prev => [...prev, normalized])
      setExpandedAgentId(normalized.id)
    } catch (err) {
      console.error('Failed to add agent:', err)
      throw err
    }
  }

  const handleTestAgentConnection = async (agent) => {
    return testAgentConnection(agent)
  }

  const handleTestSavedAgentConnection = async (agentName) => {
    return testSavedAgentConnection(agentName)
  }

  const handleUpdateAgent = async (agentName, updates) => {
    const updated = await updateAgent(agentName, updates)
    const normalized = normalizeAgent(updated)
    const previous = agents.find(agent => agent.name === agentName)
    setAgents(prev => prev.map(agent => (agent.name === agentName ? normalized : agent)))
    if (previous && previous.name !== normalized.name) {
      setSessions(prev =>
        prev.map(session => ({
          ...session,
          agents: (session.agents || []).map(name => (name === previous.name ? normalized.name : name)),
          parent_agent_id: session.parent_agent_id === previous.id ? normalized.id : session.parent_agent_id,
          group_agents: (session.group_agents || []).map(id => (id === previous.id ? normalized.id : id)),
        })),
      )
      setExpandedAgentId(current => (current === previous.id ? normalized.id : current))
    }
    return normalized
  }

  const handleUpdateRuntimeAgentConfig = async (updates) => {
    const next = await updateRuntimeAgentConfig(updates)
    setRuntimeAgentConfig(next)
    return next
  }

  const handleArchiveSession = async (sessionId) => {
    try {
      const updated = await updateSession(sessionId, { status: 'archived' })
      const normalized = normalizeSession(updated)
      setSessions(prev =>
        prev.map(session =>
          session.id === sessionId
            ? { ...session, ...normalized, task_status: 'success' }
            : session,
        ),
      )
    } catch (err) {
      console.error('Failed to archive session:', err)
    }
  }

  const handleRestoreSession = async (sessionId) => {
    try {
      const updated = await updateSession(sessionId, { status: 'active' })
      const normalized = normalizeSession(updated)
      setSessions(prev =>
        prev.map(session =>
          session.id === sessionId
            ? { ...session, ...normalized, task_status: 'idle' }
            : session,
        ),
      )
    } catch (err) {
      console.error('Failed to restore session:', err)
    }
  }

  const handleDeleteSession = async (sessionId) => {
    try {
      await deleteSession(sessionId)
      const next = sessions.filter(session => session.id !== sessionId)
      setSessions(next)
      if (activeSessionId === sessionId) {
        const replacement = next[0] || null
        setActiveSessionId(replacement?.id || null)
        setExpandedAgentId(replacement?.parent_agent_id || 'bugwe')
        setMessages([])
        setDrawerArtifact(null)
      }
    } catch (err) {
      console.error('Failed to delete session:', err)
    }
  }

  const handleTogglePinSession = async (sessionId) => {
    const current = sessions.find(session => session.id === sessionId)
    if (!current) return
    try {
      const updated = await updateSession(sessionId, { pinned: !current.pinned })
      const normalized = normalizeSession(updated)
      setSessions(prev =>
        prev.map(session =>
          session.id === sessionId ? { ...session, ...normalized, task_status: session.task_status } : session,
        ),
      )
    } catch (err) {
      console.error('Failed to update pinned session:', err)
    }
  }

  const handleSend = (text) => {
    if (!activeSessionId) return

    const sent = wsSend({
      session_id: activeSessionId,
      content: text,
    })

    if (sent) {
      updateSessionStatus(activeSessionId, 'processing')
    }
  }

  const handleOpenArtifact = (artifact) => setDrawerArtifact(artifact)

  const handleOpenPreview = (deployment) => {
    const artifact = findArtifactForDeployment(messages, deployment)
    if (artifact) {
      setDrawerArtifact({ ...artifact, title: deployment.artifactTitle || artifact.title || `预览 - ${deployment.url}` })
    }
  }

  const handleUpdateArtifact = async (updated) => {
    setDrawerArtifact(updated)
    if (!updated?.messageId) return

    const current = messages.find(message => message.id === updated.messageId)
    const nextArtifact = replaceArtifactItem(current?.artifact, updated)
    try {
      const saved = await updateMessageArtifact(updated.messageId, nextArtifact)
      const normalized = normalizeMessage(saved)
      setMessages(prev => prev.map(message => (message.id === normalized.id ? normalized : message)))

      const refreshedArtifact = normalized.artifact?.type === 'collection'
        ? normalized.artifact.items.find(item => sameArtifactItem(item, updated))
        : normalized.artifact
      if (refreshedArtifact) setDrawerArtifact(refreshedArtifact)
    } catch (err) {
      console.error('Failed to update artifact:', err)
    }
  }

  return (
    <div className="flex h-screen overflow-hidden bg-white">
        <SessionList
          agents={contactAgents}
          sessions={sessions}
          activeId={activeSessionId}
          expandedAgentId={expandedAgentId}
        onToggleAgent={handleToggleAgent}
        onSelectSession={handleSelectSession}
        onCreateTask={handleCreateTask}
        onStartChat={handleStartChat}
        onCreateGroup={handleCreateGroup}
          onAddAgent={handleAddAgent}
          runtimeAgentConfig={runtimeAgentConfig}
          onUpdateRuntimeAgentConfig={handleUpdateRuntimeAgentConfig}
          onTestAgentConnection={handleTestAgentConnection}
          onTestSavedAgentConnection={handleTestSavedAgentConnection}
          onUpdateAgent={handleUpdateAgent}
        onArchiveSession={handleArchiveSession}
        onRestoreSession={handleRestoreSession}
        onTogglePinSession={handleTogglePinSession}
        onDeleteSession={handleDeleteSession}
      />
      <ChatPanel
        session={activeSession}
        agents={contactAgents}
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
