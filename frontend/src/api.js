const API_BASE = '/api'

export async function fetchSessions() {
  const res = await fetch(`${API_BASE}/sessions`)
  if (!res.ok) throw new Error(`Failed to fetch sessions: ${res.status}`)
  return res.json()
}

export async function createSession(name, type = 'single', agents = null) {
  const body = { name, type }
  if (agents) body.agents = agents
  const res = await fetch(`${API_BASE}/sessions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to create session: ${res.status}`)
  }
  return res.json()
}

export async function fetchMessages(sessionId, options = {}) {
  const params = new URLSearchParams()
  if (options.query) params.set('query', options.query)
  if (options.pinned) params.set('pinned', 'true')
  const suffix = params.toString() ? `?${params.toString()}` : ''
  const res = await fetch(`${API_BASE}/sessions/${sessionId}/messages${suffix}`)
  if (!res.ok) throw new Error(`Failed to fetch messages: ${res.status}`)
  return res.json()
}

export async function updateSession(sessionId, updates) {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to update session: ${res.status}`)
  }
  return res.json()
}

export async function deleteSession(sessionId) {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}`, {
    method: 'DELETE',
  })
  if (!res.ok) throw new Error(`Failed to delete session: ${res.status}`)
}

export async function uploadAttachment(file) {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`${API_BASE}/uploads`, { method: 'POST', body: form })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to upload: ${res.status}`)
  }
  return res.json()
}

export async function fetchTools() {
  const res = await fetch(`${API_BASE}/tools`)
  if (!res.ok) throw new Error(`Failed to fetch tools: ${res.status}`)
  return res.json()
}

export async function applyPatch(messageId, payload = {}) {
  const res = await fetch(`${API_BASE}/messages/${messageId}/apply-patch`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to apply patch: ${res.status}`)
  }
  return res.json()
}

export async function updateMessageArtifact(messageId, artifact) {
  const res = await fetch(`${API_BASE}/messages/${messageId}/artifact`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ artifact }),
  })
  if (!res.ok) throw new Error(`Failed to update message artifact: ${res.status}`)
  return res.json()
}

export async function fetchPinnedMessages(options = {}) {
  const params = new URLSearchParams()
  if (options.sessionId) params.set('session_id', String(options.sessionId))
  if (options.agent) params.set('agent', options.agent)
  const suffix = params.toString() ? `?${params.toString()}` : ''
  const res = await fetch(`${API_BASE}/messages/pinned${suffix}`)
  if (!res.ok) throw new Error(`Failed to fetch pinned messages: ${res.status}`)
  return res.json()
}

export async function updateMessage(messageId, updates) {
  const res = await fetch(`${API_BASE}/messages/${messageId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to update message: ${res.status}`)
  }
  return res.json()
}

export async function regenerateMessage(sessionId, messageId, payload = {}) {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}/messages/${messageId}/regenerate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to regenerate message: ${res.status}`)
  }
  return res.json()
}

export async function fetchAgents() {
  const res = await fetch(`${API_BASE}/agents`)
  if (!res.ok) throw new Error(`Failed to fetch agents: ${res.status}`)
  return res.json()
}

export async function fetchAgentDashboard(agentName) {
  const res = await fetch(`${API_BASE}/agents/${encodeURIComponent(agentName)}/dashboard`)
  if (!res.ok) throw new Error(`Failed to fetch agent dashboard: ${res.status}`)
  return res.json()
}

export async function fetchCliInfo(provider) {
  const res = await fetch(`${API_BASE}/agents/cli-info/${encodeURIComponent(provider)}`)
  if (!res.ok) throw new Error(`Failed to fetch CLI info: ${res.status}`)
  return res.json()
}

export async function fetchRuntimeAgentConfig() {
  const res = await fetch(`${API_BASE}/agents/runtime-config`)
  if (!res.ok) throw new Error(`Failed to fetch runtime agent config: ${res.status}`)
  return res.json()
}

export async function updateRuntimeAgentConfig(updates) {
  const res = await fetch(`${API_BASE}/agents/runtime-config`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  })
  if (!res.ok) throw new Error(`Failed to update runtime agent config: ${res.status}`)
  return res.json()
}

export async function createAgent(agent) {
  const res = await fetch(`${API_BASE}/agents`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(agent),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to create agent: ${res.status}`)
  }
  return res.json()
}

export async function testAgentConnection(agent) {
  const res = await fetch(`${API_BASE}/agents/test`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(agent),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to test agent connection: ${res.status}`)
  }
  return res.json()
}

export async function testSavedAgentConnection(agentName) {
  const res = await fetch(`${API_BASE}/agents/${encodeURIComponent(agentName)}/test`, {
    method: 'POST',
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to test saved agent connection: ${res.status}`)
  }
  return res.json()
}

export async function updateAgent(agentName, updates) {
  const res = await fetch(`${API_BASE}/agents/${encodeURIComponent(agentName)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to update agent: ${res.status}`)
  }
  return res.json()
}

export async function deleteAgent(agentName) {
  const res = await fetch(`${API_BASE}/agents/${encodeURIComponent(agentName)}`, {
    method: 'DELETE',
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `Failed to delete agent: ${res.status}`)
  }
}
