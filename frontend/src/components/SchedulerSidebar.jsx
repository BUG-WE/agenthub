import {
  Ban,
  CheckCircle2,
  ChevronDown,
  Circle,
  ClipboardList,
  GitBranch,
  Github,
  GitFork,
  Laptop,
  Loader2,
  Settings2,
  UploadCloud,
  XCircle,
} from 'lucide-react'
import { useState } from 'react'

const SIDEBAR_WIDTH = 316
const DAG_WIDTH = 256
const SIDEBAR_TOP = 78

function parsePlan(content) {
  if (!content) return null
  try {
    return JSON.parse(content)
  } catch {
    return null
  }
}

function taskStatus(task) {
  return task?.status || task?.result?.status || 'pending'
}

const STATUS = {
  pending: {
    label: '待执行',
    Icon: Circle,
    className: 'text-[#9A938B]',
    dotClassName: 'bg-[#9A938B]',
  },
  running: {
    label: '进行中',
    Icon: Loader2,
    className: 'text-[#C96442]',
    dotClassName: 'bg-[#C96442] animate-pulse',
    rowClassName: 'bg-[#FBF2EF]',
    spin: true,
  },
  ok: {
    label: '完成',
    Icon: CheckCircle2,
    className: 'text-[#4F9D69]',
    dotClassName: 'bg-[#4F9D69]',
  },
  failed: {
    label: '失败',
    Icon: XCircle,
    className: 'text-[#C2554D]',
    dotClassName: 'bg-[#C2554D]',
    rowClassName: 'bg-[#FFF7F6]',
  },
  blocked: {
    label: '受阻',
    Icon: Ban,
    className: 'text-[#C08A2D]',
    dotClassName: 'bg-[#C08A2D]',
    rowClassName: 'bg-[#FFFAF0]',
  },
}

const AGENT_AVATAR_BG = {
  bugwe: '#E8F2EA',
  codex: '#EAEEF6',
  claude: '#F3ECE5',
  qwen: '#E9F0EF',
  orch: '#F6E9E3',
  agent: '#FFFFFF',
}

const AGENT_AVATAR_TEXT = {
  bugwe: '🐛',
  codex: '🎨',
  claude: '🧠',
  qwen: '☁️',
  orch: '🤖',
  agent: '🤖',
}

function agentVisualKey(sender) {
  const value = String(sender || '').toLowerCase()
  if (value.includes('bugwe')) return 'bugwe'
  if (value.includes('codex')) return 'codex'
  if (value.includes('claude')) return 'claude'
  if (value.includes('qwen')) return 'qwen'
  if (value.includes('orchestrator')) return 'orch'
  return 'agent'
}

