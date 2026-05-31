import { useEffect, useState } from 'react'
import { CheckCircle2, ChevronDown, ChevronRight, Circle, Code2, Download, ExternalLink, FileText, Globe2, Loader2, Maximize2, Pin, PinOff, Quote, RotateCcw } from 'lucide-react'
import MarkdownMessage from './MarkdownMessage'
import { HtmlThumbnail } from '../artifacts/HtmlPreview'
import CopyButton from './CopyButton'
import ReasoningPanel from './ReasoningPanel'
import NoteBubble from './NoteBubble'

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

function ArtifactOperationRow({ status }) {
  const action = status?.action || (status?.artifactType === 'diff' ? '正在修改' : '正在创建')
  const filename = status?.filename || '产物'
  const additions = Number(status?.additions || 0)
  const deletions = Number(status?.deletions || 0)

  return (
    <div className="flex items-center gap-2 px-1 py-1 text-[13px] leading-5 text-slate-400">
      <Loader2 size={14} className="shrink-0 animate-spin text-slate-400" />
      <span className="shrink-0">{action}</span>
      <span className="min-w-0 truncate font-medium text-[#3370ff]">{filename}</span>
      <span className="shrink-0 font-medium text-emerald-600">+{additions}</span>
      <span className="shrink-0 font-medium text-red-500">-{deletions}</span>
    </div>
  )
}

function artifactItems(artifact) {
  if (!artifact) return []
  if (artifact.type === 'collection' && Array.isArray(artifact.items)) return artifact.items
  return [artifact]
}

function artifactBody(artifact) {
  return artifact.code || artifact.content || ''
}

function artifactIcon(type) {
  if (type === 'html') return Globe2
  if (type === 'file') return FileText
  return Code2
}

function artifactActionLabel(type) {
  if (type === 'diff') return '查看 Diff'
  if (type === 'html') return '打开预览'
  if (type === 'file') return '查看附件'
  return '查看源码'
}

function downloadFilenameFor(artifact) {
  const explicit = (artifact.filename || '').trim()
  if (explicit) return explicit
  const base = (artifact.title || 'agenthub-artifact').trim() || 'agenthub-artifact'
  if (artifact.type === 'html') {
    return /\.html?$/i.test(base) ? base : `${base.replace(/\.[^./\\]+$/, '')}.html`
  }
  return base.includes('.') ? base : `${base}.txt`
}

