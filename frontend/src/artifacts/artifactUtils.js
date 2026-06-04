export function artifactBody(artifact) {
  return artifact?.code || artifact?.content || ''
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
