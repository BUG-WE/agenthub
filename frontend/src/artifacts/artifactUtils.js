export function artifactBody(artifact) {
  return artifact?.code || artifact?.content || ''
}

export function artifactFileExtension(artifact) {
  const filename = String(artifact?.filename || artifact?.title || '').toLowerCase()
  const match = filename.match(/\.([a-z0-9]+)$/)
  return match ? match[1] : ''
}

export function artifactLooksHtml(artifact) {
  const type = String(artifact?.type || '').toLowerCase()
  if (type === 'html') return true
  const filename = String(artifact?.filename || artifact?.title || '').toLowerCase()
  if (filename.endsWith('.html') || filename.endsWith('.htm')) return true
  const head = artifactBody(artifact).slice(0, 512).trimStart().toLowerCase()
  return head.startsWith('<!doctype html') || head.startsWith('<html') || head.includes('<body')
}

export function artifactLooksDiff(artifact) {
  return String(artifact?.type || '').toLowerCase() === 'diff'
}

export function artifactPresentationPreview(artifact) {
  const preview = artifact?.preview
  if (!preview || preview.status !== 'ready' || !Array.isArray(preview.pages) || preview.pages.length === 0) {
    return null
  }
  return preview
}

const BINARY_EXTENSIONS = new Set([
  'doc',
  'docx',
  'ppt',
  'pptx',
  'xls',
  'xlsx',
  'pdf',
  'zip',
  'gz',
  'tar',
  '7z',
  'png',
  'jpg',
  'jpeg',
  'gif',
  'webp',
])

export function artifactIsBinaryAttachment(artifact) {
  if (!artifact || artifactLooksHtml(artifact) || artifactLooksDiff(artifact)) return false
  if (String(artifact.encoding || '').toLowerCase() === 'base64') return true
  const type = String(artifact.type || '').toLowerCase()
  const mimeType = String(artifact.mimeType || artifact.mime_type || '').toLowerCase()
  if (BINARY_EXTENSIONS.has(artifactFileExtension(artifact))) return true
  if (type !== 'file') return false
  if (!mimeType) return false
  return !mimeType.startsWith('text/')
    && !mimeType.includes('json')
    && !mimeType.includes('xml')
    && !mimeType.includes('javascript')
}

export function artifactSizeLabel(artifact) {
  let bytes = Number(artifact?.sizeBytes || artifact?.size_bytes || 0)
  if (!Number.isFinite(bytes) || bytes <= 0) {
    const body = artifactBody(artifact)
    if (String(artifact?.encoding || '').toLowerCase() === 'base64' && body) {
      bytes = Math.max(0, Math.floor(body.replace(/\s/g, '').length * 0.75))
    }
  }
  if (!Number.isFinite(bytes) || bytes <= 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}
