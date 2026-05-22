import { useState } from 'react'
import SessionList from './components/SessionList'
import ChatPanel from './components/ChatPanel'
import ArtifactDrawer from './artifacts/ArtifactDrawer'

// ─── Mock Data ────────────────────────────────────────────────────────────────

const MOCK_SESSIONS = [
  {
    id: 'session-1',
    title: '落地页开发协作',
    type: 'group',
    preview: 'Orchestrator: 任务已拆解完成...',
    unread: 2,
    agents: ['🧠', '🤖', '🎨'],
  },
  {
    id: 'session-2',
    title: 'Claude Code 单聊',
    type: 'single',
    preview: '已为您生成 React 组件代码',
    unread: 0,
    agents: ['🤖'],
  },
  {
    id: 'session-3',
    title: 'Codex 代码审查',
    type: 'single',
    preview: '发现 3 处潜在优化点',
    unread: 1,
    agents: ['🦅'],
  },
]

const SAMPLE_HTML = `<!DOCTYPE html>
<html>
<head>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: system-ui, sans-serif; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; display: flex; align-items: center; justify-content: center; }
  .card { background: white; border-radius: 20px; padding: 48px; max-width: 420px; text-align: center; box-shadow: 0 25px 60px rgba(0,0,0,.15); }
  h1 { font-size: 28px; background: linear-gradient(135deg, #667eea, #764ba2); -webkit-background-clip: text; -webkit-text-fill-color: transparent; margin-bottom: 12px; }
  p { color: #666; font-size: 15px; line-height: 1.6; margin-bottom: 24px; }
  .btn { display: inline-block; padding: 12px 32px; background: linear-gradient(135deg, #667eea, #764ba2); color: white; border: none; border-radius: 12px; font-size: 15px; font-weight: 600; cursor: pointer; transition: transform .2s, box-shadow .2s; }
  .btn:hover { transform: translateY(-2px); box-shadow: 0 8px 24px rgba(102,126,234,.4); }
</style>
</head>
<body>
  <div class="card">
    <h1>AgentHub</h1>
    <p>多 Agent 智能协作平台，让 AI 团队为您高效完成复杂任务。</p>
    <button class="btn" onclick="alert('Hello from AgentHub!')">立即体验</button>
  </div>
</body>
</html>`

const MOCK_MESSAGES = {
  'session-1': [
    {
      id: 'm1',
      sender: 'User',
      avatar: '👤',
      content: '帮我做一个 AgentHub 产品落地页，要有渐变背景、卡片式布局和 CTA 按钮。',
      isUser: true,
    },
    {
      id: 'm2',
      sender: 'Orchestrator',
      avatar: '🧠',
      content: '收到！我来协调团队完成这个落地页。让我先拆解一下任务：',
      isUser: false,
      taskStatus: [
        { name: '拆解用户需求', status: 'success' },
        { name: 'Claude Code 生成页面代码', status: 'success' },
        { name: 'Codex 审查代码质量', status: 'success' },
        { name: '部署到预览环境', status: 'success' },
      ],
    },
    {
      id: 'm3',
      sender: 'Claude Code',
      avatar: '🤖',
      content: '落地页代码已生成完毕！包含渐变背景、居中卡片和交互按钮，请查看下方产物卡片：',
      isUser: false,
      artifact: {
        type: 'code',
        title: 'landing-page.html',
        code: SAMPLE_HTML,
      },
    },
    {
      id: 'm4',
      sender: 'Codex',
      avatar: '🦅',
      content: '我审查了 Claude Code 的产出，代码结构清晰，样式使用了 CSS 渐变和现代布局，没有发现明显问题。建议后续可以补充响应式断点适配移动端。',
      isUser: false,
    },
    {
      id: 'm5',
      sender: 'Orchestrator',
      avatar: '🧠',
      content: '所有步骤完成！落地页已部署到预览环境，点击下方卡片即可查看效果：',
      isUser: false,
      deployment: {
        url: 'https://preview.agenthub.dev/landing-page',
        status: 'online',
      },
    },
  ],
  'session-2': [
    {
      id: 's2m1',
      sender: 'User',
      avatar: '👤',
      content: '写一个 React 的 useDebounce Hook',
      isUser: true,
    },
    {
      id: 's2m2',
      sender: 'Claude Code',
      avatar: '🤖',
      content: '好的，这是一个通用的 useDebounce 自定义 Hook，支持值防抖和回调防抖两种模式：',
      isUser: false,
      artifact: {
        type: 'code',
        title: 'useDebounce.js',
        code: `import { useState, useEffect, useRef, useCallback } from 'react'

/**
 * useDebounce - 值防抖 Hook
 * @param {any} value - 需要防抖的值
 * @param {number} delay - 延迟时间(ms)
 */
export function useDebounce(value, delay = 300) {
  const [debouncedValue, setDebouncedValue] = useState(value)

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedValue(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])

  return debouncedValue
}

/**
 * useDebouncedCallback - 回调防抖 Hook
 * @param {Function} callback - 回调函数
 * @param {number} delay - 延迟时间(ms)
 */
export function useDebouncedCallback(callback, delay = 300) {
  const timerRef = useRef(null)

  return useCallback((...args) => {
    if (timerRef.current) clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => callback(...args), delay)
  }, [callback, delay])
}`,
      },
    },
  ],
  'session-3': [
    {
      id: 's3m1',
      sender: 'User',
      avatar: '👤',
      content: '帮我看看这段代码有什么问题',
      isUser: true,
    },
    {
      id: 's3m2',
      sender: 'Codex',
      avatar: '🦅',
      content: '我对代码进行了全面审查，发现以下 3 处需要优化的地方：',
      isUser: false,
      artifact: {
        type: 'diff',
        title: 'code-review.diff',
        code: `--- a/src/api.js
+++ b/src/api.js
@@ -12,7 +12,7 @@
 async function fetchData(url) {
-  const res = await fetch(url)
-  return res.json()
+  const res = await fetch(url)
+  if (!res.ok) throw new Error(\`HTTP \${res.status}\`)
+  return res.json()
 }

@@ -28,4 +28,6 @@
-  let cache = {}
+  const cache = new Map()
+  const MAX_SIZE = 100

   function get(key) {
-    return cache[key]
+    if (!cache.has(key)) return null
+    return cache.get(key)
   }`,
      },
    },
  ],
}

