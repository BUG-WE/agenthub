import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import SessionList from './components/SessionList'
import ChatPanel from './components/ChatPanel'
import AgentDashboard from './components/AgentDashboard'
import ArtifactDrawer from './artifacts/ArtifactDrawer'
import { artifactIsBinaryAttachment, artifactLooksHtml } from './artifacts/artifactUtils'
import { applyPatch, createAgent, createSession, deleteAgent, deleteSession, fetchAgentDashboard, fetchAgents, fetchMessages, fetchSessions, regenerateMessage, testAgentConnection, testSavedAgentConnection, updateAgent, updateMessage, updateMessageArtifact, updateSession } from './api'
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
    commandPath: agent.commandPath || '',
    systemPrompt: agent.systemPrompt || '',
    toolNames: Array.isArray(agent.toolNames) ? agent.toolNames : null,
    defaultToolNames: Array.isArray(agent.defaultToolNames) ? agent.defaultToolNames : null,
    nativeCapabilities: Array.isArray(agent.nativeCapabilities) ? agent.nativeCapabilities : [],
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

function iterArtifactItems(artifact) {
  if (!artifact) return []
  if (artifact.type === 'collection' && Array.isArray(artifact.items)) return artifact.items
  return [artifact]
}

/**
 * Walk the session's history (older messages first relative to the diff) to
 * find a code/file/html artifact that the diff would target. Match priority:
 *   1. exact filename match against the diff's +++ b/<filename>
 *   2. fallback to the most recent non-diff artifact
 */
function findApplyBase(messages, diffMessageId, targetFilename) {
  const diffIndex = messages.findIndex(m => m.id === diffMessageId)
  if (diffIndex < 0) return null
  const candidates = messages.slice(0, diffIndex)
  for (let i = candidates.length - 1; i >= 0; i--) {
    const msg = candidates[i]
    for (const item of iterArtifactItems(msg.artifact)) {
      if (!item || item.type === 'diff') continue
      if (targetFilename && (item.filename || '') === targetFilename) {
        return { messageId: msg.id, artifact: item }
      }
    }
  }
  // Loose fallback: most recent non-diff artifact regardless of filename
  for (let i = candidates.length - 1; i >= 0; i--) {
    const msg = candidates[i]
    for (const item of iterArtifactItems(msg.artifact)) {
      if (!item || item.type === 'diff') continue
      return { messageId: msg.id, artifact: item }
    }
  }
  return null
}

function extractDiffTargetFilename(diffText) {
  const match = /^\+\+\+ (?:b\/)?(.+?)(?:\s|$)/m.exec(diffText || '')
  return match ? match[1].trim() : ''
}

function findArtifactForDeployment(messages, deployment) {
  const artifactId = deployment?.artifactId
  if (artifactId) {
    for (const message of messages) {
      const artifact = message.artifact
      if (!artifact) continue
      if (artifact.type === 'collection' && Array.isArray(artifact.items)) {
        const found = artifact.items.find(item => item.id === artifactId)
        if (found) return found
      }
      if (artifact.id === artifactId) return artifact
    }
  }
  if (deployment?.artifact) return deployment.artifact
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const artifact = messages[index].artifact
    if (!artifact) continue
    if (artifact.type === 'collection' && Array.isArray(artifact.items)) {
      const found = [...artifact.items].reverse().find(item => artifactLooksHtml(item))
      if (found) return found
    }
    if (artifactLooksHtml(artifact)) return artifact
  }
  return null
}

function normalizeMessage(message) {
  return {
    id: message.id,
    sessionId: message.session_id || null,
    sessionName: message.session_name || null,
    sessionType: message.session_type || null,
    sessionAgents: message.session_agents || [],
    sender: message.sender,
    avatar: message.avatar,
    content: message.content,
    kind: message.kind || 'message',
    taskId: message.task_id || null,
    isUser: message.is_user,
    taskStatus: message.task_status || null,
    streaming: Boolean(message.streaming),
    artifact: attachMessageIdToArtifact(message.artifact, message.id),
    deployment: attachMessageIdToDeployment(message.deployment, message.id),
    attachments: message.attachments || [],
    reasoning: message.reasoning || '',
    replyToMessageId: message.reply_to_message_id || null,
    replySnapshot: message.reply_snapshot || null,
    pinned: Boolean(message.pinned),
    pinnedAt: message.pinned_at || null,
    createdAt: message.created_at || null,
    meta: message.meta || null,
  }
}

function isToolCallEvent(data) {
  return data?.type === 'tool_call_started'
    || data?.type === 'tool_call_completed'
    || data?.type === 'tool_call_failed'
}

