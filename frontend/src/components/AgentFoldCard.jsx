import { CheckCircle2, ChevronDown, ChevronRight, Circle, Loader2, XCircle } from 'lucide-react'

const STATUS_CONFIG = {
  running: {
    label: '正在输入...',
    Icon: Loader2,
    iconClass: 'text-[#C96442] animate-spin',
    labelClass: 'text-[#C96442]',
  },
  ok: {
    label: '已交付',
    Icon: CheckCircle2,
    iconClass: 'text-[#4F9D69]',
    labelClass: 'text-[#4F9D69]',
  },
  failed: {
    label: '失败',
    Icon: XCircle,
    iconClass: 'text-[#C2554D]',
    labelClass: 'text-[#C2554D]',
  },
  blocked: {
    label: '受阻',
    Icon: Circle,
    iconClass: 'text-[#C08A2D]',
    labelClass: 'text-[#C08A2D]',
  },
  pending: {
    label: '等待中',
    Icon: Circle,
    iconClass: 'text-[#9A938B]',
    labelClass: 'text-[#9A938B]',
  },
}

function TypingDots() {
  return (
    <span className="inline-flex items-center gap-[3px] align-middle">
      <span className="h-[5px] w-[5px] animate-bounce rounded-full bg-[#C96442] opacity-70" />
      <span className="h-[5px] w-[5px] animate-bounce rounded-full bg-[#C96442] opacity-70 [animation-delay:150ms]" />
      <span className="h-[5px] w-[5px] animate-bounce rounded-full bg-[#C96442] opacity-70 [animation-delay:300ms]" />
    </span>
  )
}

export default function AgentFoldCard({
  collapsed,
  status = 'ok',
  preview = '',
  streaming = false,
  canToggle = false,
  onToggle,
  children,
}) {
  const config = STATUS_CONFIG[status] || STATUS_CONFIG.pending
  const Icon = config.Icon
  const hasBody = !streaming || Boolean(preview)

  if (collapsed) {
    return (
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full max-w-[760px] items-center gap-2.5 rounded-[12px] border border-[#ECE9E4] bg-[#FFFFFF] px-3 py-2.5 text-left text-[13px] leading-5 shadow-[0_1px_2px_rgba(31,29,27,0.04)] transition-colors hover:bg-[#F6F4F1]"
      >
        {streaming ? (
          <TypingDots />
        ) : (
          <Icon size={15} className={`shrink-0 ${config.iconClass}`} />
        )}
        <span className={`shrink-0 font-medium ${config.labelClass}`}>{streaming ? '正在输入...' : config.label}</span>
        <span className="min-w-0 flex-1 truncate text-[#9A938B]">
          {streaming ? '' : preview || '暂无预览'}
        </span>
        <ChevronRight size={15} className="shrink-0 text-[#9A938B]" />
      </button>
    )
  }

  return (
    <div className="w-full max-w-[760px] overflow-hidden rounded-[14px] border border-[#ECE9E4] bg-[#FFFFFF] text-[#1F1D1B] shadow-[0_1px_2px_rgba(31,29,27,0.04)]">
      {canToggle && (
        <button
          type="button"
          onClick={onToggle}
          className="flex w-full items-center gap-2 border-b border-[#ECE9E4] px-3 py-2 text-left text-[12px] text-[#9A938B] transition-colors hover:bg-[#F6F4F1]"
        >
          <ChevronDown size={14} className="shrink-0" />
          <span className={`font-medium ${config.labelClass}`}>{streaming ? '正在输入...' : config.label}</span>
          <span className="min-w-0 flex-1 truncate">{preview}</span>
        </button>
      )}
      <div className="px-3.5 py-3 text-[15px] leading-7">
        {hasBody ? children : (
          <div className="flex items-center gap-2 text-[13px] text-[#6B6660]">
            <TypingDots />
            <span>正在输入...</span>
          </div>
        )}
      </div>
    </div>
  )
}
