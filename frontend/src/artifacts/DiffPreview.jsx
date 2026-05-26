import { useMemo, useState } from 'react'
import { AlertTriangle, Check, CheckCircle2, Columns, Copy, Download, FileWarning, Loader2, Rows, Wand2 } from 'lucide-react'

/**
 * Parse a unified diff into a structured form for rendering and stats.
 * Supports multi-file diffs (separated by `diff --git`).
 * Each line in a hunk keeps its prefix (' ', '+', '-') and a `failed` flag
 * the backend may attach when reporting conflicts.
 */
export function parseUnifiedDiff(raw) {
  const text = raw || ''
  const lines = text.split('\n')
  const files = []
  let current = null
  let currentHunk = null

  const ensureFile = (oldPath, newPath) => {
    current = { oldPath: oldPath || '', newPath: newPath || '', hunks: [] }
    files.push(current)
    currentHunk = null
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]

    if (line.startsWith('diff --git ')) {
      const parts = line.split(/\s+/)
      const oldPath = (parts[2] || '').replace(/^a\//, '')
      const newPath = (parts[3] || '').replace(/^b\//, '')
      ensureFile(oldPath, newPath)
      continue
    }

    if (line.startsWith('--- ')) {
      const next = lines[i + 1]
      if (next && next.startsWith('+++ ')) {
        const oldPath = line.slice(4).trim().replace(/^a\//, '')
        const newPath = next.slice(4).trim().replace(/^b\//, '')
        if (!current || current.hunks.length > 0) {
          ensureFile(oldPath, newPath)
        } else {
          current.oldPath = oldPath
          current.newPath = newPath
        }
        i++ // skip +++ line
        continue
      }
    }

    if (line.startsWith('@@')) {
      if (!current) ensureFile('', '')
      const match = /@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(line)
      currentHunk = {
        header: line,
        oldStart: match ? Number(match[1]) : 0,
        oldCount: match ? Number(match[2] ?? 1) : 0,
        newStart: match ? Number(match[3]) : 0,
        newCount: match ? Number(match[4] ?? 1) : 0,
        lines: [],
        failed: false,
        reason: null,
      }
      current.hunks.push(currentHunk)
      continue
    }

    if (currentHunk && (line.startsWith('+') || line.startsWith('-') || line.startsWith(' '))) {
      currentHunk.lines.push(line)
    }
  }

  return files
}

export function diffStats(files) {
  let added = 0
  let removed = 0
  for (const f of files) {
    for (const h of f.hunks) {
      for (const l of h.lines) {
        if (l.startsWith('+')) added++
        else if (l.startsWith('-')) removed++
      }
    }
  }
  return { added, removed, files: files.length }
}

function StatusBanner({ status, error, failedHunks, hasRej, onDownloadRej }) {
  if (status === 'applied') {
    return (
      <div className="flex items-center gap-2 px-3 py-2 bg-emerald-50 border-b border-emerald-200 text-[12px] text-emerald-700">
        <CheckCircle2 size={14} />
        <span>已成功应用，新版本已插入会话</span>
      </div>
    )
  }
  if (status === 'no_base' || (error && !status)) {
    return (
      <div className="flex items-center gap-2 px-3 py-2 bg-amber-50 border-b border-amber-200 text-[12px] text-amber-700">
        <AlertTriangle size={14} />
        <span className="flex-1 truncate">{error || '未找到可应用的基础文件'}</span>
      </div>
    )
  }
  if (status === 'conflict' || status === 'partial') {
    const count = failedHunks?.length || 0
    return (
      <div className="flex items-center gap-2 px-3 py-2 bg-amber-50 border-b border-amber-200 text-[12px] text-amber-700">
        <FileWarning size={14} />
        <span className="flex-1 truncate">
          {count} 个 hunk 冲突{status === 'partial' ? '（部分成功）' : ''}，已在下方标黄
        </span>
        {hasRej && (
          <button
            type="button"
            onClick={onDownloadRej}
            className="px-2 py-0.5 rounded bg-white border border-amber-300 text-amber-700 hover:bg-amber-100 text-[11px] font-medium"
          >
            下载 .rej
          </button>
        )}
      </div>
    )
  }
  return null
}

function ensurePatchFilename(filename, title) {
  const base = (filename || title || 'patch').trim() || 'patch'
  return /\.(patch|diff)$/i.test(base) ? base : `${base.replace(/\.[^./\\]+$/, '')}.patch`
}

function classifyLine(line) {
  if (line.startsWith('+')) return 'add'
  if (line.startsWith('-')) return 'del'
  if (line.startsWith('@@')) return 'hunk'
  return 'ctx'
}

const LINE_STYLES = {
  add: { color: 'text-emerald-700', bg: 'bg-emerald-50' },
  del: { color: 'text-red-600', bg: 'bg-red-50' },
  hunk: { color: 'text-blue-600', bg: 'bg-blue-50' },
  ctx: { color: 'text-slate-600', bg: '' },
}

function UnifiedView({ files }) {
  return (
    <div className="font-mono text-[12px] leading-6 p-4 space-y-4">
      {files.map((file, fi) => (
        <div key={fi} className="border border-[#dee0e3] rounded-lg overflow-hidden bg-white">
          <div className="px-3 py-1.5 bg-slate-50 border-b border-[#dee0e3] text-[11px] text-slate-500 font-mono truncate">
            {file.newPath || file.oldPath || `file ${fi + 1}`}
          </div>
          {file.hunks.map((hunk, hi) => (
            <div key={hi} className={hunk.failed ? 'border-l-4 border-amber-400' : ''}>
              <div
                title={hunk.failed ? hunk.reason || '该 hunk 应用失败' : ''}
                className={`px-3 py-0.5 font-mono text-[11px] ${hunk.failed ? 'bg-amber-50 text-amber-700' : 'bg-blue-50 text-blue-600'}`}
              >
                {hunk.failed ? '⚠ ' : ''}{hunk.header}
                {hunk.failed && hunk.reason && (
                  <span className="ml-2 text-[10px] text-amber-600">— {hunk.reason}</span>
                )}
              </div>
              {hunk.lines.map((line, li) => {
                const kind = classifyLine(line)
                const { color, bg } = LINE_STYLES[kind]
                return (
                  <div key={li} className={`${bg} px-3`}>
                    <span className="text-slate-300 w-8 inline-block text-right mr-3 select-none">{li + 1}</span>
                    <span className={color}>{line || ' '}</span>
                  </div>
                )
              })}
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

function SplitView({ files }) {
  // Build paired old/new line lists per hunk so they render side by side.
  // Pure additions get a blank slot on the left; pure deletions get a blank slot on the right;
  // unchanged context lines stay aligned.
  return (
    <div className="font-mono text-[12px] leading-6 p-4 space-y-4">
      {files.map((file, fi) => (
        <div key={fi} className="border border-[#dee0e3] rounded-lg overflow-hidden bg-white">
          <div className="px-3 py-1.5 bg-slate-50 border-b border-[#dee0e3] text-[11px] text-slate-500 font-mono truncate flex">
            <span className="flex-1 truncate">{file.oldPath || '(new)'} </span>
            <span className="flex-1 truncate">{file.newPath || '(deleted)'}</span>
          </div>
          {file.hunks.map((hunk, hi) => {
            const rows = pairHunkLines(hunk.lines)
            return (
              <div key={hi} className={hunk.failed ? 'border-l-4 border-amber-400' : ''}>
                <div
                  title={hunk.failed ? hunk.reason || '该 hunk 应用失败' : ''}
                  className={`px-3 py-0.5 font-mono text-[11px] ${hunk.failed ? 'bg-amber-50 text-amber-700' : 'bg-blue-50 text-blue-600'}`}
                >
                  {hunk.failed ? '⚠ ' : ''}{hunk.header}
                </div>
                <div className="grid grid-cols-2 divide-x divide-[#dee0e3]">
                  {rows.map((row, ri) => (
                    <SplitRow key={ri} row={row} />
                  ))}
                </div>
              </div>
            )
          })}
        </div>
      ))}
    </div>
  )
}

function SplitRow({ row }) {
  const [left, right] = row
  return (
    <>
      <SplitCell line={left} fallbackBg="bg-white" />
      <SplitCell line={right} fallbackBg="bg-white" />
    </>
  )
}

function SplitCell({ line, fallbackBg }) {
  if (line === null) return <div className={`${fallbackBg} px-3 py-0 select-none text-slate-300`}> </div>
  const kind = classifyLine(line)
  const { color, bg } = LINE_STYLES[kind]
  return (
    <div className={`${bg || fallbackBg} px-3 py-0`}>
      <span className={color}>{line || ' '}</span>
    </div>
  )
}

function pairHunkLines(lines) {
  // Greedy pairing: consecutive '-' runs pair with consecutive '+' runs.
  // Context lines (' ') align on both sides.
  const rows = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    if (line.startsWith(' ')) {
      rows.push([line, line])
      i++
      continue
    }
    const dels = []
    const adds = []
    while (i < lines.length && lines[i].startsWith('-')) {
      dels.push(lines[i])
      i++
    }
    while (i < lines.length && lines[i].startsWith('+')) {
      adds.push(lines[i])
      i++
    }
    const max = Math.max(dels.length, adds.length)
    for (let k = 0; k < max; k++) {
      rows.push([dels[k] ?? null, adds[k] ?? null])
    }
  }
  return rows
}

/**
 * @param {object} props
 * @param {string} props.code                    raw unified diff text
 * @param {string=} props.title
 * @param {string=} props.filename
 * @param {() => void=} props.onApply            triggers backend apply
 * @param {boolean=} props.canApply              whether a base artifact was detected
 * @param {string=} props.applyHint              short hint string (e.g. target filename)
 * @param {Array=} props.failedHunks             [{file, header, reason}] from backend
 */
export default function DiffPreview({
  code,
  title,
  filename,
  onApply,
  canApply = false,
  applyHint = '',
  failedHunks = null,
  status = null,        // 'applied' | 'partial' | 'conflict' | 'no_base' | null
  pending = false,
  error = null,
  rejText = '',
}) {
  const [view, setView] = useState('unified')
  const [copied, setCopied] = useState(false)

  const files = useMemo(() => {
    const parsed = parseUnifiedDiff(code)
    if (failedHunks && failedHunks.length > 0) {
      const failMap = new Map()
      for (const f of failedHunks) {
        failMap.set(`${f.file}::${f.header}`, f.reason || '上下文不匹配')
      }
      for (const f of parsed) {
        for (const h of f.hunks) {
          const key = `${f.newPath || f.oldPath}::${h.header}`
          if (failMap.has(key)) {
            h.failed = true
            h.reason = failMap.get(key)
          }
        }
      }
    }
    return parsed
  }, [code, failedHunks])

  const stats = useMemo(() => diffStats(files), [files])

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code || '')
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch (err) {
      console.error('Copy failed:', err)
    }
  }

  const handleDownload = () => {
    const blob = new Blob([code || ''], { type: 'text/x-patch;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = ensurePatchFilename(filename, title)
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  }

  const handleDownloadRej = () => {
    if (!rejText) return
    const rejName = ensurePatchFilename(filename, title).replace(/\.patch$/i, '.rej')
    const blob = new Blob([rejText], { type: 'text/x-patch;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = rejName
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="w-full h-full flex flex-col bg-slate-50">
      <div className="flex items-center justify-between gap-2 px-3 py-2 bg-white border-b border-[#dee0e3] shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <span className="inline-flex items-center gap-1 text-[11px] font-mono">
            <span className="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700">+{stats.added}</span>
            <span className="px-1.5 py-0.5 rounded bg-red-50 text-red-600">-{stats.removed}</span>
            {stats.files > 1 && (
              <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">{stats.files} files</span>
            )}
          </span>
          <div className="inline-flex bg-[#f5f6f7] rounded-md p-0.5">
            <button
              type="button"
              onClick={() => setView('unified')}
              title="统一视图"
              className={`flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium transition-all ${
                view === 'unified' ? 'bg-white text-slate-800 shadow-sm' : 'text-slate-500 hover:text-slate-700'
              }`}
            >
              <Rows size={12} />
              统一
            </button>
            <button
              type="button"
              onClick={() => setView('split')}
              title="并排视图"
              className={`flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium transition-all ${
                view === 'split' ? 'bg-white text-slate-800 shadow-sm' : 'text-slate-500 hover:text-slate-700'
              }`}
            >
              <Columns size={12} />
              并排
            </button>
          </div>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {onApply && (
            <button
              type="button"
              onClick={onApply}
              disabled={!canApply || pending}
              title={canApply ? `应用到 ${applyHint}` : '未找到可应用的基础文件'}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-[11px] font-medium transition-colors ${
                canApply && !pending
                  ? 'bg-[#3370ff] text-white hover:bg-[#2860e1]'
                  : 'bg-slate-100 text-slate-400 cursor-not-allowed'
              }`}
            >
              {pending ? <Loader2 size={12} className="animate-spin" /> : <Wand2 size={12} />}
              {pending ? '应用中…' : `一键应用${applyHint ? ` → ${applyHint}` : ''}`}
            </button>
          )}
          <button
            type="button"
            onClick={handleCopy}
            title="复制 diff"
            className="p-1.5 rounded hover:bg-slate-100 text-slate-500 hover:text-slate-700 transition-colors"
          >
            {copied ? <Check size={13} className="text-emerald-500" /> : <Copy size={13} />}
          </button>
          <button
            type="button"
            onClick={handleDownload}
            title="下载 .patch"
            className="p-1.5 rounded hover:bg-slate-100 text-slate-500 hover:text-slate-700 transition-colors"
          >
            <Download size={13} />
          </button>
        </div>
      </div>

      {(status || error) && (
        <StatusBanner
          status={status}
          error={error}
          failedHunks={failedHunks}
          hasRej={Boolean(rejText)}
          onDownloadRej={handleDownloadRej}
        />
      )}

      <div className="flex-1 overflow-auto">
        {files.length === 0 ? (
          <div className="p-6 text-[12px] text-slate-400 font-mono">无法解析 diff 内容</div>
        ) : view === 'unified' ? (
          <UnifiedView files={files} />
        ) : (
          <SplitView files={files} />
        )}
      </div>
    </div>
  )
}