function isCliEvent(data) {
  return data?.type === 'cli_event' && data?.cli_event
}

function normalizeToolCallEvent(data) {
  const call = data?.tool_call || {}
  if (!call.id) return null
  const status = call.status || (
    data.type === 'tool_call_started'
      ? 'running'
      : data.type === 'tool_call_failed'
        ? 'failed'
        : 'completed'
  )
  return {
    id: call.id,
    name: call.name,
    status,
    summary: call.summary,
    error: call.error,
    duration_ms: call.duration_ms,
    started_at: call.started_at,
    artifact: call.artifact,
    deployment: call.deployment,
    arguments: call.arguments,
    task_id: call.task_id,
    tool_call_db_id: call.db_id,
  }
}

function normalizeCliEvent(data) {
  const event = data?.cli_event || {}
  if (!event.id) return null
  return Object.fromEntries(Object.entries(event).filter(([, value]) => value !== undefined && value !== null))
}

function taskStatusSteps(status) {
  if (!status) return []
  if (Array.isArray(status)) return status
  return Array.isArray(status.steps) ? status.steps : []
}

function taskStatusHasStep(status, values) {
  const wanted = new Set(values)
  return taskStatusSteps(status).some(step => wanted.has(step?.status))
}

function taskStatusIsProcessing(status) {
  return taskStatusHasStep(status, ['processing', 'running'])
}

function taskStatusIsFailed(status) {
  return taskStatusHasStep(status, ['failed', 'blocked'])
}

function messageLooksLive(message) {
  return Boolean(message?.streaming || taskStatusIsProcessing(message?.taskStatus))
}

function sessionStatusForAssistantMessage(message) {
  if (message?.streaming || taskStatusIsProcessing(message?.taskStatus)) return 'processing'
  if (taskStatusIsFailed(message?.taskStatus)) return 'failed'
  return 'success'
}

function mergeFetchedMessage(existing, fetched) {
  if (!existing) return fetched
  if (!fetched) return existing
  if (messageLooksLive(existing) && !messageLooksLive(fetched)) return fetched
  return {
    ...existing,
    pinned: fetched.pinned,
    pinnedAt: fetched.pinnedAt,
  }
}

function mergeToolCallMeta(message, toolCall) {
  if (!message || !toolCall) return message
  const meta = { ...(message.meta || {}), kind: message.meta?.kind || 'agent_message' }
  const calls = Array.isArray(meta.tool_calls) ? [...meta.tool_calls] : []
  const index = calls.findIndex(item => item.id === toolCall.id)
  if (index >= 0) {
    calls[index] = { ...calls[index], ...Object.fromEntries(Object.entries(toolCall).filter(([, value]) => value !== undefined && value !== null)) }
  } else {
    calls.push(Object.fromEntries(Object.entries(toolCall).filter(([, value]) => value !== undefined && value !== null)))
  }
  return { ...message, meta: { ...meta, tool_calls: calls } }
}

function mergeCliEventMeta(message, cliEvent) {
  if (!message || !cliEvent) return message
  const meta = { ...(message.meta || {}), kind: message.meta?.kind || 'agent_message' }
  const events = Array.isArray(meta.cli_events) ? [...meta.cli_events] : []
  const index = events.findIndex(item => item.id === cliEvent.id)
  if (index >= 0) {
    events[index] = { ...events[index], ...cliEvent }
  } else {
    events.push(cliEvent)
  }
  return { ...message, meta: { ...meta, cli_events: events.slice(-80) } }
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
    unread: Number(session.unread || 0),
    messages: [],
  }
}

