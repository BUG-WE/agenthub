import { useRef, useState } from 'react'
import { FileText, Image as ImageIcon, Loader2, Paperclip, X } from 'lucide-react'
import { uploadAttachment } from '../api'

const MAX_BYTES = 25 * 1024 * 1024 // matches backend limit

function formatSize(bytes) {
  if (!bytes) return ''
  if (bytes < 1024) return `${bytes}B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)}KB`
  return `${(bytes / 1024 / 1024).toFixed(1)}MB`
}

/**
 * Two trigger buttons (📎 file, 🖼 image) plus a strip of preview chips showing
 * each pending attachment. Uploads happen immediately on selection so by the
 * time the user clicks Send we already have backend descriptors to attach.
 */
export default function AttachmentPicker({ attachments, onChange, disabled = false }) {
  const fileInputRef = useRef(null)
  const imageInputRef = useRef(null)
  const [uploadingCount, setUploadingCount] = useState(0)
  const [error, setError] = useState(null)

  const isUploading = uploadingCount > 0

  const handleFiles = async (fileList) => {
    if (!fileList || fileList.length === 0) return
    const files = Array.from(fileList)

    // Validate sizes locally before hitting the network.
    for (const file of files) {
      if (file.size > MAX_BYTES) {
        setError(`${file.name} 超过 25MB 限制`)
        return
      }
    }
    setError(null)

    setUploadingCount(c => c + files.length)
    const results = await Promise.allSettled(files.map(file => uploadAttachment(file)))
    setUploadingCount(c => c - files.length)

    const added = []
    const failures = []
    results.forEach((r, i) => {
      if (r.status === 'fulfilled') added.push(r.value)
      else failures.push(`${files[i].name}: ${r.reason?.message || '上传失败'}`)
    })
    if (added.length) onChange([...(attachments || []), ...added])
    if (failures.length) setError(failures.join('\n'))
  }

  const handleRemove = (id) => {
    onChange((attachments || []).filter(a => a.id !== id))
  }

  return (
    <div>
      <input
        ref={fileInputRef}
        type="file"
        multiple
        className="hidden"
        onChange={e => { handleFiles(e.target.files); e.target.value = '' }}
      />
      <input
        ref={imageInputRef}
        type="file"
        accept="image/*"
        multiple
        className="hidden"
        onChange={e => { handleFiles(e.target.files); e.target.value = '' }}
      />

      {attachments && attachments.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-2">
          {attachments.map(item => (
            <AttachmentChip key={item.id} item={item} onRemove={() => handleRemove(item.id)} disabled={disabled} />
          ))}
          {isUploading && (
            <div className="flex items-center gap-1.5 px-2 py-1 rounded-lg bg-slate-100 text-slate-500 text-[11px]">
              <Loader2 size={12} className="animate-spin" />
              上传中…
            </div>
          )}
        </div>
      )}

      {!attachments?.length && isUploading && (
        <div className="flex items-center gap-1.5 px-2 py-1 mb-2 rounded-lg bg-slate-100 text-slate-500 text-[11px] w-fit">
          <Loader2 size={12} className="animate-spin" />
          上传中…
        </div>
      )}

      {error && (
        <div className="text-[11px] text-red-500 mb-1 whitespace-pre-line">{error}</div>
      )}

      <div className="flex items-center gap-0.5">
        <button
          type="button"
          onClick={() => imageInputRef.current?.click()}
          disabled={disabled}
          title="添加图片"
          className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <ImageIcon size={16} />
        </button>
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          disabled={disabled}
          title="添加文件"
          className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <Paperclip size={16} />
        </button>
      </div>
    </div>
  )
}

function AttachmentChip({ item, onRemove, disabled }) {
  const isImage = item.kind === 'image' || (item.mime || '').startsWith('image/')

  if (isImage) {
    return (
      <div className="relative group rounded-lg overflow-hidden border border-[#dee0e3] bg-white">
        <img
          src={item.url}
          alt={item.filename}
          className="h-16 w-16 object-cover"
          loading="lazy"
        />
        <button
          type="button"
          onClick={onRemove}
          disabled={disabled}
          className="absolute top-0.5 right-0.5 p-0.5 rounded-full bg-slate-900/70 text-white hover:bg-slate-900 opacity-0 group-hover:opacity-100 transition-opacity"
          title="移除"
        >
          <X size={11} />
        </button>
      </div>
    )
  }

  return (
    <div className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-white border border-[#dee0e3] max-w-[200px]">
      <FileText size={14} className="text-slate-400 shrink-0" />
      <div className="min-w-0 flex-1">
        <div className="text-[12px] text-slate-700 truncate" title={item.filename}>{item.filename}</div>
        <div className="text-[10px] text-slate-400">{formatSize(item.size)}</div>
      </div>
      <button
        type="button"
        onClick={onRemove}
        disabled={disabled}
        className="text-slate-400 hover:text-slate-700 transition-colors"
        title="移除"
      >
        <X size={12} />
      </button>
    </div>
  )
}

// Exported helper so ChatPanel's onPaste handler can share the same upload path.
export async function uploadFilesAsAttachments(fileList) {
  const files = Array.from(fileList || []).filter(f => f.size <= MAX_BYTES)
  if (!files.length) return []
  const results = await Promise.allSettled(files.map(file => uploadAttachment(file)))
  return results.filter(r => r.status === 'fulfilled').map(r => r.value)
}
