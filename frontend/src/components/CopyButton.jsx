import { useState } from 'react'
import { Check, Copy } from 'lucide-react'

/**
 * Tiny reusable copy-to-clipboard button. Flashes a ✓ for 1.5 s after success
 * and falls back to a manual textarea trick when the Clipboard API is blocked
 * (some browsers refuse navigator.clipboard over http://).
 */
export default function CopyButton({
  text,
  size = 13,
  label = '',
  title = '复制',
  className = '',
  iconClassName = '',
  variant = 'icon', // 'icon' | 'compact' | 'pill'
}) {
  const [copied, setCopied] = useState(false)

  const handleClick = async (event) => {
    event.stopPropagation()
    const payload = typeof text === 'function' ? text() : text
    if (!payload) return
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(payload)
      } else {
        legacyCopy(payload)
      }
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch (err) {
      try {
        legacyCopy(payload)
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      } catch (err2) {
        console.error('Copy failed:', err2)
      }
    }
  }

  const baseClass = {
    icon: 'p-1.5 rounded hover:bg-slate-100 text-slate-500 hover:text-slate-700 transition-colors',
    compact: 'flex items-center gap-1 px-2 py-1 rounded text-[11px] text-slate-500 hover:bg-slate-100 hover:text-slate-700 transition-colors',
    pill: 'flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] font-medium bg-white/10 text-slate-200 hover:bg-white/20 transition-colors',
  }[variant] || ''

  const Icon = copied ? Check : Copy
  const iconColor = copied ? 'text-emerald-500' : ''

  return (
    <button
      type="button"
      onClick={handleClick}
      title={copied ? '已复制' : title}
      className={`${baseClass} ${className}`}
    >
      <Icon size={size} className={`${iconColor} ${iconClassName}`} />
      {label && <span>{copied ? '已复制' : label}</span>}
    </button>
  )
}

function legacyCopy(text) {
  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', '')
  area.style.position = 'absolute'
  area.style.left = '-9999px'
  document.body.appendChild(area)
  area.select()
  const ok = document.execCommand('copy')
  document.body.removeChild(area)
  if (!ok) throw new Error('execCommand copy returned false')
}
