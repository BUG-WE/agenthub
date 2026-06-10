import { memo, useEffect, useState } from 'react'
import { CheckCircle2, ChevronDown, ChevronRight, Circle, Code2, Download, Edit3, ExternalLink, FileText, Globe2, Loader2, Maximize2, Pencil, Pin, PinOff, Quote, RotateCcw } from 'lucide-react'
import MarkdownMessage from './MarkdownMessage'
import { HtmlThumbnail } from '../artifacts/HtmlPreview'
import { artifactBody, artifactIsBinaryAttachment, artifactPresentationPreview, artifactSizeLabel, artifactLooksHtml } from '../artifacts/artifactUtils'
import CopyButton from './CopyButton'
import PMNoteCard, { canRenderPMNote } from './PMNoteCard'
import ReasoningPanel from './ReasoningPanel'

function taskStatusSteps(status) {
  if (!status) return []
  if (Array.isArray(status)) return status
  return Array.isArray(status.steps) ? status.steps : []
}

function TaskStatusCard({ status }) {
  const steps = taskStatusSteps(status)
  if (!steps || steps.length === 0) return null
  const isArtifactGeneration = status?.kind === 'artifact_generation'
  if (isArtifactGeneration) return <ArtifactOperationRow status={status} />

  return (
    <div className="bg-white border border-[#dee0e3] rounded-xl p-4 space-y-2 min-w-[280px] shadow-sm">
      <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider mb-3">
        任务流水线
      </div>
      {steps.map((step, i) => {
        const isLast = i === steps.length - 1
        return (
          <div key={i} className="flex items-start gap-2.5">
            <div className="flex flex-col items-center shrink-0 pt-0.5">
              {step.status === 'success' && <CheckCircle2 size={14} className="text-emerald-500" />}
              {step.status === 'processing' && <Loader2 size={14} className="text-amber-500 animate-spin" />}
              {step.status === 'pending' && <Circle size={14} className="text-slate-300" />}
              {!isLast && <div className="w-px h-5 bg-[#dee0e3] mt-0.5" />}
            </div>
            <span className={`text-[13px] leading-5 ${
              step.status === 'processing' ? 'text-amber-700 font-medium' :
              step.status === 'success' ? 'text-slate-600' :
              'text-slate-400'
            }`}>
              {step.name}
            </span>
          </div>
        )
      })}
    </div>
  )
}

function ArtifactOperationRow({ status, className = '' }) {
  const action = status?.action || (status?.artifactType === 'diff' ? '正在修改' : '正在创建')
  const filename = status?.filename || '产物'
  const additions = Number(status?.additions || 0)
  const deletions = Number(status?.deletions || 0)
  const showStats = status?.showStats === true || status?.artifactType === 'diff'

  return (
    <div className={`flex items-center gap-2 px-1 py-1 text-[13px] leading-5 text-slate-400 ${className}`}>
      <Loader2 size={14} className="shrink-0 animate-spin text-slate-400" />
      <span className="shrink-0">{action}</span>
      <span className="min-w-0 truncate font-medium text-[#3370ff]">{filename}</span>
      {showStats && (
        <>
          <span className="shrink-0 font-medium text-emerald-600">+{additions}</span>
          <span className="shrink-0 font-medium text-red-500">-{deletions}</span>
        </>
      )}
    </div>
  )
}

function artifactChangeLabel(artifact) {
  const changeType = String(artifact?.changeType || artifact?.change_type || '').toLowerCase()
  if (changeType === 'modified') return '已编辑'
  if (changeType === 'created') return '已创建'
  if (changeType === 'deleted') return '已删除'
  return ''
}

function ArtifactChangeSummaryRows({ artifacts, className = '' }) {
  const items = Array.isArray(artifacts) ? artifacts : []
  const visible = items
    .map(item => {
      const label = artifactChangeLabel(item)
      if (!label) return null
      return {
        artifact: item,
        label,
        filename: item?.filename || item?.title || '产物',
        additions: safeNumber(item?.additions ?? item?.stats?.additions),
        deletions: safeNumber(item?.deletions ?? item?.stats?.deletions),
      }
    })
    .filter(Boolean)

  if (!visible.length) return null

  return (
    <div className={`space-y-0.5 ${className}`}>
      {visible.map(({ artifact, label, filename, additions, deletions }, index) => (
        <div
          key={artifact?.id || artifact?.filename || `${filename}-${index}`}
          className="flex max-w-full items-center gap-2 px-1 py-0.5 text-[13px] leading-5 text-slate-400"
        >
          <Pencil size={14} className="shrink-0 text-slate-400" />
          <span className="shrink-0">{label}</span>
          <span className="min-w-0 truncate font-medium text-[#3370ff]">{filename}</span>
          <span className="shrink-0 font-medium text-emerald-600">+{additions}</span>
          <span className="shrink-0 font-medium text-red-500">-{deletions}</span>
        </div>
      ))}
    </div>
  )
}

function safeNumber(value) {
  const number = Number(value)
  return Number.isFinite(number) ? Math.max(0, number) : 0
}

function parseChangeStatsFromText(value) {
  const text = String(value || '')
  const match = text.match(/\+(\d+)\s*(?:\/|-)\s*(\d+)/)
  if (!match) return { additions: null, deletions: null }
  return { additions: safeNumber(match[1]), deletions: safeNumber(match[2]) }
}

