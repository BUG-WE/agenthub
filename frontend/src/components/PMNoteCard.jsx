/**
 * Structured renderers for PM scheduler notes (kind="note" + meta.subtype).
 *
 * The closing summary is intentionally rendered as an execution dashboard:
 * aggregate progress, duration, outcomes, artifacts, and deployments. It does
 * not show per-task names or rows; detailed task output already lives in the
 * task bubbles and scheduler sidebar.
 */

import { memo } from 'react'
import {
  Activity,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Clock3,
  FileCode2,
  Maximize2,
  OctagonAlert,
  Package,
  RotateCcw,
  Rocket,
  XCircle,
} from 'lucide-react'
import { artifactBody, artifactLooksHtml } from '../artifacts/artifactUtils'

const KNOWN_SUBTYPES = new Set(['summary', 'decision', 'failure', 'rework', 'cutoff'])

export function canRenderPMNote(meta) {
  return Boolean(meta && KNOWN_SUBTYPES.has(meta.subtype))
}

function formatDuration(ms) {
  if (ms == null || Number.isNaN(Number(ms))) return '-'
  const value = Math.max(0, Number(ms))
  if (value < 1000) return `${Math.round(value)} ms`
  const seconds = value / 1000
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)} s`
  const minutes = Math.floor(seconds / 60)
  const rest = Math.round(seconds % 60)
  return rest ? `${minutes}m ${rest}s` : `${minutes}m`
}

function MetricCard({ Icon, label, value, detail, tone = 'slate' }) {
  const toneClass = {
    emerald: 'border-emerald-100 bg-emerald-50 text-emerald-700',
    red: 'border-red-100 bg-red-50 text-red-700',
    amber: 'border-amber-100 bg-amber-50 text-amber-700',
    sky: 'border-sky-100 bg-sky-50 text-sky-700',
    slate: 'border-slate-200 bg-white text-slate-700',
  }[tone] || 'border-slate-200 bg-white text-slate-700'

  return (
    <div className={`min-w-0 rounded-md border px-3 py-2 ${toneClass}`}>
      <div className="flex items-center gap-1.5 text-[11px] font-medium opacity-80">
        <Icon size={12} />
        <span className="truncate">{label}</span>
      </div>
      <div className="mt-1 text-[17px] font-semibold leading-none">{value}</div>
      {detail ? <div className="mt-1 truncate text-[11px] font-medium opacity-80">{detail}</div> : null}
    </div>
  )
}

function toSafeNumber(value) {
  const number = Number(value)
  return Number.isFinite(number) ? Math.max(0, number) : 0
}

function formatChangeSummary(additions, deletions) {
  const plus = toSafeNumber(additions)
  const minus = toSafeNumber(deletions)
  if (!plus && !minus) return '0'
  return `+${plus} -${minus}`
}

function changeTypeLabel(value) {
  return {
    created: '新增',
    modified: '修改',
    updated: '修改',
    patched: '修改',
    deleted: '删除',
  }[String(value || '').toLowerCase()] || '产物'
}

function artifactKindLabel(item) {
  const type = String(item?.type || '').toLowerCase()
  const language = item?.language ? String(item.language) : ''
  if (artifactLooksHtml(item)) return 'HTML'
  if (type === 'diff') return 'Diff'
  if (type === 'code') return language || 'Code'
  if (language) return language
  return 'File'
}

function artifactActionLabel(item) {
  const type = String(item?.type || '').toLowerCase()
  if (type === 'diff') return '查看 Diff'
  if (artifactLooksHtml(item)) return '打开预览'
  if (type === 'file') return '查看附件'
  return '查看源码'
}

function artifactLookupKeys(item) {
  const keys = []
  for (const value of [item?.id, item?.artifact_id, item?.filename, item?.title]) {
    const normalized = String(value || '').trim()
    if (normalized) keys.push(normalized.toLowerCase())
  }
  return keys
}

function resolveArtifact(item, availableArtifacts) {
  const artifacts = Array.isArray(availableArtifacts) ? availableArtifacts : []
  if (!item || !artifacts.length) return null
  const keys = new Set(artifactLookupKeys(item))
  const matches = artifacts.filter(artifact => artifactLookupKeys(artifact).some(key => keys.has(key)))
  return matches.find(artifact => artifactBody(artifact).trim()) || matches[0] || null
}

const ArtifactChangeList = memo(function ArtifactChangeList({
  artifacts,
  additions,
  deletions,
  availableArtifacts = [],
  onOpenArtifact,
}) {
  const items = Array.isArray(artifacts) ? artifacts : []
  if (!items.length) return null

  const visibleItems = items.slice(0, 6)
  const hiddenCount = Math.max(0, items.length - visibleItems.length)
  return (
    <div className="mt-3 border-t border-current/5 pt-3">
      <div className="mb-1.5 flex items-center justify-between gap-3 text-[11px] font-medium text-slate-500">
        <span className="inline-flex min-w-0 items-center gap-1.5">
          <Package size={12} className="shrink-0 text-slate-400" />
          <span className="truncate">产物变更</span>
        </span>
        <span className="shrink-0 tabular-nums">
          <span className="text-emerald-600">+{toSafeNumber(additions)}</span>
          <span className="ml-1 text-red-500">-{toSafeNumber(deletions)}</span>
        </span>
      </div>
      <div className="divide-y divide-slate-100 rounded-md border border-slate-200 bg-white/70">
        {visibleItems.map((item, index) => {
          const filename = item?.filename || item?.title || `artifact-${index + 1}`
          const meta = [changeTypeLabel(item?.change_type), artifactKindLabel(item), item?.assignee]
            .filter(Boolean)
            .join(' · ')
          const resolvedArtifact = resolveArtifact(item, availableArtifacts)
          const canOpenArtifact = Boolean(resolvedArtifact && onOpenArtifact)
          const actionLabel = artifactActionLabel(resolvedArtifact || item)
          return (
            <div key={item?.id || `${filename}-${index}`} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-3 py-2">
              <div className="flex min-w-0 items-center gap-2">
                <FileCode2 size={14} className="shrink-0 text-slate-400" />
                <div className="min-w-0">
                  <div className="truncate text-[12px] font-medium text-slate-700" title={filename}>{filename}</div>
                  <div className="truncate text-[11px] text-slate-400" title={meta}>{meta}</div>
                </div>
              </div>
              <div className="flex items-center justify-end gap-3">
                {canOpenArtifact ? (
                  <button
                    type="button"
                    onClick={() => onOpenArtifact(resolvedArtifact)}
                    className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] font-medium text-[#3370ff] transition-colors hover:bg-[#edf3ff] hover:text-[#2860e1]"
                    title={actionLabel}
                  >
                    <Maximize2 size={12} />
                    <span>{actionLabel}</span>
                  </button>
                ) : null}
                <div className="min-w-[76px] text-right text-[12px] font-semibold tabular-nums">
                  <span className="text-emerald-600">+{toSafeNumber(item?.additions)}</span>
                  <span className="ml-1 text-red-500">-{toSafeNumber(item?.deletions)}</span>
                </div>
              </div>
            </div>
          )
        })}
        {hiddenCount > 0 ? (
          <div className="px-3 py-1.5 text-[11px] text-slate-400">另有 {hiddenCount} 个产物</div>
        ) : null}
      </div>
    </div>
  )
})

const SummaryCard = memo(function SummaryCard({ meta, availableArtifacts = [], onOpenArtifact }) {
  const {
    goal,
    counts = { ok: 0, failed: 0, blocked: 0 },
    total_tasks,
    pending_count = 0,
    completion_rate,
    duration_ms,
    artifact_count = 0,
    deployment_count = 0,
    artifact_additions = 0,
    artifact_deletions = 0,
    artifacts = [],
    headline,
  } = meta

  const total = Number(total_tasks ?? (counts.ok + counts.failed + counts.blocked + pending_count)) || 0
  const doneRate = Number(completion_rate ?? (total ? Math.round((counts.ok / total) * 100) : 0))
  const safeRate = Math.max(0, Math.min(100, doneRate))
  const allOk = total > 0 && counts.ok === total && counts.failed === 0 && counts.blocked === 0
  const activeTotal = Math.max(total, 1)
  const exceptionCount = counts.failed + counts.blocked
  const artifactItems = Array.isArray(artifacts) ? artifacts : []
  const artifactTotal = Number(artifact_count || artifactItems.length || 0)
  const artifactAdditions = artifact_additions || artifactItems.reduce((sum, item) => sum + toSafeNumber(item?.additions), 0)
  const artifactDeletions = artifact_deletions || artifactItems.reduce((sum, item) => sum + toSafeNumber(item?.deletions), 0)

  const theme = allOk
    ? {
      ringClass: 'border-emerald-100',
      bgClass: 'from-emerald-50 via-white to-white',
      iconBg: 'bg-emerald-100 text-emerald-600',
      titleIcon: CheckCircle2,
      titleLabel: 'PM 执行看板 · 全部完成',
    }
    : {
      ringClass: 'border-amber-100',
      bgClass: 'from-amber-50 via-white to-white',
      iconBg: 'bg-amber-100 text-amber-600',
      titleIcon: AlertTriangle,
      titleLabel: `PM 执行看板 · ${headline || '还有未完成项'}`,
    }
  const TitleIcon = theme.titleIcon
  const pct = (n) => `${Math.max(0, Math.min(100, (Number(n || 0) / activeTotal) * 100))}%`
  return (
    <div className={`overflow-hidden rounded-[14px] border ${theme.ringClass} bg-gradient-to-br ${theme.bgClass} shadow-sm`}>
      <div className="flex items-center gap-2 border-b border-current/10 bg-white/60 px-4 py-2.5">
        <span className={`flex h-7 w-7 items-center justify-center rounded-lg ${theme.iconBg}`}>
          <TitleIcon size={14} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-semibold text-slate-800">{theme.titleLabel}</div>
          <div className="mt-0.5 truncate text-[11px] text-slate-500" title={goal}>
            目标：{goal}
          </div>
        </div>
      </div>

      <div className="px-4 py-3">
        <div className="min-w-0 space-y-3">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <MetricCard Icon={Activity} label="总任务" value={total} />
            <MetricCard Icon={CheckCircle2} label="完成" value={counts.ok} tone="emerald" />
            <MetricCard Icon={Clock3} label="耗时" value={formatDuration(duration_ms)} tone="sky" />
            <MetricCard Icon={AlertTriangle} label="异常" value={exceptionCount} tone={exceptionCount ? 'amber' : 'slate'} />
          </div>

          <div>
            <div className="relative flex h-5 w-full overflow-hidden rounded-full bg-slate-100">
              {counts.ok > 0 && (
                <div className="h-full bg-emerald-400" style={{ width: pct(counts.ok) }} title={`完成 ${counts.ok}`} />
              )}
              {counts.failed > 0 && (
                <div className="h-full bg-red-400" style={{ width: pct(counts.failed) }} title={`失败 ${counts.failed}`} />
              )}
              {counts.blocked > 0 && (
                <div className="h-full bg-amber-400" style={{ width: pct(counts.blocked) }} title={`受阻 ${counts.blocked}`} />
              )}
              {pending_count > 0 && (
                <div className="h-full bg-slate-300" style={{ width: pct(pending_count) }} title={`待处理 ${pending_count}`} />
              )}
              <span className="absolute inset-0 flex items-center justify-center text-[11px] font-semibold text-white drop-shadow-sm">
                {safeRate}%
              </span>
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
              <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-emerald-400" />完成 {counts.ok}</span>
              <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-red-400" />失败 {counts.failed}</span>
              <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-amber-400" />受阻 {counts.blocked}</span>
              {pending_count > 0 && (
                <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-slate-300" />待处理 {pending_count}</span>
              )}
            </div>
          </div>
        </div>

        <div className="mt-3 grid grid-cols-2 gap-2 border-t border-current/5 pt-3 sm:grid-cols-3">
          <MetricCard Icon={BarChart3} label="执行状态" value={allOk ? '正常' : '需关注'} tone={allOk ? 'emerald' : 'amber'} />
          <MetricCard
            Icon={Package}
            label="产物"
            value={artifactTotal}
            detail={artifactTotal ? formatChangeSummary(artifactAdditions, artifactDeletions) : null}
            tone={artifactTotal ? 'sky' : 'slate'}
          />
          <MetricCard Icon={Rocket} label="部署" value={deployment_count} tone={deployment_count ? 'emerald' : 'slate'} />
        </div>
        <ArtifactChangeList
          artifacts={artifactItems}
          additions={artifactAdditions}
          deletions={artifactDeletions}
          availableArtifacts={availableArtifacts}
          onOpenArtifact={onOpenArtifact}
        />
      </div>
    </div>
  )
})

const NOTICE_THEME = {
  decision: {
    Icon: CheckCircle2,
    iconClass: 'text-[#3370ff]',
    lineClass: 'border-[#dbe5ff] bg-[#f4f8ff]',
  },
  failure: {
    Icon: XCircle,
    iconClass: 'text-red-500',
    lineClass: 'border-red-100 bg-red-50/60',
  },
  rework: {
    Icon: RotateCcw,
    iconClass: 'text-amber-500',
    lineClass: 'border-amber-100 bg-amber-50/60',
  },
  cutoff: {
    Icon: OctagonAlert,
    iconClass: 'text-slate-500',
    lineClass: 'border-slate-200 bg-slate-50',
  },
}

const InlineNotice = memo(function InlineNotice({ subtype, content }) {
  const theme = NOTICE_THEME[subtype] || NOTICE_THEME.decision
  const Icon = theme.Icon
  return (
    <div className={`flex items-center gap-2 rounded-md border px-3 py-1.5 text-[12px] text-slate-600 ${theme.lineClass}`}>
      <Icon size={13} className={`shrink-0 ${theme.iconClass}`} />
      <span className="min-w-0 flex-1 truncate" title={content}>{content}</span>
    </div>
  )
})

function PMNoteCard({ message, availableArtifacts = [], onOpenArtifact }) {
  const meta = message.meta
  const content = message.content || ''
  if (!meta) return null

  if (meta.subtype === 'summary') {
    return <SummaryCard meta={meta} availableArtifacts={availableArtifacts} onOpenArtifact={onOpenArtifact} />
  }
  if (meta.subtype === 'decision' || meta.subtype === 'failure' || meta.subtype === 'rework' || meta.subtype === 'cutoff') {
    return <InlineNotice subtype={meta.subtype} content={content} />
  }
  return null
}

export default memo(PMNoteCard)
