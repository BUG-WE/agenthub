import { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Download, FileCode2, FileText, Monitor, X } from 'lucide-react'
import HtmlPreview from './HtmlPreview'
import DiffPreview from './DiffPreview'
import { artifactBody, artifactIsBinaryAttachment, artifactPresentationPreview, artifactSizeLabel, artifactLooksDiff, artifactLooksHtml } from './artifactUtils'
import CopyButton from '../components/CopyButton'

function artifactLabel(artifact) {
  if (artifactLooksDiff(artifact)) return 'DIFF'
  if (artifactLooksHtml(artifact)) return 'HTML'
  if (artifact?.type === 'file') return 'FILE'
  return 'CODE'
}

function downloadArtifact(artifact, body) {
  const filename = artifact?.filename || artifact?.title || 'agenthub-artifact.txt'
  const mimeType = artifact?.mimeType || 'text/plain;charset=utf-8'
  const blob = artifact?.encoding === 'base64'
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

function PresentationPreview({ artifact, preview }) {
  const [pageIndex, setPageIndex] = useState(0)
  const pages = preview?.pages || []
  const page = pages[pageIndex] || pages[0]
  const pageCount = preview?.pageCount || pages.length

  useEffect(() => {
    setPageIndex(0)
  }, [artifact?.id])

  if (!page) return null

  const go = (delta) => {
    setPageIndex(current => {
      const next = current + delta
      if (next < 0) return 0
      if (next >= pages.length) return pages.length - 1
      return next
    })
  }

  return (
    <div className="flex h-full min-h-0 flex-col bg-slate-100">
      <div className="flex min-h-0 flex-1 items-center justify-center p-5">
        <div className="max-h-full w-full overflow-hidden rounded-xl border border-[#dee0e3] bg-white shadow-sm">
          <img
            src={`data:${page.mimeType || 'image/png'};base64,${page.content}`}
            alt={`${artifact?.filename || artifact?.title || 'presentation'} slide ${pageIndex + 1}`}
            className="block aspect-video h-auto max-h-full w-full object-contain"
          />
        </div>
      </div>
      <div className="flex items-center justify-between border-t border-[#dee0e3] bg-white px-4 py-3">
        <button
          type="button"
          onClick={() => go(-1)}
          disabled={pageIndex <= 0}
          className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12px] font-medium text-slate-600 transition-colors hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronLeft size={14} />
          上一页
        </button>
        <div className="text-[12px] text-slate-500">
          {pageIndex + 1} / {pageCount}
        </div>
        <button
          type="button"
          onClick={() => go(1)}
          disabled={pageIndex >= pages.length - 1}
          className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12px] font-medium text-slate-600 transition-colors hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40"
        >
          下一页
          <ChevronRight size={14} />
        </button>
      </div>
    </div>
  )
}