function toolActionLabel(call) {
  const name = String(call?.name || '').toLowerCase()
  const artifact = call?.artifact || null
  const isBinary = artifactIsBinaryAttachment(artifact)
  if (isBinary && (name.includes('create') || name.includes('write'))) {
    return call?.status === 'completed' ? '已生成' : call?.status === 'failed' ? '生成失败' : '正在生成'
  }
  if (name.includes('diff_apply') || name.includes('edit') || name.includes('write') || name.includes('repair') || name.includes('create')) {
    return call?.status === 'completed' ? '已编辑' : call?.status === 'failed' ? '编辑失败' : '正在编辑'
  }
  if (name.includes('read') || name.includes('search') || name.includes('analyze')) {
    return call?.status === 'completed' ? '已读取' : call?.status === 'failed' ? '读取失败' : '正在读取'
  }
  return call?.status === 'completed' ? '已使用工具' : call?.status === 'failed' ? '工具失败' : '正在使用工具'
}

function toolTargetLabel(call) {
  return call?.artifact?.filename
    || call?.artifact?.title
    || call?.deployment?.artifactTitle
    || call?.arguments?.filename
    || call?.arguments?.target_filename
    || call?.arguments?.title
    || call?.summary
    || call?.name
    || 'tool'
}

function countBodyLines(value) {
  const text = String(value || '')
  return text.trim() ? text.split(/\r?\n/).length : 0
}

function diffLineStats(value) {
  const text = String(value || '')
  if (!text.trim()) return null
  const lines = text.split(/\r?\n/)
  const looksLikeDiff = lines.some(line =>
    line.startsWith('diff --git ')
    || line.startsWith('@@ ')
    || line.startsWith('--- ')
    || line.startsWith('+++ ')
  )
  if (!looksLikeDiff) return null

  let additions = 0
  let deletions = 0
  for (const line of lines) {
    if (line.startsWith('+++') || line.startsWith('---')) continue
    if (line.startsWith('+')) additions += 1
    else if (line.startsWith('-')) deletions += 1
  }
  return { additions, deletions }
}

function formatToolDuration(ms) {
  const value = Math.max(0, Number(ms || 0))
  if (value < 1000) return `${Math.round(value)}ms`
  const seconds = value / 1000
  if (seconds < 10) return `${seconds.toFixed(1)}s`
  return `${Math.round(seconds)}s`
}

function runningToolDuration(call, now) {
  if (call.duration_ms != null) return call.duration_ms
  const started = Date.parse(call.started_at || call.startedAt || '')
  if (!Number.isNaN(started)) return Math.max(0, now - started)
  return null
}

function toolChangeStats(call) {
  const artifact = call?.artifact || {}
  if (artifactIsBinaryAttachment(artifact)) {
    return { additions: 0, deletions: 0 }
  }
  const args = call?.arguments || {}
  const parsed = parseChangeStatsFromText(call?.summary || call?.error || '')
  const diffStats = diffLineStats(artifact.code ?? artifact.content ?? args.diff)
  const contentLines = countBodyLines(
    artifact.code
      ?? artifact.content
      ?? args.code
      ?? args.content
      ?? args.html
      ?? args.diff
      ?? '',
  )
  return {
    additions: safeNumber(artifact.additions ?? artifact.stats?.additions ?? parsed.additions ?? diffStats?.additions ?? contentLines),
    deletions: safeNumber(artifact.deletions ?? artifact.stats?.deletions ?? parsed.deletions ?? diffStats?.deletions ?? 0),
  }
}

function toolErrorLabel(call) {
  const value = String(call?.error || call?.summary || '').trim()
  return value.length > 64 ? `${value.slice(0, 64).trim()}...` : value
}

function ToolUseRows({ calls, className = '' }) {
  const items = Array.isArray(calls) ? calls : []
  const hasRunning = items.some(call => call?.status && call.status !== 'completed' && call.status !== 'failed')
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!hasRunning) return undefined
    const timer = window.setInterval(() => setNow(Date.now()), 250)
    return () => window.clearInterval(timer)
  }, [hasRunning])

  if (!items.length) return null
  return (
    <div className={`space-y-0.5 ${className}`}>
      {items.map((call, index) => {
        const failed = call.status === 'failed'
        const running = !failed && call.status !== 'completed'
        const { additions, deletions } = toolChangeStats(call)
        const showStats = !failed && (additions > 0 || deletions > 0)
        const errorLabel = failed ? toolErrorLabel(call) : ''
        const duration = running ? runningToolDuration(call, now) : call.duration_ms
        return (
          <div
            key={call.id || `${call.name}-${index}`}
            className={`flex max-w-full items-center gap-2 px-1 py-0.5 text-[13px] leading-5 ${failed ? 'text-red-500' : 'text-slate-400'}`}
            title={failed ? call.error : call.summary}
          >
            {running ? (
              <Loader2 size={14} className="shrink-0 animate-spin text-slate-400" />
            ) : (
              <Pencil size={14} className={`shrink-0 ${failed ? 'text-red-400' : 'text-slate-400'}`} />
            )}
            <span className="shrink-0 font-mono text-[12px] text-slate-400">{call.name || 'tool'}</span>
            <span className="shrink-0 text-slate-300">·</span>
            <span className="shrink-0">{toolActionLabel(call)}</span>
            <span className={`min-w-0 truncate font-medium ${failed ? 'text-red-500' : 'text-[#3370ff]'}`}>
              {toolTargetLabel(call)}
            </span>
            {showStats && (
              <>
                <span className="shrink-0 font-medium text-emerald-600">+{additions}</span>
                <span className="shrink-0 font-medium text-red-500">-{deletions}</span>
              </>
            )}
            {errorLabel && (
              <span className="min-w-0 truncate text-[12px] text-red-400">{errorLabel}</span>
            )}
            {duration != null && (
              <span className="shrink-0 text-[11px] text-slate-300">{formatToolDuration(duration)}</span>
            )}
          </div>
        )
      })}
    </div>
  )
}