function downloadArtifact(artifact) {
  const body = artifactBody(artifact)
  const filename = downloadFilenameFor(artifact)
  const defaultMime = artifact.type === 'html' ? 'text/html;charset=utf-8' : 'text/plain;charset=utf-8'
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

function ArtifactCard({ artifact, onOpen }) {
  const Icon = artifactIcon(artifact.type)
  const body = artifactBody(artifact)
  const isHtml = artifact.type === 'html'
  const lines = body.split('\n').slice(0, 8)
  const canDownload = artifact.type === 'file' || artifact.type === 'html'

  return (
    <div className="bg-[#f8f9fb] border border-[#dee0e3] rounded-xl overflow-hidden shadow-sm min-w-[320px] max-w-full">
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#dee0e3] bg-white/60">
        <div className="flex items-center gap-2 min-w-0">
          <Icon size={14} className="text-slate-500 shrink-0" />
          <span className="text-[12px] font-medium text-slate-600 truncate">{artifact.title || '未命名产物'}</span>
        </div>
        <span className="text-[10px] px-1.5 py-0.5 rounded-md bg-slate-100 text-slate-500 uppercase font-medium shrink-0 ml-2">
          {artifact.type}
        </span>
      </div>

      {isHtml ? (
        <HtmlThumbnail code={body} title={artifact.title} onClick={onOpen} />
      ) : (
        <pre className="px-4 py-3 text-[12px] text-slate-500 font-mono leading-5 overflow-hidden max-h-[140px] select-none">
          {body ? (
            <>
              {lines.map((line, i) => (
                <div key={i} className="flex">
                  <span className="text-slate-300 w-7 text-right mr-3 shrink-0 select-none">{i + 1}</span>
                  <span className="truncate">{line || ' '}</span>
                </div>
              ))}
              {body.split('\n').length > 8 && <span className="text-slate-400">...</span>}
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
          {artifactActionLabel(artifact.type)}
        </button>
        {body && (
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
        <span className="text-[11px] text-slate-400 truncate">{artifact.filename || ''}</span>
      </div>
    </div>
  )
}

function messagePlainText(message) {
  return [
    message?.content || '',
    ...(artifactItems(message?.artifact).map(item => artifactBody(item))),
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
              ? 'bg-[#3370ff]/10 border-white/20 text-white hover:bg-[#3370ff]/20'
              : 'bg-white border-[#dee0e3] text-slate-700 hover:bg-slate-50 shadow-sm'
          }`}
        >
          <FileText size={16} className={isUser ? 'text-white/80 shrink-0' : 'text-slate-400 shrink-0'} />
          <div className="min-w-0 flex-1">
            <div className="text-[12px] font-medium truncate">{f.filename}</div>
            <div className={`text-[10px] ${isUser ? 'text-white/70' : 'text-slate-400'}`}>
              {formatAttachmentSize(f.size)}{f.mime ? ` · ${f.mime}` : ''}
            </div>
          </div>
          <Download size={13} className={isUser ? 'text-white/70 shrink-0' : 'text-slate-400 shrink-0'} />
        </a>
      ))}
    </div>
  )
}

export default function MessageBubble({
  message,
  defaultCollapsed = false,
  onOpenArtifact,
  onOpenPreview,
  onReply,
  onTogglePin,
  onRegenerate,
  onJumpToMessage,
}) {
  const { sender, avatar, content, isUser, taskStatus, artifact, deployment, attachments, reasoning, replySnapshot, pinned } = message
  const artifacts = artifactItems(artifact)
  const kind = message.kind || 'message'
  const isSystemKind = kind === 'task_plan' || kind === 'note'
  const [collapsed, setCollapsed] = useState(Boolean(defaultCollapsed))
  // Reasoning is mid-stream when we have think text but the visible body has not started yet.
  const reasoningStreaming = !isUser && !content && Boolean(reasoning)

  useEffect(() => {
    setCollapsed(Boolean(defaultCollapsed))
  }, [message.id, defaultCollapsed])

  if (isSystemKind) {
    return (
      <div id={`message-${message.id}`} className="group/message px-5 py-1 scroll-mt-20">
        <div className="ml-[38px] max-w-[72%]">
          {kind === 'task_plan' && null}
          {kind === 'note' && <NoteBubble content={content} />}
        </div>
      </div>
    )
  }

  if (!isUser) {
    const collapsePreview = (content || reasoning || '').replace(/\s+/g, ' ').trim()
    const showCollapsedBody = defaultCollapsed && collapsed

    return (
      <div id={`message-${message.id}`} className="group/message px-6 py-3 scroll-mt-20">
        <div className="mx-auto flex max-w-[840px] gap-3">
          <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[#ececec] bg-white text-[16px] shadow-sm">
            <span className="leading-none">{avatar}</span>
          </div>

          <div className="min-w-0 flex-1 space-y-3">
            <div className="flex items-center gap-2 text-[12px] font-medium text-slate-500">
              <span>{sender}</span>
              {defaultCollapsed && (
                <button
                  type="button"
                  onClick={() => setCollapsed(value => !value)}
                  className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                >
                  {collapsed ? <ChevronRight size={12} /> : <ChevronDown size={12} />}
                  {collapsed ? '展开' : '收起'}
                </button>
              )}
            </div>

            {showCollapsedBody && (
              <button
                type="button"
                onClick={() => setCollapsed(false)}
                className="flex w-full max-w-[760px] items-center gap-2 rounded-lg border border-[#ececec] bg-white px-3 py-2 text-left text-[13px] leading-5 text-slate-500 hover:bg-[#f8f9fb]"
              >
                <ChevronRight size={14} className="shrink-0 text-slate-400" />
                <span className="line-clamp-2">
                  {collapsePreview || (reasoningStreaming ? '正在思考...' : '已折叠该成员回复')}
                </span>
              </button>
            )}

            {!showCollapsedBody && (reasoning || reasoningStreaming) && (
              <ReasoningPanel reasoning={reasoning} streaming={reasoningStreaming} />
            )}

            {!showCollapsedBody && replySnapshot && <ReplyPreview snapshot={replySnapshot} isUser={false} onJump={onJumpToMessage} />}

            {!showCollapsedBody && content && (
              <div className="text-[15px] leading-7 text-[#1f1f1f]">
                <MarkdownMessage content={content} isUser={false} />
              </div>
            )}

            {!showCollapsedBody && <div className="flex items-center gap-1 opacity-0 transition-opacity group-hover/message:opacity-100">
              <button
                type="button"
                onClick={() => onReply?.(message)}
                className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                title="回复"
              >
                <Quote size={13} />
              </button>
              <button
                type="button"
                onClick={() => onTogglePin?.(message)}
                className={`rounded-md p-1 hover:bg-slate-100 ${pinned ? 'text-slate-700' : 'text-slate-400 hover:text-slate-600'}`}
                title={pinned ? '取消 Pin' : 'Pin'}
              >
                {pinned ? <PinOff size={13} /> : <Pin size={13} />}
              </button>
              <button
                type="button"
                onClick={() => onRegenerate?.(message)}
                className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                title="重新生成"
              >
                <RotateCcw size={13} />
              </button>
              <CopyButton text={() => messagePlainText(message)} title="复制消息" />
            </div>}

            {!showCollapsedBody && taskStatus && <TaskStatusCard status={taskStatus} />}
            {!showCollapsedBody && artifacts.map((item, index) => (
              <ArtifactCard
                key={item.id || `${item.title || item.type}-${index}`}
                artifact={item}
                onOpen={() => onOpenArtifact(item)}
              />
            ))}
            {!showCollapsedBody && deployment && !(deployment.inline || !deployment.url) && (
              <DeploymentCard deployment={deployment} onOpen={() => onOpenPreview(deployment)} />
            )}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div id={`message-${message.id}`} className="group/message flex flex-row-reverse gap-2.5 px-6 py-2 scroll-mt-20">
      <div className={`w-7 h-7 rounded-lg flex items-center justify-center text-[15px] shrink-0 mt-0.5 ${
        isUser
          ? 'bg-[#3370ff] text-white shadow-sm'
          : 'bg-white border border-[#dee0e3] shadow-sm'
      }`}>
        <span className="leading-none">{avatar}</span>
      </div>

      <div className="flex max-w-[640px] flex-col items-end space-y-1.5">

        <AttachmentList attachments={attachments} isUser={isUser} />

        <div className="flex flex-row-reverse items-center gap-1 opacity-0 transition-opacity group-hover/message:opacity-100">
          <button
            type="button"
            onClick={() => onReply?.(message)}
            className="rounded-md p-1 text-slate-400 hover:bg-white hover:text-[#3370ff]"
            title="回复"
          >
            <Quote size={13} />
          </button>
          <button
            type="button"
            onClick={() => onTogglePin?.(message)}
            className={`rounded-md p-1 hover:bg-white ${pinned ? 'text-[#3370ff]' : 'text-slate-400 hover:text-[#3370ff]'}`}
            title={pinned ? '取消 Pin' : 'Pin'}
          >
            {pinned ? <PinOff size={13} /> : <Pin size={13} />}
          </button>
          {!isUser && (
            <button
              type="button"
              onClick={() => onRegenerate?.(message)}
              className="rounded-md p-1 text-slate-400 hover:bg-white hover:text-[#3370ff]"
              title="重新生成"
            >
              <RotateCcw size={13} />
            </button>
          )}
          <CopyButton text={() => messagePlainText(message)} title="复制消息" />
        </div>

        {replySnapshot && <ReplyPreview snapshot={replySnapshot} isUser={isUser} onJump={onJumpToMessage} />}

        {content && (
          <div className="rounded-[18px] bg-[#f4f4f5] px-4 py-2.5 text-[14px] leading-6 text-[#1f1f1f]">
            <MarkdownMessage content={content} isUser={isUser} />
          </div>
        )}

        {taskStatus && <TaskStatusCard status={taskStatus} />}
        {artifacts.map((item, index) => (
          <ArtifactCard
            key={item.id || `${item.title || item.type}-${index}`}
            artifact={item}
            onOpen={() => onOpenArtifact(item)}
          />
        ))}
        {deployment && !(deployment.inline || !deployment.url) && (
          <DeploymentCard deployment={deployment} onOpen={() => onOpenPreview(deployment)} />
        )}
      </div>
    </div>
  )
}