export default function App() {
  const [agents, setAgents] = useState([])
  const [sessions, setSessions] = useState([])
  const [activeSessionId, setActiveSessionId] = useState(null)
  const [activeAgentId, setActiveAgentId] = useState(null)
  // Per-session message cache so background sessions keep streaming while the
  // user is viewing another panel. Each entry is the rendered message list.
  const [messagesBySession, setMessagesBySession] = useState({})
  // Sessions whose history is currently being fetched, so we don't refetch.
  const fetchedRef = useRef(new Set())
  const [drawerArtifact, setDrawerArtifact] = useState(null)
  const [drawerInitialTab, setDrawerInitialTab] = useState('preview')
  const [settingsPanelRequest, setSettingsPanelRequest] = useState(null)
  // Jump-to-message request from the settings pinned-message manager; carries
  // a unique id so ChatPanel can react once per click even for the same target.
  const [messageJumpRequest, setMessageJumpRequest] = useState(null)
  const [expandedAgentId, setExpandedAgentId] = useState('bugwe')
  const [dashboardByAgent, setDashboardByAgent] = useState({})
  const [dashboardLoading, setDashboardLoading] = useState(false)
  const [dashboardError, setDashboardError] = useState('')
  const activeSessionIdRef = useRef(null)
  const unreadMessageIdsRef = useRef(new Set())

  const messages = activeSessionId ? messagesBySession[activeSessionId] || [] : []

  const contactAgents = useMemo(
    () => agents.filter(agent => agent.name !== 'Orchestrator'),
    [agents],
  )

  useEffect(() => {
    activeSessionIdRef.current = activeSessionId
  }, [activeSessionId])

  useEffect(() => {
    let cancelled = false

    async function loadInitialData() {
      try {
        const [agentData, sessionData] = await Promise.all([
          fetchAgents(),
          fetchSessions(),
        ])
        if (cancelled) return

        const normalizedAgents = agentData.map(normalizeAgent)
        const normalizedSessions = sessionData.map(normalizeSession)
        const initialSessions = normalizedSessions.length
          ? normalizedSessions.map(session =>
              session.id === normalizedSessions[0].id ? { ...session, unread: 0 } : session,
            )
          : normalizedSessions

        setAgents(normalizedAgents)
        setSessions(initialSessions)

        if (normalizedSessions.length > 0) {
          const first = normalizedSessions[0]
          activeSessionIdRef.current = first.id
          setActiveSessionId(first.id)
          setActiveAgentId(null)
          setExpandedAgentId(first.parent_agent_id)
        } else if (normalizedAgents.length > 0) {
          const firstAgent = normalizedAgents.find(agent => agent.name !== 'Orchestrator') || normalizedAgents[0]
          activeSessionIdRef.current = null
          setActiveAgentId(firstAgent.id)
          setExpandedAgentId(firstAgent.id)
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

  // Lazy-load message history for any session the user opens. Cached entries
  // are not refetched so the streaming state is preserved across view switches.
  //
  // Deps deliberately exclude `messagesBySession`: when a WS broadcast arrives
  // mid-fetch the cache mutates, which would otherwise trigger this effect's
  // cleanup → flip `cancelled` to true → silently drop the fetched history.
  // The `fetchedRef` guard is the only thing protecting against duplicate
  // fetches; the merge below covers the opposite race (WS lands before fetch
  // resolves) so the user message never gets clobbered by a stale snapshot.
  useEffect(() => {
    if (!activeSessionId) return
    if (fetchedRef.current.has(activeSessionId)) return

    fetchedRef.current.add(activeSessionId)
    let cancelled = false
    fetchMessages(activeSessionId)
      .then(data => {
        if (cancelled) return
        const fetched = data.map(normalizeMessage)
        setMessagesBySession(prev => {
          const existing = prev[activeSessionId] || []
          if (!existing.length) {
            return { ...prev, [activeSessionId]: fetched }
          }
          // Merge: keep live WS chunks, but let a finished server snapshot
          // replace an older streaming copy after reconnects or view switches.
          const fetchedById = new Map(fetched.map(m => [m.id, m]))
          const existingIds = new Set(existing.map(m => m.id))
          const merged = existing.map(message => mergeFetchedMessage(message, fetchedById.get(message.id)))
          for (const m of fetched) {
            if (!existingIds.has(m.id)) merged.push(m)
          }
          merged.sort((a, b) => (a.id || 0) - (b.id || 0))
          return { ...prev, [activeSessionId]: merged }
        })
      })
      .catch(err => {
        fetchedRef.current.delete(activeSessionId)
        console.error('Failed to load messages:', err)
      })

    return () => {
      cancelled = true
    }
  }, [activeSessionId])

  const activeAgent = useMemo(
    () => contactAgents.find(agent => agent.id === activeAgentId) || null,
    [activeAgentId, contactAgents],
  )

  const loadAgentDashboard = useCallback(async (agent) => {
    if (!agent) return
    setDashboardLoading(true)
    setDashboardError('')
    try {
      const data = await fetchAgentDashboard(agent.name)
      setDashboardByAgent(prev => ({ ...prev, [agent.id]: data }))
    } catch (err) {
      console.error('Failed to load agent dashboard:', err)
      setDashboardError(err.message || '加载联系人看板失败')
    } finally {
      setDashboardLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!activeAgent) return
    loadAgentDashboard(activeAgent)
  }, [activeAgent, loadAgentDashboard])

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
    // Errors carry session_id when the dispatcher fails; show on that session.
    if (data.type === 'error') {
      console.error('[WS Error]', data.message, data.detail || data.errors || '')
      const targetId = typeof data.session_id === 'number' ? data.session_id : null
      if (targetId !== null) updateSessionStatus(targetId, 'failed')
      return
    }

    if (data.type === 'message_deleted') {
      const sessionId = data.session_id
      if (typeof sessionId !== 'number') return
      setMessagesBySession(prev => {
        const list = prev[sessionId] || []
        return { ...prev, [sessionId]: list.filter(message => message.id !== data.id) }
      })
      return
    }

    if (data.type === 'regenerate_started') {
      const sessionId = data.session_id
      if (typeof sessionId === 'number') updateSessionStatus(sessionId, 'processing')
      return
    }

    if (data.type === 'generation_cancelled') {
      const sessionId = data.session_id
      if (typeof sessionId === 'number') {
        updateSessionStatus(sessionId, 'idle')
        setMessagesBySession(prev => {
          const list = prev[sessionId] || []
          return {
            ...prev,
            [sessionId]: list.map(message =>
              message.streaming
                ? { ...message, streaming: false, taskStatus: null }
                : message,
            ),
          }
        })
      }
      return
    }

    const sessionId = data.session_id
    if (typeof sessionId !== 'number') return

    if (isToolCallEvent(data)) {
      const messageId = data.tool_call?.message_id
      const toolCall = normalizeToolCallEvent(data)
      if (messageId == null || !toolCall) return
      setMessagesBySession(prev => {
        const list = prev[sessionId] || []
        const next = list.map(message =>
          message.id === messageId ? mergeToolCallMeta(message, toolCall) : message,
        )
        return { ...prev, [sessionId]: next }
      })
      updateSessionStatus(sessionId, 'processing')
      return
    }

    if (isCliEvent(data)) {
      const messageId = data.message_id
      const cliEvent = normalizeCliEvent(data)
      if (messageId == null || !cliEvent) return
      setMessagesBySession(prev => {
        const list = prev[sessionId] || []
        const next = list.map(message =>
          message.id === messageId ? mergeCliEventMeta(message, cliEvent) : message,
        )
        return { ...prev, [sessionId]: next }
      })
      updateSessionStatus(sessionId, 'processing')
      return
    }

    if (data.id === null || data.id === undefined) return

    const normalized = normalizeMessage(data)

    setMessagesBySession(prev => {
      const list = (prev[sessionId] || []).filter(message => message.id !== null && message.id !== undefined)
      const idx = list.findIndex(message => message.id === normalized.id)
      let next
      if (idx >= 0) {
        next = [...list]
        next[idx] = normalized
      } else {
        next = [...list, normalized]
      }
      return { ...prev, [sessionId]: next }
    })

    if (!data.is_user) {
      updateSessionStatus(sessionId, sessionStatusForAssistantMessage(normalized))
    }

    if (data.content) {
      const unreadKey = normalized.id === null || normalized.id === undefined ? null : `${sessionId}:${normalized.id}`
      const isActiveSession = sessionId === activeSessionIdRef.current
      const shouldIncrementUnread = Boolean(
        unreadKey &&
        !data.is_user &&
        !isActiveSession &&
        !unreadMessageIdsRef.current.has(unreadKey),
      )
      if (shouldIncrementUnread) {
        unreadMessageIdsRef.current.add(unreadKey)
      }

      setSessions(prev =>
        prev.map(session =>
          session.id === sessionId
            ? {
                ...session,
                preview: data.content.slice(0, 160),
                status: 'active',
                archived_at: null,
                unread: shouldIncrementUnread
                  ? Number(session.unread || 0) + 1
                  : (isActiveSession ? 0 : Number(session.unread || 0)),
              }
            : session,
        ),
      )
    }
  }, [updateSessionStatus])

  // Subscribe to every known session so background tasks keep streaming even
  // when the user has switched panels. The hook reconciles diffs against the
  // backend and re-subscribes after reconnects.
  const subscribedSessionIds = useMemo(() => sessions.map(s => s.id), [sessions])
  const { send: wsSend, connected, reconnect: reconnectWs, status: wsStatus } = useWebSocket(subscribedSessionIds, handleWsMessage)

  const activeSession = useMemo(() => {
    const session = sessions.find(item => item.id === activeSessionId)
    return session && !activeAgentId ? { ...session, messages } : null
  }, [activeAgentId, activeSessionId, messages, sessions])

  const handleSelectSession = (id) => {
    const session = sessions.find(item => item.id === id)
    activeSessionIdRef.current = id
    setActiveSessionId(id)
    setActiveAgentId(null)
    setDrawerArtifact(null)
    setSessions(prev =>
      prev.map(item =>
        item.id === id ? { ...item, unread: 0 } : item,
      ),
    )
    if (session) setExpandedAgentId(session.parent_agent_id)
  }

  const handleSelectAgent = (agentId) => {
    activeSessionIdRef.current = null
    setActiveAgentId(agentId)
    setActiveSessionId(null)
    setExpandedAgentId(agentId)
    setDrawerArtifact(null)
  }

  const handleToggleAgent = (agentId) => {
    setExpandedAgentId(prev => (prev === agentId ? null : agentId))
  }

  const seedEmptyMessages = (sessionId) => {
    fetchedRef.current.add(sessionId)
    setMessagesBySession(prev => ({ ...prev, [sessionId]: [] }))
  }

  const handleStartChat = async (agentId) => {
    const agentName = agentNameForId(agentId, agents)
    try {
      const created = await createSession(`与 ${agentName} 的对话`, 'single', [agentName])
      const normalized = normalizeSession(created)
      setSessions(prev => [normalized, ...prev])
      setExpandedAgentId(normalized.parent_agent_id)
      activeSessionIdRef.current = normalized.id
      setActiveSessionId(normalized.id)
      setActiveAgentId(null)
      seedEmptyMessages(normalized.id)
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
      activeSessionIdRef.current = normalized.id
      setActiveSessionId(normalized.id)
      setActiveAgentId(null)
      seedEmptyMessages(normalized.id)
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
      activeSessionIdRef.current = normalized.id
      setActiveSessionId(normalized.id)
      setActiveAgentId(null)
      seedEmptyMessages(normalized.id)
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
      activeSessionIdRef.current = null
      setActiveAgentId(normalized.id)
      setActiveSessionId(null)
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
      setActiveAgentId(current => (current === previous.id ? normalized.id : current))
    }
    return normalized
  }

  const handleDeleteAgent = async (agentName) => {
    const agent = agents.find(item => item.name === agentName)
    if (!agent) return
    await deleteAgent(agentName)
    setAgents(prev => prev.filter(item => item.name !== agentName))
    setDashboardByAgent(prev => {
      const { [agent.id]: _removed, ...rest } = prev
      return rest
    })
    if (activeAgentId === agent.id) {
      const replacement = contactAgents.find(item => item.id !== agent.id) || null
      activeSessionIdRef.current = null
      setActiveAgentId(replacement?.id || null)
      setExpandedAgentId(replacement?.id || 'bugwe')
    }
  }

  const handleRenameSession = async (sessionId, currentTitle = '', nextTitle = null) => {
    const current = sessions.find(session => session.id === sessionId)
    const currentName = currentTitle || current?.title || current?.name || ''
    const title = nextTitle === null ? window.prompt('重命名任务', currentName) : nextTitle
    if (title === null) return null
    const trimmed = title.trim()
    if (!trimmed || trimmed === currentName) return current || null

    try {
      const updated = await updateSession(sessionId, { name: trimmed })
      const normalized = normalizeSession(updated)
      setSessions(prev =>
        prev.map(session =>
          session.id === sessionId
            ? { ...session, ...normalized, task_status: session.task_status, unread: Number(session.unread || 0) }
            : session,
        ),
      )
      return normalized
    } catch (err) {
      console.error('Failed to rename session:', err)
      throw err
    }
  }

  const handleRenameSessionTo = async (sessionId, title) => {
    return handleRenameSession(sessionId, '', title)
  }

  const handleUpdateGroupMembers = async (sessionId, memberNames) => {
    const uniqueMemberNames = [...new Set(memberNames.filter(Boolean))]
    const updated = await updateSession(sessionId, {
      agents: ['Orchestrator', ...uniqueMemberNames.filter(name => name !== 'Orchestrator')],
    })
    const normalized = normalizeSession(updated)
    setSessions(prev =>
      prev.map(session =>
        session.id === sessionId
          ? { ...session, ...normalized, task_status: session.task_status, unread: Number(session.unread || 0) }
          : session,
      ),
    )
    return normalized
  }

  const handleArchiveSession = async (sessionId) => {
    try {
      const updated = await updateSession(sessionId, { status: 'archived' })
      const normalized = normalizeSession(updated)
      setSessions(prev =>
        prev.map(session =>
          session.id === sessionId
            ? { ...session, ...normalized, task_status: 'success', unread: Number(session.unread || 0) }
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
            ? { ...session, ...normalized, task_status: 'idle', unread: Number(session.unread || 0) }
            : session,
        ),
      )
    } catch (err) {
      console.error('Failed to restore session:', err)
    }
  }

  const handleDeleteSession = async (sessionId) => {
    const removed = sessions.find(session => session.id === sessionId)
    try {
      await deleteSession(sessionId)
      const next = sessions.filter(session => session.id !== sessionId)
      setSessions(next)
      setMessagesBySession(prev => {
        if (!prev[sessionId]) return prev
        const { [sessionId]: _removed, ...rest } = prev
        return rest
      })
      fetchedRef.current.delete(sessionId)
      if (activeSessionId === sessionId) {
        const replacement = next[0] || null
        activeSessionIdRef.current = replacement?.id || null
        setActiveSessionId(replacement?.id || null)
        setActiveAgentId(replacement ? null : removed?.parent_agent_id || activeAgentId)
        setExpandedAgentId(replacement?.parent_agent_id || removed?.parent_agent_id || activeAgentId || 'bugwe')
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
          session.id === sessionId
            ? { ...session, ...normalized, task_status: session.task_status, unread: Number(session.unread || 0) }
            : session,
        ),
      )
    } catch (err) {
      console.error('Failed to update pinned session:', err)
    }
  }

  // The WS dispatch is fire-and-forget. Users can queue multiple prompts on
  // the active session without waiting for the previous one to finish, and
  // they can keep firing tasks on other sessions in parallel via the sidebar.
  const handleSend = (text, targetSessionId, attachments, options = {}) => {
    const sessionId = targetSessionId || activeSessionId
    if (!sessionId) return

    const payload = {
      session_id: sessionId,
      content: text || '',
    }
    if (attachments && attachments.length > 0) {
      payload.attachments = attachments
    }
    if (options.replyToMessageId) {
      payload.reply_to_message_id = options.replyToMessageId
    }
    const result = wsSend(payload)
    const sent = result === true || result?.ok === true

    if (sent) {
      updateSessionStatus(sessionId, 'processing')
      setSessions(prev =>
        prev.map(session =>
          session.id === sessionId ? { ...session, unread: 0 } : session,
        ),
      )
    }

    return result
  }

  const handleEditMessage = (messageId, text, targetSessionId = null) => {
    const sessionId = targetSessionId || activeSessionId
    if (!sessionId || !messageId) return { ok: false, message: '没有可编辑的消息' }

    const result = wsSend({
      type: 'edit_message',
      session_id: sessionId,
      message_id: messageId,
      content: text || '',
    })
    const sent = result === true || result?.ok === true
    if (sent) {
      updateSessionStatus(sessionId, 'processing')
      setSessions(prev =>
        prev.map(session =>
          session.id === sessionId ? { ...session, unread: 0 } : session,
        ),
      )
    }
    return result
  }

  const handleResendMessage = (messageId, targetSessionId = null) => {
    const sessionId = targetSessionId || activeSessionId
    if (!sessionId || !messageId) return { ok: false, message: '没有可重新发送的消息' }

    const result = wsSend({
      type: 'resend_message',
      session_id: sessionId,
      message_id: messageId,
    })
    const sent = result === true || result?.ok === true
    if (sent) {
      updateSessionStatus(sessionId, 'processing')
      setSessions(prev =>
        prev.map(session =>
          session.id === sessionId ? { ...session, unread: 0 } : session,
        ),
      )
    }
    return result
  }

  const handleCancelGeneration = (targetSessionId = null) => {
    const sessionId = targetSessionId || activeSessionId
    if (!sessionId) return { ok: false, message: '没有正在处理的会话' }
    const result = wsSend({ type: 'cancel', session_id: sessionId })
    const sent = result === true || result?.ok === true
    if (sent) updateSessionStatus(sessionId, 'idle')
    return result
  }

  // Stash per-diff-message apply results so a re-opened drawer still shows
  // conflict markers from the last attempt.
  const [patchResults, setPatchResults] = useState({})
  const [patchPending, setPatchPending] = useState(false)
  const [patchError, setPatchError] = useState(null)

  const handleOpenArtifact = (artifact) => {
    setPatchError(null)
    setDrawerInitialTab(artifactLooksHtml(artifact) || artifactIsBinaryAttachment(artifact) ? 'preview' : 'editor')
    setDrawerArtifact(artifact)
  }

  const handleOpenTools = () => {
    setDrawerArtifact(null)
    setSettingsPanelRequest({ id: Date.now(), section: 'tools' })
  }

  const handleApplyPatch = async (diffArtifact) => {
    const messageId = diffArtifact?.messageId
    if (!messageId) return

    // Find which session owns this diff message, then pick the base artifact
    // from that session's history.
    let owningSessionId = null
    let sessionMessages = []
    for (const [sessionIdKey, list] of Object.entries(messagesBySession)) {
      if (list.find(m => m.id === messageId)) {
        owningSessionId = Number(sessionIdKey)
        sessionMessages = list
        break
      }
    }
    if (owningSessionId === null) return

    const targetFilename = extractDiffTargetFilename(diffArtifact.code || diffArtifact.content || '')
    const base = findApplyBase(sessionMessages, messageId, targetFilename)

    setPatchPending(true)
    setPatchError(null)
    try {
      const payload = base
        ? {
            base_message_id: base.messageId,
            base_artifact_id: base.artifact.id,
            target_filename: targetFilename || base.artifact.filename || '',
          }
        : { target_filename: targetFilename || '' }
      const result = await applyPatch(messageId, payload)

      setPatchResults(prev => ({ ...prev, [messageId]: result }))

      if (result.status === 'applied' && result.patchedMessage) {
        // Append the newly inserted patched-artifact message to the cache so
        // the user sees it immediately without waiting for a WS round-trip.
        const normalized = normalizeMessage(result.patchedMessage)
        setMessagesBySession(prev => {
          const list = prev[owningSessionId] || []
          if (list.find(m => m.id === normalized.id)) return prev
          return { ...prev, [owningSessionId]: [...list, normalized] }
        })
        // Switch the drawer to show the freshly patched artifact.
        if (normalized.artifact) {
          const patched = iterArtifactItems(normalized.artifact)[0]
          if (patched) {
            setDrawerInitialTab(artifactLooksHtml(patched) || artifactIsBinaryAttachment(patched) ? 'preview' : 'editor')
            setDrawerArtifact({ ...patched, messageId: normalized.id })
          }
        }
      } else if (result.status === 'no_base') {
        setPatchError(result.message || '未找到可应用的基础文件')
      } else if (result.status === 'conflict' || result.status === 'partial') {
        const failed = (result.failedHunks || []).length
        const ok = (result.successfulHunks || []).length
        setPatchError(`应用失败：${failed} 个 hunk 冲突${ok ? `，${ok} 个已成功` : ''}`)
      }
    } catch (err) {
      console.error('apply patch failed:', err)
      setPatchError(err.message || '应用 patch 失败')
    } finally {
      setPatchPending(false)
    }
  }

  const handleOpenPreview = (deployment) => {
    const artifact = findArtifactForDeployment(messages, deployment)
    if (artifact) {
      setDrawerInitialTab('preview')
      setDrawerArtifact({ ...artifact, title: deployment.artifactTitle || artifact.title || `预览 - ${deployment.url}` })
    }
  }

  const updateCachedMessage = (sessionId, normalizedMessage) => {
    setMessagesBySession(prev => {
      const list = prev[sessionId] || []
      const idx = list.findIndex(message => message.id === normalizedMessage.id)
      const next = idx >= 0 ? [...list] : [...list, normalizedMessage]
      if (idx >= 0) next[idx] = normalizedMessage
      return { ...prev, [sessionId]: next }
    })
  }

  const handleTogglePinMessage = async (message) => {
    if (!activeSessionId || !message?.id) return
    try {
      const saved = await updateMessage(message.id, { pinned: !message.pinned })
      updateCachedMessage(activeSessionId, normalizeMessage(saved))
    } catch (err) {
      console.error('Failed to update pinned message:', err)
    }
  }

  const handleJumpToPinnedMessage = (sessionId, messageId) => {
    if (!sessionId || !messageId) return
    const cached = messagesBySession[sessionId] || []
    if (!cached.some(message => message.id === messageId)) {
      fetchedRef.current.delete(sessionId)
    }
    handleSelectSession(sessionId)
    setMessageJumpRequest({ sessionId, messageId, id: Date.now() })
  }

  const handleRegenerateMessage = async (message) => {
    if (!activeSessionId || !message?.id) return
    try {
      updateSessionStatus(activeSessionId, 'processing')
      await regenerateMessage(activeSessionId, message.id)
    } catch (err) {
      console.error('Failed to regenerate message:', err)
      updateSessionStatus(activeSessionId, 'failed')
    }
  }

  const handleSearchMessages = async (sessionId, query, options = {}) => {
    const data = await fetchMessages(sessionId, { query, pinned: options.pinned })
    return data.map(normalizeMessage)
  }

  const handleUpdateArtifact = async (updated) => {
    setDrawerArtifact(updated)
    if (!updated?.messageId) return

    // Find which session this message lives in; usually the active one, but
    // the drawer may outlive a session switch.
    let owningSessionId = null
    let current = null
    for (const [sessionIdKey, list] of Object.entries(messagesBySession)) {
      const hit = list.find(message => message.id === updated.messageId)
      if (hit) {
        owningSessionId = Number(sessionIdKey)
        current = hit
        break
      }
    }
    if (owningSessionId === null) return

    const nextArtifact = replaceArtifactItem(current?.artifact, updated)
    try {
      const saved = await updateMessageArtifact(updated.messageId, nextArtifact)
      const normalized = normalizeMessage(saved)

      setMessagesBySession(prev => {
        const list = prev[owningSessionId]
        if (!list) return prev
        return {
          ...prev,
          [owningSessionId]: list.map(message =>
            message.id === normalized.id ? normalized : message,
          ),
        }
      })

      const refreshedArtifact = normalized.artifact?.type === 'collection'
        ? normalized.artifact.items.find(item => sameArtifactItem(item, updated))
        : normalized.artifact
      if (refreshedArtifact) {
        setDrawerInitialTab(artifactLooksHtml(refreshedArtifact) || artifactIsBinaryAttachment(refreshedArtifact) ? 'preview' : 'editor')
        setDrawerArtifact(refreshedArtifact)
      }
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
          activeAgentId={activeAgentId}
          expandedAgentId={expandedAgentId}
        onToggleAgent={handleToggleAgent}
        onSelectAgent={handleSelectAgent}
        onSelectSession={handleSelectSession}
        onCreateTask={handleCreateTask}
        onStartChat={handleStartChat}
        onCreateGroup={handleCreateGroup}
        onAddAgent={handleAddAgent}
        onTestAgentConnection={handleTestAgentConnection}
        onRenameSession={handleRenameSession}
        onArchiveSession={handleArchiveSession}
        onRestoreSession={handleRestoreSession}
        onTogglePinSession={handleTogglePinSession}
        onDeleteSession={handleDeleteSession}
        onJumpToMessage={handleJumpToPinnedMessage}
        settingsPanelRequest={settingsPanelRequest}
      />
      {activeAgent ? (
        <AgentDashboard
          agent={activeAgent}
          stats={dashboardByAgent[activeAgent.id]}
          loading={dashboardLoading}
          error={dashboardError}
          sessions={sessions}
          onRefresh={() => loadAgentDashboard(activeAgent)}
          onSelectSession={handleSelectSession}
          onCreateTask={handleCreateTask}
          onUpdateAgent={handleUpdateAgent}
          onDeleteAgent={handleDeleteAgent}
          onRenameSession={handleRenameSession}
          onArchiveSession={handleArchiveSession}
          onRestoreSession={handleRestoreSession}
          onTogglePinSession={handleTogglePinSession}
          onDeleteSession={handleDeleteSession}
          onTestConnection={handleTestSavedAgentConnection}
          connected={connected}
          wsStatus={wsStatus}
        />
      ) : (
        <ChatPanel
          session={activeSession}
          agents={contactAgents}
          onSend={handleSend}
          onOpenArtifact={handleOpenArtifact}
          onOpenPreview={handleOpenPreview}
          connected={connected}
          wsStatus={wsStatus}
          onReconnect={reconnectWs}
          onRenameSession={handleRenameSessionTo}
          onUpdateGroupMembers={handleUpdateGroupMembers}
          onTogglePinMessage={handleTogglePinMessage}
          onRegenerateMessage={handleRegenerateMessage}
          onEditMessage={handleEditMessage}
          onResendMessage={handleResendMessage}
          onCancelGeneration={handleCancelGeneration}
          onSearchMessages={handleSearchMessages}
          onJumpToSourceMessage={handleJumpToPinnedMessage}
          onOpenTools={handleOpenTools}
          jumpRequest={messageJumpRequest}
        />
      )}
      <ArtifactDrawer
        artifact={drawerArtifact}
        initialTab={drawerInitialTab}
        onClose={() => setDrawerArtifact(null)}
        onUpdate={handleUpdateArtifact}
        applyContext={buildApplyContext(drawerArtifact, messagesBySession, patchResults, patchPending, patchError, handleApplyPatch)}
      />
    </div>
  )
}

function buildApplyContext(drawerArtifact, messagesBySession, patchResults, pending, error, onApply) {
  if (!drawerArtifact || drawerArtifact.type !== 'diff') return null
  const messageId = drawerArtifact.messageId
  if (!messageId) return null

  let sessionMessages = []
  for (const list of Object.values(messagesBySession)) {
    if (list.find(m => m.id === messageId)) {
      sessionMessages = list
      break
    }
  }

  const targetFilename = extractDiffTargetFilename(drawerArtifact.code || drawerArtifact.content || '')
  const base = findApplyBase(sessionMessages, messageId, targetFilename)
  const last = patchResults[messageId]

  return {
    canApply: Boolean(base) && !pending,
    hint: targetFilename || base?.artifact?.filename || '',
    failedHunks: last?.failedHunks?.map(h => ({ file: h.file, header: h.header, reason: h.reason })) || null,
    pending,
    error,
    rejText: last?.rejText || '',
    status: last?.status || null,
    onApply: () => onApply(drawerArtifact),
  }
}
