import { MessageSquarePlus, Users, User, Hash } from 'lucide-react'

export default function SessionList({ sessions, activeId, onSelect, onCreate }) {
  return (
    <div className="w-72 border-r border-gray-200/80 flex flex-col bg-gradient-to-b from-slate-50 to-white">
      {/* Header */}
      <div className="p-4 border-b border-gray-100">
        <div className="flex items-center justify-between mb-3">
          <h1 className="text-xl font-bold bg-gradient-to-r from-blue-600 to-violet-600 bg-clip-text text-transparent">
            AgentHub
          </h1>
          <button
            onClick={onCreate}
            className="p-2 rounded-xl bg-blue-50 hover:bg-blue-100 text-blue-600 transition-all hover:scale-105"
            title="新建对话"
          >
            <MessageSquarePlus size={18} />
          </button>
        </div>
        <div className="text-xs text-gray-400 font-medium uppercase tracking-wider">会话列表</div>
      </div>

      {/* Session List */}
      <div className="flex-1 overflow-y-auto py-2 px-2 space-y-1">
        {sessions.map(s => (
          <div
            key={s.id}
            onClick={() => onSelect(s.id)}
            className={`group flex items-center gap-3 px-3 py-3 rounded-xl cursor-pointer transition-all duration-200 ${
              activeId === s.id
                ? 'bg-blue-50 border border-blue-200/60 shadow-sm'
                : 'hover:bg-gray-50 border border-transparent'
            }`}
          >
            <div className={`w-9 h-9 rounded-xl flex items-center justify-center text-sm shrink-0 ${
              activeId === s.id
                ? 'bg-blue-500 text-white shadow-md shadow-blue-200'
                : 'bg-gray-100 text-gray-500 group-hover:bg-gray-200'
            }`}>
              {s.type === 'group' ? <Users size={16} /> : <Hash size={16} />}
            </div>
            <div className="flex-1 min-w-0">
              <div className={`text-sm font-medium truncate ${activeId === s.id ? 'text-blue-700' : 'text-gray-700'}`}>
                {s.title}
              </div>
              <div className="text-xs text-gray-400 truncate mt-0.5">{s.preview}</div>
            </div>
            {s.unread > 0 && (
              <span className="w-5 h-5 rounded-full bg-blue-500 text-white text-xs flex items-center justify-center">
                {s.unread}
              </span>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
