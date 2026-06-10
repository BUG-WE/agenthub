import { useEffect, useMemo, useState } from 'react'
import { Check, Loader2, Wrench } from 'lucide-react'
import { fetchTools } from '../api'

function permissionLabel(permission) {
  const map = {
    read: 'READ',
    write_session: 'WRITE',
    external: 'EXT',
    destructive: 'DANGER',
    local_fs: 'FS',
    shell: 'SHELL',
  }
  return map[permission] || String(permission || '').toUpperCase()
}

export default function AgentToolSelector({
  value = null,
  defaultValue = null,
  nativeCapabilities = [],
  provider = '',
  onChange,
  disabled = false,
  compact = false,
}) {
  const [tools, setTools] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    fetchTools()
      .then(data => {
        if (!cancelled) setTools(Array.isArray(data?.tools) ? data.tools : [])
      })
      .catch(err => {
        if (!cancelled) setError(err.message || 'Failed to load tools')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const toolNames = useMemo(() => tools.map(tool => tool.name), [tools])
  const selected = useMemo(() => {
    if (Array.isArray(value)) return new Set(value)
    if (Array.isArray(defaultValue)) return new Set(defaultValue)
    return new Set(toolNames)
  }, [defaultValue, toolNames, value])
  const isCliProvider = ['claude_code', 'codex_cli', 'gemini_cli'].includes(provider)
  const hasNativeCapabilities = Array.isArray(nativeCapabilities) && nativeCapabilities.length > 0

  const emit = next => {
    onChange?.([...next].filter(name => toolNames.includes(name)))
  }

  const toggle = name => {
    if (disabled) return
    const next = new Set(selected)
    next.has(name) ? next.delete(name) : next.add(name)
    emit(next)
  }

  const selectAll = () => {
    if (!disabled) emit(new Set(toolNames))
  }

  const clearAll = () => {
    if (!disabled) emit(new Set())
  }

  return (
    <section className="rounded-xl border border-[#dee0e3] bg-slate-50 px-3 py-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <Wrench size={13} className="shrink-0 text-slate-400" />
          <span className="truncate text-xs font-medium text-slate-500">工具集 / Plugins</span>
          <span className="shrink-0 text-[11px] text-slate-400">{selected.size}/{toolNames.length || 0}</span>
        </div>
        {!disabled && toolNames.length > 0 && (
          <div className="flex shrink-0 items-center gap-2 text-[11px]">
            <button type="button" onClick={selectAll} className="text-[#3370ff] hover:underline">全选</button>
            <button type="button" onClick={clearAll} className="text-slate-400 hover:text-slate-600">清空</button>
          </div>
        )}
      </div>

      {hasNativeCapabilities && (
        <div className="mb-2 rounded-lg border border-amber-100 bg-amber-50 px-2.5 py-2">
          <div className="text-[11px] font-medium text-amber-700">平台内置能力（不走 AgentHub 工具审计）</div>
          <div className="mt-1 flex flex-wrap gap-1">
            {nativeCapabilities.map(capability => (
              <span key={capability.name || capability.label} className="rounded-md border border-amber-100 bg-white/70 px-1.5 py-0.5 text-[10px] text-amber-700">
                {capability.label || capability.name}
              </span>
            ))}
          </div>
          <div className="mt-1 text-[10px] leading-4 text-amber-700/80">
            CLI Agent 默认只启用 AgentHub 的读取/检索/分析工具；写入产物工具需要显式勾选。
          </div>
        </div>
      )}

      {loading && !tools.length ? (
        <div className="flex items-center gap-2 rounded-lg border border-[#dee0e3] bg-white px-3 py-2 text-[12px] text-slate-400">
          <Loader2 size={13} className="animate-spin" />
          加载工具…
        </div>
      ) : error ? (
        <div className="rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-[12px] text-red-500">{error}</div>
      ) : (
        <div className={compact ? 'grid grid-cols-1 gap-1.5' : 'grid max-h-56 grid-cols-1 gap-1.5 overflow-y-auto'}>
          {tools.map(tool => {
            const checked = selected.has(tool.name)
            return (
              <button
                key={tool.name}
                type="button"
                disabled={disabled}
                onClick={() => toggle(tool.name)}
                className={`flex items-start gap-2 rounded-lg border px-2.5 py-2 text-left transition-colors ${
                  checked
                    ? 'border-blue-100 bg-white text-slate-700'
                    : 'border-[#dee0e3] bg-white/60 text-slate-400'
                } ${disabled ? 'cursor-default' : 'hover:border-[#3370ff]'}`}
              >
                <span className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                  checked ? 'border-[#3370ff] bg-[#3370ff] text-white' : 'border-slate-300 bg-white'
                }`}>
                  {checked && <Check size={11} />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2">
                    <span className="truncate font-mono text-[12px] font-semibold">{tool.name}</span>
                    <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-400">
                      {permissionLabel(tool.permission)}
                    </span>
                    {isCliProvider && tool.permission === 'write_session' && (
                      <span className="shrink-0 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-600">
                        需显式开启
                      </span>
                    )}
                  </span>
                  {!compact && <span className="mt-0.5 block line-clamp-2 text-[11px] leading-4 text-slate-400">{tool.description}</span>}
                </span>
              </button>
            )
          })}
        </div>
      )}
    </section>
  )
}
