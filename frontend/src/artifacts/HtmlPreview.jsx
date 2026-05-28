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
  // Inject before user scripts so sandbox-only failures (for example
  // localStorage access) do not stop the preview silently.
  const bootstrap = `
<script>
(function(){
  function send(payload){
    try { parent.postMessage({ __agenthubPreview: true, ...payload }, '*'); } catch(_) {}
  }
  function memoryStorage(){
    var store = Object.create(null);
    return {
      get length(){ return Object.keys(store).length; },
      key: function(index){ return Object.keys(store)[index] || null; },
      getItem: function(key){
        key = String(key);
        return Object.prototype.hasOwnProperty.call(store, key) ? store[key] : null;
      },
      setItem: function(key, value){ store[String(key)] = String(value); },
      removeItem: function(key){ delete store[String(key)]; },
      clear: function(){ store = Object.create(null); }
    };
  }
  function ensureStorage(name){
    try {
      var storage = window[name];
      var probe = '__agenthub_preview_probe__';
      storage.setItem(probe, '1');
      storage.removeItem(probe);
      return;
    } catch (_) {}
    try {
      Object.defineProperty(window, name, {
        configurable: true,
        value: memoryStorage()
      });
    } catch (_) {}
  }
  ensureStorage('localStorage');
  ensureStorage('sessionStorage');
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
  if (/<head(\s[^>]*)?>/i.test(code)) return code.replace(/<head(\s[^>]*)?>/i, match => `${match}${bootstrap}`)
  if (/<html(\s[^>]*)?>/i.test(code)) return code.replace(/<html(\s[^>]*)?>/i, match => `${match}<head>${bootstrap}</head>`)
  return bootstrap + code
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
  const iframeRef = useRef(null)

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

  const focusFrame = () => {
    const frame = iframeRef.current
    if (!frame) return
    try {
      frame.focus({ preventScroll: true })
    } catch (_) {
      frame.focus()
    }
    try {
      frame.contentWindow?.focus()
    } catch (_) {}
  }

  const handleFrameLoad = () => {
    setLoading(false)
    window.requestAnimationFrame(focusFrame)
  }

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
    <div className={`flex h-full min-h-0 flex-col bg-slate-100 ${className}`}>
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

      <div
        className="relative flex min-h-0 flex-1 items-start justify-center overflow-auto p-2"
        onMouseDown={focusFrame}
        onTouchStart={focusFrame}
      >
        <div className="relative h-full min-h-[360px] max-h-full overflow-hidden rounded-md bg-white shadow-sm" style={frameStyle}>
          {loading && !compact && (
            <div className="absolute top-2 right-2 z-10 text-[10px] text-slate-400 bg-white/80 px-2 py-0.5 rounded font-mono">
              loading...
            </div>
          )}
          <iframe
            ref={iframeRef}
            key={reloadKey}
            title={title || 'HTML Preview'}
            sandbox={SANDBOX}
            srcDoc={srcDoc}
            tabIndex={0}
            onLoad={handleFrameLoad}
            className="w-full h-full border-0 bg-white"
          />
        </div>
      </div>
    </div>
  )
}

export function HtmlThumbnail({ code, title, scale = 0.45, height = 180, onClick }) {
  const displayTitle = title || 'HTML Preview'

  return (
    <div
      className="relative w-full overflow-hidden border-y border-[#dee0e3] bg-slate-950"
      style={{ height: `${height}px` }}
      role={onClick ? 'button' : undefined}
      tabIndex={onClick ? 0 : undefined}
      onClick={onClick}
      onKeyDown={onClick ? e => { if (e.key === 'Enter') onClick() } : undefined}
    >
      <div className="absolute inset-0 bg-[radial-gradient(circle_at_50%_20%,#1e3a5f,#0f172a_68%)]" />
      <div className="absolute inset-x-0 top-0 h-14 bg-gradient-to-b from-white/10 to-transparent" />
      <div className="absolute left-5 top-5 right-5 flex items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[12px] font-semibold text-white truncate">{displayTitle}</div>
          <div className="mt-1 text-[10px] text-slate-400">点击打开后运行预览</div>
        </div>
        <span className="rounded-md border border-slate-600 bg-slate-800/80 px-2 py-1 text-[10px] font-medium uppercase text-slate-300">
          HTML
        </span>
      </div>
      <div className="absolute inset-x-5 bottom-5 h-16 rounded-lg border border-sky-400/70 bg-sky-950/30" />
      <div className="absolute bottom-8 left-8 h-2 w-2 rounded-full bg-yellow-300 shadow-[54px_-38px_0_#facc15,140px_12px_0_#facc15,250px_-28px_0_#facc15]" />
      <div className="absolute bottom-12 right-14 h-5 w-5 rotate-45 rounded-sm bg-red-500/90" />
      <div className="absolute bottom-9 right-40 h-4 w-4 rotate-12 rounded-sm bg-red-500/80" />
      {onClick && <div className="absolute inset-0 bg-transparent transition-colors hover:bg-white/5" />}
    </div>
  )
}
