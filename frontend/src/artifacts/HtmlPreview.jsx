import { useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, Download, ExternalLink, Monitor, RotateCw, Smartphone, Tablet } from 'lucide-react'

const VIEWPORTS = {
  desktop: { label: '桌面', icon: Monitor, width: null },
  tablet: { label: '平板', icon: Tablet, width: 768 },
  mobile: { label: '手机', icon: Smartphone, width: 390 },
}

const SANDBOX = 'allow-forms allow-modals allow-popups allow-scripts'

function buildSrcDoc(rawCode) {
  const code = rawCode || '<!doctype html><html><body></body></html>'
  // Inject a tiny error reporter so we can surface runtime errors in the toolbar.
  const reporter = `
<script>
(function(){
  function send(payload){
    try { parent.postMessage({ __agenthubPreview: true, ...payload }, '*'); } catch(_) {}
  }
  window.addEventListener('error', function(e){
    send({ kind: 'error', message: e.message || String(e.error || 'Script error') });
  });
  window.addEventListener('unhandledrejection', function(e){
    var reason = e.reason && (e.reason.message || e.reason.toString()) || 'Unhandled rejection';
    send({ kind: 'error', message: reason });
  });
  window.addEventListener('load', function(){ send({ kind: 'ready' }); });
})();
<\/script>`
  if (/<\/body>/i.test(code)) return code.replace(/<\/body>/i, `${reporter}</body>`)
  if (/<\/html>/i.test(code)) return code.replace(/<\/html>/i, `${reporter}</html>`)
  return code + reporter
}

function ensureHtmlFilename(filename, title) {
  const base = (filename || title || 'preview').trim() || 'preview'
  return /\.html?$/i.test(base) ? base : `${base.replace(/\.[^./\\]+$/, '')}.html`
}

export default function HtmlPreview({ code, title, filename, compact = false, className = '' }) {
  const [viewport, setViewport] = useState('desktop')
  const [reloadKey, setReloadKey] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const blobUrlRef = useRef(null)

  const srcDoc = useMemo(() => buildSrcDoc(code), [code])

  useEffect(() => {
    setLoading(true)
    setError(null)
  }, [reloadKey, srcDoc])

  useEffect(() => {
    function onMessage(event) {
      const data = event.data
      if (!data || typeof data !== 'object' || data.__agenthubPreview !== true) return
      if (data.kind === 'ready') setLoading(false)
      if (data.kind === 'error') setError(data.message || '页面运行时错误')
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [])

  useEffect(() => {
    return () => {
      if (blobUrlRef.current) {
        URL.revokeObjectURL(blobUrlRef.current)
        blobUrlRef.current = null
      }
    }
  }, [])

  const handleOpenExternal = () => {
    if (blobUrlRef.current) {
      URL.revokeObjectURL(blobUrlRef.current)
      blobUrlRef.current = null
    }
    const blob = new Blob([code || ''], { type: 'text/html;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    blobUrlRef.current = url
    window.open(url, '_blank', 'noopener,noreferrer')
  }

  const handleDownload = () => {
    const blob = new Blob([code || ''], { type: 'text/html;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = ensureHtmlFilename(filename, title)
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  }

  const activeViewport = VIEWPORTS[viewport]
  const frameWidth = activeViewport.width
  const frameStyle = frameWidth ? { width: `${frameWidth}px`, maxWidth: '100%' } : { width: '100%' }

  return (
    <div className={`flex flex-col h-full bg-slate-100 ${className}`}>
      {!compact && (
        <div className="flex items-center justify-between gap-2 px-3 py-2 bg-white border-b border-[#dee0e3] shrink-0">
          <div className="inline-flex bg-[#f5f6f7] rounded-md p-0.5">
            {Object.entries(VIEWPORTS).map(([key, vp]) => {
              const Icon = vp.icon
              const active = viewport === key
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setViewport(key)}
                  title={vp.label}
                  className={`flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium transition-all ${
                    active ? 'bg-white text-slate-800 shadow-sm' : 'text-slate-500 hover:text-slate-700'
                  }`}
                >
                  <Icon size={12} />
                  {vp.label}
                </button>
              )
            })}
          </div>

          <div className="flex items-center gap-1">
            {error && (
              <span
                title={error}
                className="inline-flex items-center gap-1 text-[11px] text-red-600 bg-red-50 px-2 py-1 rounded max-w-[200px] truncate"
              >
                <AlertCircle size={12} />
                <span className="truncate">{error}</span>
              </span>
            )}
            <button
              type="button"
              onClick={() => setReloadKey(k => k + 1)}
              title="刷新"
              className="p-1.5 rounded hover:bg-slate-100 text-slate-500 hover:text-slate-700 transition-colors"
            >
              <RotateCw size={13} />
            </button>
            <button
              type="button"
              onClick={handleOpenExternal}
              title="在新窗口打开"
              className="p-1.5 rounded hover:bg-slate-100 text-slate-500 hover:text-slate-700 transition-colors"
            >
              <ExternalLink size={13} />
            </button>
            <button
              type="button"
              onClick={handleDownload}
              title="下载 HTML"
              className="p-1.5 rounded hover:bg-slate-100 text-slate-500 hover:text-slate-700 transition-colors"
            >
              <Download size={13} />
            </button>
          </div>
        </div>
      )}

      <div className="relative flex-1 overflow-auto flex items-start justify-center p-2">
        <div className="relative h-full bg-white shadow-sm rounded-md overflow-hidden" style={frameStyle}>
          {loading && !compact && (
            <div className="absolute top-2 right-2 z-10 text-[10px] text-slate-400 bg-white/80 px-2 py-0.5 rounded font-mono">
              loading...
            </div>
          )}
          <iframe
            key={reloadKey}
            title={title || 'HTML Preview'}
            sandbox={SANDBOX}
            srcDoc={srcDoc}
            onLoad={() => setLoading(false)}
            className="w-full h-full border-0 bg-white"
          />
        </div>
      </div>
    </div>
  )
}

export function HtmlThumbnail({ code, title, scale = 0.45, height = 180, onClick }) {
  const srcDoc = useMemo(() => buildSrcDoc(code), [code])
  // Render iframe at logical 1280x800 then scale down to fit the card.
  const baseWidth = 1280
  const baseHeight = Math.round(height / scale)

  return (
    <div
      className="relative w-full overflow-hidden bg-white border-y border-[#dee0e3]"
      style={{ height: `${height}px` }}
      role={onClick ? 'button' : undefined}
      tabIndex={onClick ? 0 : undefined}
      onClick={onClick}
      onKeyDown={onClick ? e => { if (e.key === 'Enter') onClick() } : undefined}
    >
      <iframe
        title={title || 'HTML Thumbnail'}
        sandbox={SANDBOX}
        srcDoc={srcDoc}
        aria-hidden="true"
        tabIndex={-1}
        className="border-0 bg-white"
        style={{
          width: `${baseWidth}px`,
          height: `${baseHeight}px`,
          transform: `scale(${scale})`,
          transformOrigin: 'top left',
          pointerEvents: 'none',
        }}
      />
      {onClick && (
        <div className="absolute inset-0 bg-transparent hover:bg-slate-900/5 transition-colors" />
      )}
    </div>
  )
}