// ─── App Component ────────────────────────────────────────────────────────────

export default function App() {
  const [sessions, setSessions] = useState(MOCK_SESSIONS)
  const [activeSessionId, setActiveSessionId] = useState('session-1')
  const [messages, setMessages] = useState(MOCK_MESSAGES)
  const [drawerArtifact, setDrawerArtifact] = useState(null)

  const activeSession = sessions.find(s => s.id === activeSessionId) || null
  const activeMessages = messages[activeSessionId] || []

  const handleSend = (text) => {
    const newMsg = {
      id: `user-${Date.now()}`,
      sender: 'User',
      avatar: '👤',
      content: text,
      isUser: true,
    }
    setMessages(prev => ({
      ...prev,
      [activeSessionId]: [...(prev[activeSessionId] || []), newMsg],
    }))

    // Simulate Agent reply after a short delay
    setTimeout(() => {
      const reply = {
        id: `agent-${Date.now()}`,
        sender: activeSession?.type === 'group' ? 'Orchestrator' : 'Claude Code',
        avatar: activeSession?.type === 'group' ? '🧠' : '🤖',
        content: `收到您的消息："${text}"。我正在处理中，请稍候...`,
        isUser: false,
      }
      setMessages(prev => ({
        ...prev,
        [activeSessionId]: [...(prev[activeSessionId] || []), reply],
      }))
    }, 800)
  }

  const handleCreateSession = () => {
    const newId = `session-${Date.now()}`
    const newSession = {
      id: newId,
      title: `新对话 ${sessions.length + 1}`,
      type: 'single',
      preview: '开始新的对话...',
      unread: 0,
      agents: ['🤖'],
    }
    setSessions(prev => [newSession, ...prev])
    setMessages(prev => ({ ...prev, [newId]: [] }))
    setActiveSessionId(newId)
  }

  const handleOpenArtifact = (artifact) => {
    setDrawerArtifact(artifact)
  }

  const handleOpenPreview = (deployment) => {
    // When opening a deployment preview, use the landing page HTML as the artifact
    const session1Messages = messages['session-1'] || []
    const codeMsg = session1Messages.find(m => m.artifact?.type === 'code')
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
        onSelect={setActiveSessionId}
        onCreate={handleCreateSession}
      />
      <ChatPanel
        session={activeSession}
        messages={activeMessages}
        onSend={handleSend}
        onOpenArtifact={handleOpenArtifact}
        onOpenPreview={handleOpenPreview}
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
