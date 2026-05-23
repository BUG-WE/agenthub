import { useCallback, useEffect, useMemo, useState } from 'react'
import SessionList from './components/SessionList'
import ChatPanel from './components/ChatPanel'
import ArtifactDrawer from './artifacts/ArtifactDrawer'
import { createSession, fetchAgents, fetchMessages, fetchSessions } from './api'
import useWebSocket from './hooks/useWebSocket'

const AGENT_TAGS = {
  BugWe: ['代码生成', 'Bug修复'],
  Claude: ['深度推理', '长文理解'],
  Codex: ['代码审查', 'Diff分析'],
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
    tags: AGENT_TAGS[agent.name] || [agent.provider],
    desc: agent.description,
    description: agent.description,
    provider: agent.provider,
    groupChain: agent.groupChain,
  }
}

function normalizeMessage(message) {
  return {
    id: message.id,
    sender: message.sender,
    avatar: message.avatar,
    content: message.content,
    isUser: message.is_user,
    taskStatus: message.task_status?.steps || null,
    artifact: message.artifact || null,
    deployment: message.deployment || null,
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
    task_status: 'idle',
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

  const contactAgents = useMemo(
    () => agents.filter(agent => agent.name !== 'Orchestrator'),
    [agents],
  )

  useEffect(() => {
    let cancelled = false

    async function loadInitialData() {
      try {
        const [agentData, sessionData] = await Promise.all([fetchAgents(), fetchSessions()])
        if (cancelled) return

        const normalizedAgents = agentData.map(normalizeAgent)
        const normalizedSessions = sessionData.map(normalizeSession)

        setAgents(normalizedAgents)
        setSessions(normalizedSessions)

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
        session.id === sessionId ? { ...session, task_status: status } : session,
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
            ? { ...session, preview: data.content.slice(0, 160) }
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
    const codeMsg = messages.find(message => message.artifact?.type === 'code')
    if (codeMsg) {
      setDrawerArtifact({ ...codeMsg.artifact, title: `预览 - ${deployment.url}` })
    }
  }

  const handleUpdateArtifact = (updated) => setDrawerArtifact(updated)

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