function transcriptEventKind(event) {
  return String(event?.kind || '').toLowerCase()
}

function transcriptEventTitle(event) {
  return String(event?.path || event?.tool || event?.command || event?.title || event?.kind || 'event').trim()
}

function transcriptEventText(event) {
  const output = String(event?.output || '').trim()
  const detail = String(event?.detail || '').trim()
  return output || detail
}

function transcriptEventSummary(event) {
  const summary = String(event?.data?.summary || '').trim()
  return summary || transcriptEventText(event)
}

function shouldHideTranscriptEvent(event) {
  const kind = transcriptEventKind(event)
  const type = String(event?.data?.type || '').toLowerCase()
  const title = String(event?.title || '').toLowerCase()
  if (!kind) return true
  if (kind === 'task' && !event?.detail && !['started', 'finished'].includes(title)) return true
  if (type.startsWith('thread.') || type.startsWith('turn.') || type.startsWith('session.')) return true
  return false
}

function compactTranscriptOutput(text, maxLines = 8) {
  const value = String(text || '').trim()
  if (!value) return { text: '', omitted: 0 }
  const lines = value.split(/\r?\n/)
  if (lines.length <= maxLines) return { text: value, omitted: 0 }
  return { text: lines.slice(0, maxLines).join('\n'), omitted: lines.length - maxLines }
}

function TranscriptMark({ event }) {
  const failed = event.status === 'failed'
  const completed = event.status === 'completed'
  if (!failed && !completed) {
    return <Loader2 size={13} className="mt-[3px] shrink-0 animate-spin text-[#8FA0BD]" />
  }
  return (
    <span
      className={`mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full ${failed ? 'bg-red-500' : 'bg-emerald-500'}`}
      aria-hidden="true"
    />
  )
}

function TranscriptCommandEvent({ event }) {
  const failed = event.status === 'failed'
  const completed = event.status === 'completed'
  const running = !failed && !completed
  const command = event.command || event.title || 'command'
  const { text, omitted } = compactTranscriptOutput(transcriptEventText(event), 8)
  const verb = failed ? 'Failed' : completed ? 'Ran' : 'Running'
  return (
    <div className="space-y-1">
      <div className={`flex min-w-0 items-start gap-2 text-[13px] leading-5 ${failed ? 'text-red-500' : 'text-[#6B7280]'}`}>
        <TranscriptMark event={event} />
        <span className="shrink-0 font-medium">{verb}</span>
        <code className="min-w-0 truncate rounded bg-[#F2F3F6] px-1.5 py-0.5 font-mono text-[12px] text-[#3370ff]" title={command}>
          {command}
        </code>
        {event.duration_ms != null && <span className="shrink-0 text-[11px] text-slate-300">{formatToolDuration(event.duration_ms)}</span>}
        {running && <span className="shrink-0 text-[12px] text-slate-400">working</span>}
      </div>
      {text && (
        <pre className="ml-[21px] max-h-52 overflow-hidden whitespace-pre-wrap border-l border-[#E2E8F0] pl-3 font-mono text-[12px] leading-5 text-[#6B7280]">
          {text}
          {omitted > 0 && `\n... +${omitted} lines`}
        </pre>
      )}
    </div>
  )
}

function TranscriptTextEvent({ event }) {
  const kind = transcriptEventKind(event)
  const failed = event.status === 'failed' || kind === 'error' || kind === 'stderr'
  const title = transcriptEventTitle(event)
  const text = transcriptEventSummary(event)
  const changeType = String(event?.data?.changeType || event?.changeType || '').toLowerCase()
  const additions = safeNumber(event?.data?.additions ?? event?.additions)
  const deletions = safeNumber(event?.data?.deletions ?? event?.deletions)
  const label = kind === 'tool'
    ? 'Called'
    : kind === 'file'
      ? changeType === 'created'
        ? 'Created'
        : 'Edited'
      : kind === 'thought'
        ? ''
        : kind === 'task'
          ? event.status === 'completed'
            ? 'Finished'
            : event.status === 'failed'
              ? 'Failed'
              : 'Starting'
          : failed
            ? 'Error'
            : 'Note'
  const body = kind === 'thought' ? (text || title) : kind === 'task' ? (text || title) : title
  const detail = kind === 'thought' ? '' : text
  return (
    <div className={`flex min-w-0 items-start gap-2 text-[13px] leading-5 ${failed ? 'text-red-500' : 'text-[#6B7280]'}`}>
      <TranscriptMark event={event} />
      {label && <span className="shrink-0 font-medium">{label}</span>}
      <span className={`min-w-0 ${kind === 'thought' ? 'text-[#374151]' : 'truncate font-medium text-[#3370ff]'}`} title={body}>
        {body}
      </span>
      {kind === 'file' && (additions > 0 || deletions > 0) && (
        <>
          <span className="shrink-0 font-medium text-emerald-600">+{additions}</span>
          <span className="shrink-0 font-medium text-red-500">-{deletions}</span>
        </>
      )}
      {detail && detail !== body && <span className="min-w-0 truncate text-[12px] text-slate-400">{detail}</span>}
    </div>
  )
}

function CliTranscriptRows({ events, className = '' }) {
  const items = (Array.isArray(events) ? events : []).filter(event => !shouldHideTranscriptEvent(event))
  if (!items.length) return null

  return (
    <div className={`space-y-1.5 ${className}`}>
      {items.map((event, index) => (
        transcriptEventKind(event) === 'command'
          ? <TranscriptCommandEvent key={event.id || `${event.kind}-${index}`} event={event} />
          : <TranscriptTextEvent key={event.id || `${event.kind}-${index}`} event={event} />
      ))}
    </div>
  )
}