function PreviewPane({ artifact, code, applyContext }) {
  if (artifactLooksHtml(artifact)) {
    return (
      <HtmlPreview
        code={code}
        title={artifact.title || 'HTML Preview'}
        filename={artifact.filename}
      />
    )
  }

  if (artifact?.type === 'diff') {
    return (
      <DiffPreview
        code={code}
        title={artifact.title}
        filename={artifact.filename}
        canApply={Boolean(applyContext?.canApply)}
        applyHint={applyContext?.hint || ''}
        failedHunks={applyContext?.failedHunks || null}
        status={applyContext?.status || null}
        pending={Boolean(applyContext?.pending)}
        error={applyContext?.error || null}
        rejText={applyContext?.rejText || ''}
        onApply={applyContext?.onApply}
      />
    )
  }

  if (artifact?.type === 'file') {
    const binary = artifactIsBinaryAttachment(artifact)
    const sizeLabel = artifactSizeLabel(artifact)
    const presentationPreview = artifactPresentationPreview(artifact)
    if (presentationPreview) {
      return <PresentationPreview artifact={artifact} preview={presentationPreview} />
    }
    const previewReason = artifact?.preview?.status === 'unavailable' ? artifact.preview.reason : ''
    return (
      <div className="w-full h-full overflow-auto p-6">
        <div className="flex items-center justify-between gap-3 mb-4">
          <div className="flex items-center gap-2 min-w-0">
            <FileText size={16} className="text-slate-500 shrink-0" />
            <span className="text-sm font-medium text-slate-700 truncate">{artifact.filename || artifact.title}</span>
          </div>
          <button
            onClick={() => downloadArtifact(artifact, code)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-100 text-slate-600 text-[12px] font-medium hover:bg-slate-200 transition-colors"
          >
            <Download size={13} />
            下载
          </button>
        </div>
        {binary ? (
          <div className="rounded-xl border border-[#dee0e3] bg-slate-50 p-5">
            <div className="flex items-start gap-3">
              <FileText size={24} className="mt-0.5 shrink-0 text-slate-400" />
              <div className="min-w-0">
                <div className="text-sm font-medium text-slate-700 truncate">
                  {artifact.filename || artifact.title || '附件'}
                </div>
                <div className="mt-1 flex flex-wrap gap-2 text-[12px] text-slate-500">
                  {artifact.language && <span>{artifact.language}</span>}
                  {sizeLabel && <span>{sizeLabel}</span>}
                  {artifact.mimeType && <span>{artifact.mimeType}</span>}
                </div>
                <p className="mt-3 text-[13px] leading-6 text-slate-500">
                  {previewReason || '这是二进制附件，内容不在对话中展开。请下载后用本地应用查看。'}
                </p>
              </div>
            </div>
          </div>
        ) : (
          <pre className="text-[12px] text-slate-600 font-mono leading-6 whitespace-pre-wrap bg-slate-50 border border-[#dee0e3] rounded-lg p-4">
            {code || '附件内容为空'}
          </pre>
        )}
      </div>
    )
  }

  return (
    <pre className="w-full h-full overflow-auto p-6 text-[12px] text-slate-600 font-mono leading-6 whitespace-pre-wrap">
      {code || '暂无内容'}
    </pre>
  )
}

export default function ArtifactDrawer({ artifact, onClose, onUpdate, applyContext, initialTab = 'preview' }) {
  const [tab, setTab] = useState(initialTab)
  const [shown, setShown] = useState(artifact)
  const [code, setCode] = useState(artifactBody(artifact))
  const codeRef = useRef(null)
  const open = Boolean(artifact)
  const isBinary = artifactIsBinaryAttachment(shown)

  // Keep the last artifact mounted during the slide-out animation so its
  // content does not flash empty while the panel closes.
  useEffect(() => {
    if (artifact) setShown(artifact)
  }, [artifact])

  useEffect(() => {
    setCode(artifactBody(shown))
    setTab(artifactIsBinaryAttachment(shown) ? 'preview' : initialTab)
  }, [shown, initialTab])

  const handleSave = () => {
    const next = shown?.type === 'file'
      ? { ...shown, content: code, code }
      : { ...shown, code }
    if (onUpdate) onUpdate(next)
  }

  return (
    <div
      className={`flex h-screen min-h-0 shrink-0 flex-col overflow-hidden border-l border-[#dee0e3] bg-white shadow-2xl transition-[width,opacity] duration-200 ease-out ${
        open ? 'w-[50vw] max-w-[calc(100vw-280px)] pointer-events-auto opacity-100' : 'w-0 border-l-0 pointer-events-none opacity-0'
      }`}
    >
      <div className="flex h-full w-[50vw] max-w-[calc(100vw-280px)] min-h-0 flex-col">
      <div className="px-5 py-4 border-b border-[#dee0e3] flex items-center justify-between shrink-0">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <FileCode2 size={16} className="text-slate-500 shrink-0" />
            <h3 className="text-[14px] font-semibold text-slate-800 truncate">
              {shown?.title || '产物预览'}
            </h3>
          </div>
          {shown?.filename && (
            <p className="text-[11px] text-slate-400 mt-0.5 font-mono truncate">{shown.filename}</p>
          )}
        </div>
        <button
          onClick={onClose}
          className="p-2 rounded-lg hover:bg-slate-100 text-slate-400 hover:text-slate-600 transition-colors shrink-0"
        >
          <X size={16} />
        </button>
      </div>

      <div className="px-5 pt-3 pb-2 shrink-0">
        <div className="inline-flex bg-[#f5f6f7] rounded-lg p-0.5">
          <button
            onClick={() => setTab('preview')}
            className={`flex items-center gap-1.5 px-4 py-1.5 rounded-md text-[12px] font-medium transition-all ${
              tab === 'preview'
                ? 'bg-white text-slate-800 shadow-sm'
                : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            <Monitor size={13} />
            预览
          </button>
          {!isBinary && (
            <button
              onClick={() => setTab('editor')}
              className={`flex items-center gap-1.5 px-4 py-1.5 rounded-md text-[12px] font-medium transition-all ${
                tab === 'editor'
                  ? 'bg-white text-slate-800 shadow-sm'
                  : 'text-slate-500 hover:text-slate-700'
              }`}
            >
              <FileCode2 size={13} />
              编辑
            </button>
          )}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-hidden">
        {tab === 'preview' ? (
          artifactLooksHtml(shown) ? (
            <PreviewPane artifact={shown} code={code} applyContext={applyContext} />
          ) : (
            <div className="flex h-full min-h-0 flex-col bg-slate-50 p-4">
              <div className="flex items-center gap-1.5 px-4 py-2.5 bg-white rounded-t-xl border border-[#dee0e3] border-b-0">
                <span className="w-2.5 h-2.5 rounded-full bg-red-400" />
                <span className="w-2.5 h-2.5 rounded-full bg-amber-400" />
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-400" />
                <span className="ml-3 text-[10px] text-slate-400 font-mono">
                  {shown?.filename || 'agenthub-artifact'}
                </span>
              </div>
              <div className="min-h-0 flex-1 overflow-hidden rounded-b-xl border border-t-0 border-[#dee0e3] bg-white">
                <PreviewPane artifact={shown} code={code} applyContext={applyContext} />
              </div>
            </div>
          )
        ) : (
          <div className="flex h-full min-h-0 flex-col bg-slate-900">
            <div className="px-4 py-2 bg-slate-800 border-b border-slate-700 flex items-center gap-2">
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-700 text-slate-400 font-mono uppercase shrink-0">
                {artifactLabel(shown)}
              </span>
              <span className="text-[12px] text-slate-400 font-mono truncate flex-1 min-w-0">
                {shown?.filename || shown?.title || 'artifact.txt'}
              </span>
              <CopyButton
                text={code}
                variant="pill"
                size={11}
                label="复制"
                className="!py-0.5 !text-[10px] shrink-0"
              />
            </div>
            <textarea
              ref={codeRef}
              value={code}
              onChange={e => setCode(e.target.value)}
              spellCheck={false}
              className="flex-1 w-full p-5 font-mono text-[13px] text-slate-200 bg-slate-900 resize-none outline-none leading-6"
              placeholder="在此编辑产物内容..."
            />
            <div className="px-4 py-2.5 bg-slate-800 border-t border-slate-700 flex items-center justify-between">
              <span className="text-[11px] text-slate-500">
                {code.split('\n').length} 行
              </span>
              <button
                onClick={handleSave}
                className="px-4 py-1.5 rounded-lg bg-[#3370ff] hover:bg-[#2860e1] text-white text-[12px] font-medium transition-colors shadow-sm"
              >
                保存修改
              </button>
            </div>
          </div>
        )}
      </div>
      </div>
    </div>
  )
}