function ProgressRow({ task }) {
  const status = taskStatus(task)
  const config = STATUS[status] || STATUS.pending
  const Icon = config.Icon
  const visualKey = agentVisualKey(task.assignee)

  return (
    <div
      className={`rounded-[9px] px-2 py-1.5 transition-colors ${
        config.rowClassName || 'hover:bg-[#FAFAF9]'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="line-clamp-1 text-[12px] font-medium leading-4 text-[#1F1D1B]">{task.title}</div>
          <div className="mt-1 flex min-w-0 items-center gap-1.5">
            <span
              className="relative inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-[#ECE9E4] text-[11px]"
              style={{ backgroundColor: AGENT_AVATAR_BG[visualKey] }}
            >
              <span className="leading-none">{AGENT_AVATAR_TEXT[visualKey]}</span>
              <span
                className={`absolute -bottom-px -right-px h-2 w-2 rounded-full border-[1.5px] border-white ${
                  config.dotClassName || STATUS.pending.dotClassName
                }`}
              />
            </span>
            <span className="min-w-0 truncate text-[11px] font-medium text-[#6B6660]">
              {task.assignee || 'Agent'}
            </span>
          </div>
        </div>
        <div className={`mt-0.5 inline-flex shrink-0 items-center gap-1 text-[11px] ${config.className}`}>
          <Icon size={12} className={config.spin ? 'animate-spin' : ''} />
          <span>{config.label}</span>
        </div>
      </div>
    </div>
  )
}

function getTaskKey(task, index) {
  return task?.id || `task-${index}`
}

function dagNodeClass(task) {
  const status = taskStatus(task)
  if (status === 'ok') return { fill: '#f0fdf4', stroke: '#86efac', text: '#166534' }
  if (status === 'failed') return { fill: '#fef2f2', stroke: '#fca5a5', text: '#991b1b' }
  if (status === 'blocked') return { fill: '#fffbeb', stroke: '#fcd34d', text: '#92400e' }
  if (status === 'running') return { fill: '#f8fafc', stroke: '#94a3b8', text: '#334155' }
  return { fill: '#ffffff', stroke: '#cbd5e1', text: '#64748b' }
}

function buildDag(tasks) {
  const nodesByKey = new Map()
  tasks.forEach((task, index) => {
    nodesByKey.set(getTaskKey(task, index), {
      key: getTaskKey(task, index),
      number: index + 1,
      task,
    })
  })

  const visiting = new Set()
  const levels = new Map()
  const resolveLevel = key => {
    if (levels.has(key)) return levels.get(key)
    if (visiting.has(key)) return 0
    const node = nodesByKey.get(key)
    if (!node) return 0
    visiting.add(key)
    const deps = Array.isArray(node.task?.depends_on)
      ? node.task.depends_on.filter(dep => nodesByKey.has(dep))
      : []
    const level = deps.length > 0 ? Math.max(...deps.map(resolveLevel)) + 1 : 0
    visiting.delete(key)
    levels.set(key, level)
    return level
  }

  const nodes = Array.from(nodesByKey.values()).map(node => ({
    ...node,
    level: resolveLevel(node.key),
  }))

  const byLevel = new Map()
  nodes.forEach(node => {
    const bucket = byLevel.get(node.level) || []
    bucket.push(node)
    byLevel.set(node.level, bucket)
  })

  const orderedLevels = [...byLevel.keys()].sort((a, b) => a - b)
  const maxRows = Math.max(1, ...orderedLevels.map(level => byLevel.get(level).length))
  const width = DAG_WIDTH
  const rowGap = 30
  const height = Math.max(54, maxRows * rowGap + 18)
  const xStart = 14
  const xEnd = width - 16
  const levelCount = Math.max(orderedLevels.length, 1)

  const positioned = []
  orderedLevels.forEach((level, levelIndex) => {
    const bucket = byLevel.get(level)
    const x = levelCount === 1 ? width / 2 : xStart + ((xEnd - xStart) * levelIndex) / (levelCount - 1)
    const blockHeight = (bucket.length - 1) * rowGap
    const yStart = height / 2 - blockHeight / 2
    bucket.forEach((node, rowIndex) => {
      positioned.push({
        ...node,
        x,
        y: yStart + rowIndex * rowGap,
      })
    })
  })

  const positionedByKey = new Map(positioned.map(node => [node.key, node]))
  const edges = []
  positioned.forEach(node => {
    const deps = Array.isArray(node.task?.depends_on)
      ? node.task.depends_on.filter(dep => positionedByKey.has(dep))
      : []
    deps.forEach(dep => {
      edges.push({
        from: positionedByKey.get(dep),
        to: node,
      })
    })
  })

  return { nodes: positioned, edges, width, height }
}

function DagGraph({ tasks, onJumpToTask }) {
  if (!tasks.length) return null

  const [selectedKey, setSelectedKey] = useState(null)
  const dag = buildDag(tasks)
  const selectedNode = dag.nodes.find(node => node.key === selectedKey)

  return (
    <section className="mt-3 border-t border-[#ECE9E4] pt-2.5">
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 text-[11px] font-medium text-[#9A938B]">
          <GitFork size={12} className="text-[#9A938B]" />
          DAG
        </h3>
        <span className="text-[10px] text-[#9A938B]">{tasks.length} 个节点</span>
      </div>
      <div className="overflow-hidden rounded-[10px] border border-[#ECE9E4] bg-[#FAFAF9] px-1.5 py-1.5">
        <svg
          className="h-auto w-full"
          viewBox={`0 0 ${dag.width} ${dag.height}`}
          role="img"
          aria-label="任务依赖 DAG"
        >
          <defs>
            <marker id="dag-arrow" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">
              <path d="M 0 1 L 7 4 L 0 7 z" fill="#94a3b8" />
            </marker>
          </defs>
          {dag.edges.map((edge, index) => {
            const midX = (edge.from.x + edge.to.x) / 2
            return (
              <path
                key={`${edge.from.key}-${edge.to.key}-${index}`}
                d={`M ${edge.from.x + 10} ${edge.from.y} C ${midX} ${edge.from.y}, ${midX} ${edge.to.y}, ${edge.to.x - 10} ${edge.to.y}`}
                fill="none"
                markerEnd="url(#dag-arrow)"
                stroke="#94a3b8"
                strokeLinecap="round"
                strokeWidth="1.2"
              />
            )
          })}
          {dag.nodes.map(node => {
            const colors = dagNodeClass(node.task)
            const selected = node.key === selectedKey
            const selectNode = event => {
              setSelectedKey(current => (current === node.key ? null : node.key))
              onJumpToTask?.(node.key)
              event?.currentTarget?.blur?.()
            }
            return (
              <g
                key={node.key}
                className="cursor-pointer outline-none focus:outline-none"
                style={{ outline: 'none' }}
                onMouseDown={event => event.preventDefault()}
                onClick={selectNode}
                onKeyDown={event => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault()
                    selectNode(event)
                  }
                }}
                role="button"
                tabIndex="0"
              >
                {selected && (
                  <rect
                    x={node.x - 13}
                    y={node.y - 13}
                    width="26"
                    height="26"
                    rx="8"
                    fill="none"
                    stroke="#cbd5e1"
                    strokeDasharray="3 3"
                    strokeWidth="1"
                  />
                )}
                <rect
                  x={node.x - 10}
                  y={node.y - 10}
                  width="20"
                  height="20"
                  rx="6"
                  fill={colors.fill}
                  stroke={colors.stroke}
                  strokeWidth="1"
                />
                <text
                  x={node.x}
                  y={node.y + 3}
                  fill={colors.text}
                  fontFamily="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"
                  fontSize="10"
                  fontWeight="600"
                  textAnchor="middle"
                >
                  {node.number}
                </text>
              </g>
            )
          })}
        </svg>
        {selectedNode && (
          <div className="mt-1.5 rounded-lg border border-[#ECE9E4] bg-white px-2 py-1.5 text-[11px] leading-4 text-[#6B6660]">
            <span className="mr-1 font-mono text-[10px] text-[#9A938B]">{selectedNode.number}.</span>
            {selectedNode.task?.title || '未命名任务'}
          </div>
        )}
      </div>
    </section>
  )
}

function EmptyProgress() {
  return (
    <div className="py-2 text-[12px] leading-5 text-[#9A938B]">
      暂无调度计划。发送群聊任务后，这里会显示 PM 拆解、执行进度和任务状态。
    </div>
  )
}

function EnvRow({ icon: Icon, label, value, muted = false, chevron = false }) {
  return (
    <div className={`flex items-center gap-2 py-1 text-[11px] ${muted ? 'text-slate-400' : 'text-slate-600'}`}>
      <Icon size={13} className="shrink-0 text-slate-500" />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {value && <span className="shrink-0 text-slate-400">{value}</span>}
      {chevron && <ChevronDown size={12} className="shrink-0 text-slate-400" />}
    </div>
  )
}

function EnvironmentPlaceholder() {
  return (
    <>
      <div className="mt-3 border-t border-[#ECE9E4] pt-2.5">
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <h3 className="text-[11px] font-medium text-slate-400">环境信息</h3>
          <Settings2 size={13} className="text-slate-400" />
        </div>
        <EnvRow icon={ClipboardList} label="变更" value="占位" />
        <EnvRow icon={Laptop} label="本地" value="占位" chevron />
        <EnvRow icon={GitBranch} label="codex/pm" value="占位" chevron />
        <EnvRow icon={UploadCloud} label="提交或推送" value="占位" />
        <EnvRow icon={Github} label="GitHub CLI 不可用" muted />
      </div>

      <div className="mt-3 border-t border-[#ECE9E4] pt-2.5">
        <h3 className="mb-1.5 text-[11px] font-medium text-slate-400">来源</h3>
        <div className="text-[11px] text-slate-400">暂无来源</div>
      </div>
    </>
  )
}

export default function SchedulerSidebar({ planMessage, onJumpToTask }) {
  const plan = parsePlan(planMessage?.content)
  const tasks = Array.isArray(plan?.tasks) ? plan.tasks : []

  return (
    <aside
      className="pointer-events-none absolute right-5 z-20 hidden max-h-[calc(100%-8.5rem)] xl:block"
      style={{ top: SIDEBAR_TOP, width: SIDEBAR_WIDTH, maxWidth: SIDEBAR_WIDTH }}
    >
      <div className="pointer-events-auto max-h-full overflow-x-hidden overflow-y-auto rounded-[14px] border border-[#ECE9E4] bg-white/95 px-2.5 py-2.5 shadow-[0_4px_18px_rgba(31,29,27,0.07)] backdrop-blur">
        <section>
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <h3 className="text-[11px] font-medium text-[#9A938B]">进度</h3>
            {plan?.strategy && (
              <span className="rounded-md border border-[#ECE9E4] px-1.5 py-0.5 text-[10px] font-medium text-[#9A938B]">
                {plan.strategy}
              </span>
            )}
          </div>
          {tasks.length > 0 ? (
            <div className="rounded-[10px] border border-[#ECE9E4] bg-white p-1">
              <div className="space-y-0.5">
                {tasks.map((task, index) => (
                  <ProgressRow key={getTaskKey(task, index)} task={task} />
                ))}
              </div>
            </div>
          ) : (
            <EmptyProgress />
          )}
        </section>

        <DagGraph tasks={tasks} onJumpToTask={onJumpToTask} />

        <EnvironmentPlaceholder />
      </div>
    </aside>
  )
}