function artifactItems(artifact) {
  if (!artifact) return []
  if (artifact.type === 'collection' && Array.isArray(artifact.items)) return artifact.items
  return [artifact]
}

function artifactIcon(type) {
  if (type === 'html') return Globe2
  if (type === 'file') return FileText
  return Code2
}

function artifactIconFor(artifact) {
  if (artifactLooksHtml(artifact)) return Globe2
  return artifactIcon(artifact?.type)
}

function artifactActionLabelFor(artifact) {
  if (artifactLooksHtml(artifact)) return '打开预览'
  const type = artifact?.type
  if (type === 'diff') return '查看 Diff'
  if (type === 'file') return '查看附件'
  return '查看源码'
}

const SIMPLE_INLINE_CODE_MAX_LINES = 32
const SIMPLE_INLINE_CODE_MAX_CHARS = 6000

function codeArtifactIsSmall(artifact) {
  const body = artifactBody(artifact).trim()
  if (!body) return false
  return body.length <= SIMPLE_INLINE_CODE_MAX_CHARS
    && body.split(/\r?\n/).length <= SIMPLE_INLINE_CODE_MAX_LINES
}

function shouldShowInlineArtifact(artifact, message, messageContent = '') {
  if (artifactLooksHtml(artifact)) return true
  if (artifactIsBinaryAttachment(artifact)) return true
  if (!message?.taskId) return true
  const type = String(artifact?.type || '').toLowerCase()
  if (type !== 'code') return true
  const body = artifactBody(artifact)
  if (contentContainsArtifactBody(messageContent, body)) return false
  return codeArtifactIsSmall(artifact)
}

function visibleMessageContent(content) {
  return String(content || '')
    .split(/\r?\n/)
    .filter(line => !/^\s*(?:Artifact:\s*)+`?[^`(]+`?\s*\(`?[^`)]+`?\)\s*$/i.test(line))
    .join('\n')
    .trim()
}

function normalizeCodeForCompare(value) {
  return String(value || '')
    .replace(/\r\n/g, '\n')
    .split('\n')
    .map(line => line.trimEnd())
    .join('\n')
    .trim()
}

function contentContainsArtifactBody(content, body) {
  const normalizedBody = normalizeCodeForCompare(body)
  if (normalizedBody.length < 24) return false
  return normalizeCodeForCompare(content).includes(normalizedBody)
}

function downloadFilenameFor(artifact) {
  const explicit = (artifact.filename || '').trim()
  if (explicit) return explicit
  const base = (artifact.title || 'agenthub-artifact').trim() || 'agenthub-artifact'
  if (artifactLooksHtml(artifact)) {
    return /\.html?$/i.test(base) ? base : `${base.replace(/\.[^./\\]+$/, '')}.html`
  }
  return base.includes('.') ? base : `${base}.txt`
}

