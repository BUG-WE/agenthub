import { memo, useCallback, useEffect, useState } from 'react'
import { Loader2, RefreshCcw, SlidersHorizontal, X } from 'lucide-react'
import { fetchTools } from '../api'

function permissionTone(permission) {
  const map = {
    read: 'border-emerald-100 bg-emerald-50 text-emerald-700',
    write_session: 'border-sky-100 bg-sky-50 text-sky-700',
    external: 'border-amber-100 bg-amber-50 text-amber-700',
    local_fs: 'border-red-100 bg-red-50 text-red-700',
    shell: 'border-red-100 bg-red-50 text-red-700',
  }
  return map[permission] || 'border-slate-100 bg-slate-50 text-slate-600'
}

function formatDuration(ms) {
  const value = Number(ms || 0)
  if (!value) return '0ms'
  if (value < 1000) return `${Math.round(value)}ms`
  return `${(value / 1000).toFixed(value < 10000 ? 1 : 0)}s`
}

export const ToolManagerSettings = memo(function ToolManagerSettings({ active = true, onClose = null, className = '' }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setData(await fetchTools())
    } catch (err) {
      setError(err.message || '加载工具配置失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (active) load()
  }, [active, load])

  const tools = data?.tools || []
  const stats = data?.stats || {}
  const dependencies = data?.dependencies || []
  const recentCalls = data?.recent_calls || []

  return (
    <section className={`space-y-2 ${className}`}>
      <div className="flex items-center justify-between gap-3 px-1">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <SlidersHorizontal size={14} className="shrink-0 text-slate-400" />
            <h3 className="truncate text-[12px] font-semibold text-slate-600">工具配置</h3>
          </div>
          <p className="mt-0.5 text-[11px] text-slate-400">{tools.length || 0} 个内置工具</p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <button onClick={load} className="rounded-lg p-2 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600" title="刷新">
            <RefreshCcw size={15} className={loading ? 'animate-spin' : ''} />
          </button>
          {onClose && (
            <button onClick={onClose} className="rounded-lg p-2 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600" title="关闭">
              <X size={16} />
            </button>
          )}
        </div>
      </div>

      <div className="rounded-lg border border-[#dee0e3] bg-white px-4 py-4">
          {error && <div className="mb-3 rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-[12px] text-red-600">{error}</div>}
          {loading && !data ? (
            <div className="flex items-center gap-2 rounded-lg border border-[#dee0e3] bg-[#f8f9fb] px-3 py-3 text-[12px] text-slate-500">
              <Loader2 size={14} className="animate-spin" />
              加载工具配置…
            </div>
          ) : (
            <div className="space-y-5">
              <section>
                <div className="mb-2 flex items-center justify-between">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">依赖健康</div>
                  <span className="text-[11px] text-slate-400">{dependencies.filter(item => item.ok).length}/{dependencies.length} 可用</span>
                </div>
                <div className="grid grid-cols-1 gap-2 lg:grid-cols-2 xl:grid-cols-3">
                  {dependencies.map(item => (
                    <div key={`${item.name}-${item.feature}`} className="rounded-lg border border-[#dee0e3] bg-[#f8f9fb] px-3 py-2">
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="truncate text-[12px] font-medium text-slate-700">{item.name}</div>
                          <div className="truncate text-[11px] text-slate-400">{item.feature}</div>
                        </div>
                        <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${item.ok ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'}`}>
                          {item.ok ? '可用' : '缺失'}
                        </span>
                      </div>
                      {item.path && <div className="mt-1 truncate font-mono text-[10px] text-slate-400">{item.path}</div>}
                    </div>
                  ))}
                </div>
              </section>

              <section>
                <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">内置工具</div>
                <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
                  {tools.map(tool => {
                    const itemStats = stats[tool.name] || {}
                    return (
                      <div key={tool.name} className="rounded-lg border border-[#dee0e3] bg-white px-3 py-3">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="truncate font-mono text-[12px] font-semibold text-slate-700">{tool.name}</div>
                            <div className="mt-1 line-clamp-2 text-[11px] leading-4 text-slate-400">{tool.description}</div>
                          </div>
                          <span className={`shrink-0 rounded-md border px-1.5 py-0.5 text-[10px] font-medium ${permissionTone(tool.permission)}`}>{tool.permission}</span>
                        </div>
                        <div className="mt-2 flex items-center gap-3 text-[11px] text-slate-400">
                          <span>调用 {itemStats.calls || 0}</span>
                          <span>失败 {itemStats.failures || 0}</span>
                          <span>均时 {formatDuration(itemStats.avg_duration_ms)}</span>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </section>

              <section>
                <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">最近调用</div>
                {recentCalls.length === 0 ? (
                  <div className="rounded-lg border border-[#dee0e3] bg-[#f8f9fb] px-3 py-4 text-center text-[12px] text-slate-400">暂无调用记录</div>
                ) : (
                  <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
                    {recentCalls.slice(0, 8).map(call => (
                      <div key={call.id} className="rounded-lg border border-[#dee0e3] bg-[#f8f9fb] px-3 py-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="min-w-0 truncate font-mono text-[12px] text-slate-600">{call.tool_name}</span>
                          <span className={`shrink-0 text-[10px] font-medium ${call.status === 'failed' ? 'text-red-500' : 'text-emerald-600'}`}>{call.status}</span>
                        </div>
                        <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-400">
                          <span>{call.agent || 'Agent'}</span>
                          <span>{formatDuration(call.duration_ms)}</span>
                        </div>
                        {(call.error || call.summary) && (
                          <div className={`mt-1 line-clamp-2 text-[11px] ${call.error ? 'text-red-400' : 'text-slate-400'}`}>{call.error || call.summary}</div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          )}
        </div>
    </section>
  )
})

const ToolManagerPanel = memo(function ToolManagerPanel({ open, onClose }) {
  return (
    <div
      className={`flex h-screen min-h-0 shrink-0 flex-col overflow-hidden border-l border-[#dee0e3] bg-white shadow-2xl transition-[width,opacity] duration-200 ease-out ${
        open ? 'w-[420px] pointer-events-auto opacity-100' : 'w-0 border-l-0 pointer-events-none opacity-0'
      }`}
    >
      <div className="h-full w-[420px] min-h-0 overflow-y-auto px-5 py-4">
        <ToolManagerSettings active={open} onClose={onClose} />
      </div>
    </div>
  )
})

export default ToolManagerPanel