function downloadArtifact(artifact) {
  const body = artifactBody(artifact)
  const filename = downloadFilenameFor(artifact)
  const defaultMime = artifactLooksHtml(artifact) ? 'text/html;charset=utf-8' : 'text/plain;charset=utf-8'
  const mimeType = artifact.mimeType || defaultMime
  const blob = artifact.encoding === 'base64'
    ? new Blob([Uint8Array.from(atob(body), char => char.charCodeAt(0))], { type: mimeType })
    : new Blob([body], { type: mimeType })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

function ArtifactCard({ artifact, onOpen, messageContent = '', hideDuplicateCodePreview = false }) {
  const Icon = artifactIconFor(artifact)
  const body = artifactBody(artifact)
  const isHtml = artifactLooksHtml(artifact)
  const isBinary = artifactIsBinaryAttachment(artifact)
  const presentationPreview = artifactPresentationPreview(artifact)
  const isCode = artifact.type === 'code' && !isHtml
  const displayType = isHtml ? 'html' : artifact.type
  const title = artifact.filename || artifact.title || '未命名产物'
  const sizeLabel = artifactSizeLabel(artifact)
  const bodyLines = body.split(/\r?\n/)
  const showFullSmallCode = isCode && codeArtifactIsSmall(artifact)
  const previewLineLimit = showFullSmallCode ? SIMPLE_INLINE_CODE_MAX_LINES : 8
  const lines = bodyLines.slice(0, previewLineLimit)
  const canDownload = artifact.type === 'file' || isHtml
  const duplicateCodePreview = isCode && contentContainsArtifactBody(messageContent, body)

  if (duplicateCodePreview) {
    if (hideDuplicateCodePreview) return null
    return (
      <div className="flex min-w-[280px] max-w-full items-center justify-between gap-3 rounded-xl border border-[#dee0e3] bg-white px-4 py-2.5 shadow-sm">
        <div className="flex min-w-0 items-center gap-2">
          <Icon size={14} className="shrink-0 text-slate-500" />
          <span className="truncate text-[12px] font-medium text-slate-600">{title}</span>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            onClick={onOpen}
            className="flex items-center gap-1.5 text-[12px] font-medium text-[#3370ff] transition-colors hover:text-[#2860e1]"
            title="查看源码"
          >
            <Maximize2 size={12} />
            查看
          </button>
          {body && (
            <CopyButton
              text={body}
              variant="compact"
              label="复制"
              title="复制代码"
              size={12}
            />
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="bg-[#f8f9fb] border border-[#dee0e3] rounded-xl overflow-hidden shadow-sm min-w-[320px] max-w-full">
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#dee0e3] bg-white/60">
        <div className="flex items-center gap-2 min-w-0">
          <Icon size={14} className="text-slate-500 shrink-0" />
          <span className="text-[12px] font-medium text-slate-600 truncate">{title}</span>
        </div>
        {!isCode && (
          <span className="text-[10px] px-1.5 py-0.5 rounded-md bg-slate-100 text-slate-500 uppercase font-medium shrink-0 ml-2">
            {displayType}
          </span>
        )}
      </div>

      {isHtml ? (
        <HtmlThumbnail code={body} title={artifact.title} onClick={onOpen} />
      ) : presentationPreview ? (
        <button
          type="button"
          onClick={onOpen}
          className="block w-full bg-slate-100 p-3 text-left transition-colors hover:bg-slate-50"
        >
          <div className="overflow-hidden rounded-lg border border-[#dee0e3] bg-white shadow-sm">
            <img
              src={`data:${presentationPreview.pages[0].mimeType || 'image/png'};base64,${presentationPreview.pages[0].content}`}
              alt={`${title} slide 1`}
              className="block aspect-video w-full object-contain"
            />
          </div>
          <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500">
            <span>{presentationPreview.pageCount || presentationPreview.pages.length} 页预览</span>
            <span className="font-medium text-[#3370ff]">打开预览</span>
          </div>
        </button>
      ) : isBinary ? (
        <button
          type="button"
          onClick={onOpen}
          className="flex w-full items-center justify-between gap-3 px-4 py-4 text-left transition-colors hover:bg-white/70"
        >
          <div className="min-w-0">
            <div className="text-[13px] font-medium text-slate-700 truncate">{title}</div>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
              <span>{displayType || 'file'}</span>
              {artifact.language && <span>{artifact.language}</span>}
              {sizeLabel && <span>{sizeLabel}</span>}
            </div>
          </div>
          <span className="shrink-0 rounded-lg bg-white px-2 py-1 text-[11px] font-medium text-[#3370ff] shadow-sm">
            查看附件
          </span>
        </button>
      ) : (
        <pre className={`px-4 py-3 text-[12px] text-slate-500 font-mono leading-5 overflow-hidden ${showFullSmallCode ? 'max-h-[720px]' : 'max-h-[140px]'} select-none`}>
          {body ? (
            <>
              {lines.map((line, i) => (
                <div key={i} className="flex">
                  <span className="text-slate-300 w-7 text-right mr-3 shrink-0 select-none">{i + 1}</span>
                  <span className="truncate">{line || ' '}</span>
                </div>
              ))}
              {bodyLines.length > previewLineLimit && <span className="text-slate-400">...</span>}
            </>
          ) : (
            <span className="text-slate-400">附件内容将在详情中显示</span>
          )}
        </pre>
      )}

      <div className="px-4 py-2.5 border-t border-[#dee0e3] bg-white/40 flex items-center gap-3">
        <button
          onClick={onOpen}
          className="flex items-center gap-1.5 text-[12px] text-[#3370ff] hover:text-[#2860e1] font-medium transition-colors"
        >
          <Maximize2 size={12} />
          {artifactActionLabelFor(artifact)}
        </button>
        {body && !isBinary && (
          <CopyButton
            text={body}
            variant="compact"
            label="复制"
            title={artifact.type === 'diff' ? '复制 diff' : '复制代码'}
            size={12}
          />
        )}
        {canDownload && (
          <button
            onClick={() => downloadArtifact(artifact)}
            className="flex items-center gap-1.5 text-[12px] text-slate-500 hover:text-slate-700 font-medium transition-colors"
          >
            <Download size={12} />
            下载
          </button>
        )}
        {!isCode && <span className="text-[11px] text-slate-400 truncate">{isBinary ? sizeLabel : artifact.filename || ''}</span>}
      </div>
    </div>
  )
}

function messagePlainText(message) {
  return [
    visibleMessageContent(message?.content),
    ...(artifactItems(message?.artifact).map(item =>
      artifactIsBinaryAttachment(item)
        ? `[附件] ${item.filename || item.title || 'artifact'}`
        : artifactBody(item)
    )),
  ].filter(Boolean).join('\n\n')
}

function ReplyPreview({ snapshot, isUser, onJump }) {
  if (!snapshot) return null
  const preview = snapshot.content || (snapshot.has_artifact ? '[产物]' : snapshot.has_attachments ? '[附件]' : '')
  return (
    <button
      type="button"
      onClick={() => onJump?.(snapshot.id)}
      className={`max-w-full rounded-lg border-l-2 px-3 py-1.5 text-left transition-colors ${
        isUser
          ? 'bg-white/10 border-white/50 text-white/80 hover:bg-white/15'
          : 'bg-slate-50 border-[#3370ff] text-slate-500 hover:bg-slate-100'
      }`}
    >
      <div className={`text-[11px] font-medium ${isUser ? 'text-white/85' : 'text-[#3370ff]'}`}>
        回复 {snapshot.sender}
      </div>
      <div className="mt-0.5 line-clamp-2 text-[11px] leading-4">{preview}</div>
    </button>
  )
}

function DeploymentCard({ deployment, onOpen }) {
  const inline = deployment.inline || !deployment.url
  return (
    <div className="bg-white border border-emerald-200 rounded-xl p-4 shadow-sm min-w-[280px] max-w-full">
      <div className="flex items-center gap-2 mb-3">
        <span className="relative flex h-2.5 w-2.5">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
          <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-emerald-500" />
        </span>
        <span className="text-[11px] font-semibold text-emerald-700 uppercase tracking-wider">
          {inline ? '内联预览已就绪' : '预览已就绪'}
        </span>
      </div>
      {inline ? (
        <div className="text-[12px] text-slate-500 mb-3 leading-relaxed">
          {deployment.artifactTitle || '页面'} 已在沙箱中渲染，可放大查看。
        </div>
      ) : (
        <div className="text-[13px] text-slate-500 mb-3 font-mono truncate bg-slate-50 rounded-lg px-3 py-1.5 border border-[#dee0e3]">
          {deployment.url}
        </div>
      )}
      <button
        onClick={onOpen}
        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-50 text-emerald-700 text-[12px] font-medium hover:bg-emerald-100 transition-colors"
      >
        <ExternalLink size={12} />
        打开预览
      </button>
    </div>
  )
}

function formatAttachmentSize(bytes) {
  if (!bytes) return ''
  if (bytes < 1024) return `${bytes}B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)}KB`
  return `${(bytes / 1024 / 1024).toFixed(1)}MB`
}

function AttachmentList({ attachments, isUser }) {
  if (!attachments || attachments.length === 0) return null
  const images = attachments.filter(a => a.kind === 'image' || (a.mime || '').startsWith('image/'))
  const files = attachments.filter(a => !(a.kind === 'image' || (a.mime || '').startsWith('image/')))
  const align = isUser ? 'items-end' : 'items-start'

  return (
    <div className={`flex flex-col gap-2 ${align}`}>
      {images.length > 0 && (
        <div className="flex flex-wrap gap-2 max-w-full">
          {images.map(img => (
            <a
              key={img.id}
              href={img.url}
              target="_blank"
              rel="noreferrer"
              title={img.filename}
              className="block rounded-xl overflow-hidden border border-[#dee0e3] bg-white shadow-sm hover:shadow-md transition-shadow"
            >
              <img
                src={img.url}
                alt={img.filename}
                loading="lazy"
                className="max-h-[240px] max-w-[320px] object-contain bg-slate-50"
              />
            </a>
          ))}
        </div>
      )}
      {files.map(f => (
        <a
          key={f.id}
          href={f.url}
          download={f.filename}
          className={`flex items-center gap-2.5 px-3 py-2 rounded-xl border max-w-[320px] transition-colors ${
            isUser
              ? 'bg-[#ECEAE6] border-[#DED9D2] text-[#1F1D1B] hover:bg-[#F6F4F1]'
              : 'bg-white border-[#dee0e3] text-slate-700 hover:bg-slate-50 shadow-sm'
          }`}
        >
          <FileText size={16} className={isUser ? 'text-[#6B6660] shrink-0' : 'text-slate-400 shrink-0'} />
          <div className="min-w-0 flex-1">
            <div className="text-[12px] font-medium truncate">{f.filename}</div>
            <div className={`text-[10px] ${isUser ? 'text-[#6B6660]' : 'text-slate-400'}`}>
              {formatAttachmentSize(f.size)}{f.mime ? ` · ${f.mime}` : ''}
            </div>
          </div>
          <Download size={13} className={isUser ? 'text-[#6B6660] shrink-0' : 'text-slate-400 shrink-0'} />
        </a>
      ))}
    </div>
  )
}

function agentVisualKey(sender) {
  const value = String(sender || '').toLowerCase()
  if (value.includes('bugwe')) return 'bugwe'
  if (value.includes('codex')) return 'codex'
  if (value.includes('claude')) return 'claude'
  if (value.includes('qwen')) return 'qwen'
  if (value.includes('orchestrator') || value.includes('agenthub') || value.includes('pm')) return 'orch'
  return 'agent'
}

const AGENT_AVATAR_BG = {
  bugwe: '#E8F2EA',
  codex: '#EAEEF6',
  claude: '#F3ECE5',
  qwen: '#E9F0EF',
  orch: '#F6E9E3',
  agent: '#FFFFFF',
  user: '#E6E9F0',
}

function inferMessageStatus({ content, taskStatus, artifact, deployment, reasoningStreaming, messageStreaming }) {
  const steps = taskStatusSteps(taskStatus)
  if (steps.some(step => step.status === 'processing')) return 'running'
  if (steps.some(step => step.status === 'failed')) return 'failed'
  if (steps.some(step => step.status === 'blocked')) return 'blocked'
  if (messageStreaming || reasoningStreaming) return 'running'
  return 'ok'
}

function statusBadgeClass(status) {
  if (status === 'running') return 'bg-[#C96442] animate-pulse shadow-[0_0_0_0_rgba(201,100,66,0.5)]'
  if (status === 'ok') return 'bg-[#4F9D69]'
  if (status === 'failed') return 'bg-[#C2554D]'
  if (status === 'blocked') return 'bg-[#C08A2D]'
  return 'bg-[#9A938B]'
}

function transcriptStatusLabel(status, streaming) {
  if (streaming || status === 'running') return '正在执行'
  if (status === 'failed') return '失败'
  if (status === 'blocked') return '受阻'
  return '已处理'
}

function transcriptStatusClass(status, streaming) {
  if (streaming || status === 'running') return 'text-[#C96442]'
  if (status === 'failed') return 'text-[#C2554D]'
  if (status === 'blocked') return 'text-[#C08A2D]'
  return 'text-[#9A938B]'
}

function agentTaskRole(message) {
  if (message.taskTitle) return message.taskTitle
  if (message.taskId) return message.taskId
  return ''
}

function MessageBubble({
  message,
  foldable = false,
  defaultCollapsed = false,
  onOpenArtifact,
  onOpenPreview,
  availableArtifacts = [],
  onReply,
  onTogglePin,
  onRegenerate,
  onEdit,
  onResend,
  onJumpToMessage,
}) {
  const { sender, avatar, content, isUser, taskStatus, artifact, deployment, attachments, reasoning, replySnapshot, pinned, streaming: messageStreaming } = message
  const visibleContent = visibleMessageContent(content)
  const artifacts = artifactItems(artifact)
  const toolCalls = Array.isArray(message.meta?.tool_calls) ? message.meta.tool_calls : []
  const cliEvents = Array.isArray(message.meta?.cli_events) ? message.meta.cli_events : []
  const kind = message.kind || 'message'
  const isTaskPlan = kind === 'task_plan'
  const isNote = kind === 'note'
  const [collapsed, setCollapsed] = useState(Boolean(defaultCollapsed))
  // Reasoning is mid-stream when we have think text but the visible body has not started yet.
  const reasoningStreaming = !isUser && !visibleContent && Boolean(reasoning)

  useEffect(() => {
    setCollapsed(Boolean(defaultCollapsed))
  }, [message.id, defaultCollapsed])

  if (isTaskPlan) return null

  // Structured PM notices (summary / decision / failure / rework / cutoff)
  // render as purpose-built cards inline in the chat stream, without the
  // standard agent-bubble chrome (avatar, sender label, fold/collapse).
  // Falls through to the legacy text bubble below when meta is missing or
  // intentionally left as plain Markdown, such as plan_analysis.
  if (isNote && canRenderPMNote(message.meta)) {
    const subtype = message.meta.subtype
    const isInline = subtype === 'decision' || subtype === 'failure' || subtype === 'rework' || subtype === 'cutoff'
    return (
      <div id={`message-${message.id}`} className={`px-6 ${isInline ? 'py-1' : 'py-2.5'} scroll-mt-20`}>
        <div className="mx-auto w-full max-w-[840px]">
          <PMNoteCard
            message={message}
            onOpenArtifact={onOpenArtifact}
            availableArtifacts={availableArtifacts}
          />
        </div>
      </div>
    )
  }

  if (!isUser) {
    const collapsePreview = (visibleContent || reasoning || '').replace(/\s+/g, ' ').trim()
    const displaySender = isNote ? 'PM 调度器' : sender
    const displayAvatar = isNote ? '🤖' : avatar
    const visualKey = agentVisualKey(isNote ? 'PM 调度器' : sender)
    const status = inferMessageStatus({ content: visibleContent, taskStatus, artifact, deployment, reasoningStreaming, messageStreaming })
    const role = isNote ? '调度与复盘' : agentTaskRole(message)
    const streaming = status === 'running'
    const canToggle = Boolean(foldable || defaultCollapsed)
    const showCollapsedBody = canToggle && collapsed
    const foldBody = (
      <>
        <CliTranscriptRows events={cliEvents} className={visibleContent || reasoning || toolCalls.length ? 'mb-1.5' : ''} />
        <ToolUseRows calls={toolCalls} className={visibleContent || reasoning ? 'mb-1.5' : ''} />

        {(reasoning || reasoningStreaming) && (
          <ReasoningPanel reasoning={reasoning} streaming={reasoningStreaming} />
        )}

        {replySnapshot && <ReplyPreview snapshot={replySnapshot} isUser={false} onJump={onJumpToMessage} />}

        {visibleContent && (
          <div className="text-[#1F1D1B]">
            <MarkdownMessage content={visibleContent} isUser={false} />
          </div>
        )}
      </>
    )

    return (
      <div id={`message-${message.id}`} className="group/message px-6 py-3 scroll-mt-20">
        <div className="mx-auto flex w-full max-w-[840px] items-start gap-2.5">
          <div className="relative mt-3 h-8 w-8 shrink-0">
            <span
              className="flex h-8 w-8 items-center justify-center rounded-full border border-[#ECE9E4] text-[17px]"
              style={{ backgroundColor: AGENT_AVATAR_BG[visualKey] }}
            >
              <span className="leading-none">{displayAvatar}</span>
            </span>
            <span className={`absolute -bottom-0.5 -right-0.5 h-[11px] w-[11px] rounded-full border-2 border-[#FAFAF9] ${statusBadgeClass(status)}`} />
          </div>

          <div className="min-w-0 flex-1 border-t border-[#E8E3DD] pt-2.5">
            <div className="mb-2 flex items-center justify-between gap-3">
              <button
                type="button"
                disabled={!canToggle}
                onClick={() => canToggle && setCollapsed(value => !value)}
                className={`flex min-w-0 items-center gap-1.5 text-left text-[12px] leading-5 ${canToggle ? 'cursor-pointer hover:text-[#6B6660]' : 'cursor-default'}`}
                title={showCollapsedBody ? collapsePreview : undefined}
              >
                {streaming && <Loader2 size={13} className="shrink-0 animate-spin text-[#C96442]" />}
                <span className={`shrink-0 font-medium ${transcriptStatusClass(status, streaming)}`}>
                  {transcriptStatusLabel(status, streaming)}
                </span>
                <span className="shrink-0 text-[#9A938B]">·</span>
                <span className="min-w-0 truncate font-medium text-[#6B6660]">{displaySender}</span>
                {role && (
                  <>
                    <span className="font-normal text-[#9A938B]">·</span>
                    <span className="min-w-0 truncate font-normal text-[#9A938B]">{role}</span>
                  </>
                )}
                {canToggle && (
                  showCollapsedBody
                    ? <ChevronRight size={13} className="shrink-0 text-[#9A938B]" />
                    : <ChevronDown size={13} className="shrink-0 text-[#9A938B]" />
                )}
              </button>

              <div className="flex shrink-0 items-center gap-1 opacity-0 transition-opacity group-hover/message:opacity-100">
                {!showCollapsedBody && (
                  <>
                    <button
                      type="button"
                      onClick={() => onReply?.(message)}
                      className="rounded-md p-1 text-[#9A938B] hover:bg-[#F6F4F1] hover:text-[#6B6660]"
                      title="回复"
                    >
                      <Quote size={13} />
                    </button>
                    <button
                      type="button"
                      onClick={() => onTogglePin?.(message)}
                      className={`rounded-md p-1 hover:bg-[#F6F4F1] ${pinned ? 'text-[#1F1D1B]' : 'text-[#9A938B] hover:text-[#6B6660]'}`}
                      title={pinned ? '取消 Pin' : 'Pin'}
                    >
                      {pinned ? <PinOff size={13} /> : <Pin size={13} />}
                    </button>
                    {!isNote && (
                      <button
                        type="button"
                        onClick={() => onRegenerate?.(message)}
                        className="rounded-md p-1 text-[#9A938B] hover:bg-[#F6F4F1] hover:text-[#6B6660]"
                        title="重新生成"
                      >
                        <RotateCcw size={13} />
                      </button>
                    )}
                    <CopyButton text={() => messagePlainText(message)} title="复制消息" />
                  </>
                )}
              </div>
            </div>

            {showCollapsedBody ? (
              <button
                type="button"
                onClick={() => setCollapsed(false)}
                className="block max-w-full truncate py-1 text-left text-[13px] text-[#9A938B] hover:text-[#6B6660]"
              >
                {collapsePreview || (streaming ? '等待输出...' : '暂无预览')}
              </button>
            ) : (
              <div className="space-y-2 text-[15px] leading-7">
                {foldBody}
                <ArtifactChangeSummaryRows artifacts={artifacts} />
                {taskStatus && <TaskStatusCard status={taskStatus} />}
                {artifacts.filter(item => shouldShowInlineArtifact(item, message, visibleContent)).map((item, index) => (
                  <ArtifactCard
                    key={item.id || `${item.title || item.type}-${index}`}
                    artifact={item}
                    messageContent={visibleContent}
                    hideDuplicateCodePreview={Boolean(message.taskId)}
                    onOpen={() => onOpenArtifact(item)}
                  />
                ))}
                {deployment && !(deployment.inline || !deployment.url) && (
                  <DeploymentCard deployment={deployment} onOpen={() => onOpenPreview(deployment)} />
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div id={`message-${message.id}`} className="group/message px-6 py-2 scroll-mt-20">
      <div className="mx-auto flex w-full max-w-[840px] flex-row-reverse items-start gap-2.5">
        <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-[#ECE9E4] bg-[#E6E9F0] text-[15px] text-[#1F1D1B]">
          <span className="leading-none">{avatar}</span>
        </div>

        <div className="flex max-w-[640px] flex-col items-end space-y-1.5">

          <AttachmentList attachments={attachments} isUser={isUser} />

          <div className="flex flex-row-reverse items-center gap-1 opacity-0 transition-opacity group-hover/message:opacity-100">
            <button
              type="button"
              onClick={() => onReply?.(message)}
              className="rounded-md p-1 text-[#9A938B] hover:bg-white hover:text-[#6B6660]"
              title="回复"
            >
              <Quote size={13} />
            </button>
            <button
              type="button"
              onClick={() => onTogglePin?.(message)}
              className={`rounded-md p-1 hover:bg-white ${pinned ? 'text-[#1F1D1B]' : 'text-[#9A938B] hover:text-[#6B6660]'}`}
              title={pinned ? '取消 Pin' : 'Pin'}
            >
              {pinned ? <PinOff size={13} /> : <Pin size={13} />}
            </button>
            <button
              type="button"
              onClick={() => onEdit?.(message)}
              className="rounded-md p-1 text-[#9A938B] hover:bg-white hover:text-[#6B6660]"
              title="编辑并重新发送"
            >
              <Edit3 size={13} />
            </button>
            <button
              type="button"
              onClick={() => onResend?.(message)}
              className="rounded-md p-1 text-[#9A938B] hover:bg-white hover:text-[#6B6660]"
              title="重新发送"
            >
              <RotateCcw size={13} />
            </button>
            <CopyButton text={() => messagePlainText(message)} title="复制消息" />
          </div>

          {replySnapshot && <ReplyPreview snapshot={replySnapshot} isUser={isUser} onJump={onJumpToMessage} />}

          {visibleContent && (
            <div className="rounded-[14px] bg-[#ECEAE6] px-3.5 py-2.5 text-[14px] leading-6 text-[#1F1D1B]">
              <MarkdownMessage content={visibleContent} isUser={isUser} />
            </div>
          )}

          <CliTranscriptRows events={cliEvents} className={visibleContent || toolCalls.length ? 'self-stretch' : ''} />
          <ToolUseRows calls={toolCalls} className={visibleContent ? 'self-stretch' : ''} />
          <ArtifactChangeSummaryRows artifacts={artifacts} className="self-stretch" />
          {taskStatus && <TaskStatusCard status={taskStatus} />}
          {artifacts.filter(item => shouldShowInlineArtifact(item, message, visibleContent)).map((item, index) => (
            <ArtifactCard
              key={item.id || `${item.title || item.type}-${index}`}
              artifact={item}
              messageContent={visibleContent}
              hideDuplicateCodePreview={Boolean(message.taskId)}
              onOpen={() => onOpenArtifact(item)}
            />
          ))}
          {deployment && !(deployment.inline || !deployment.url) && (
            <DeploymentCard deployment={deployment} onOpen={() => onOpenPreview(deployment)} />
          )}
        </div>
      </div>
    </div>
  )
}

export default memo(MessageBubble)
