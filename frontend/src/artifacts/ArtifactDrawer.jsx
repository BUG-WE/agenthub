import { useState } from 'react'
import { X, Monitor, FileCode2 } from 'lucide-react'

export default function ArtifactDrawer({ artifact, onClose, onUpdate }) {
  const [tab, setTab] = useState('preview')
  const [code, setCode] = useState(artifact?.code || '')

  const handleSave = () => {
    if (onUpdate) onUpdate({ ...artifact, code })
  }

  return (
    <div className="w-[500px] border-l border-gray-200/80 flex flex-col bg-white shadow-2xl animate-slide-in">
      {/* Header */}
      <div className="px-5 py-4 border-b border-gray-100 flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-gray-800">{artifact?.title || '产物预览'}</h3>
          <p className="text-xs text-gray-400 mt-0.5">{artifact?.type === 'diff' ? 'Diff 对比' : '代码产物'}</p>
        </div>
        <button onClick={onClose} className="p-2 rounded-xl hover:bg-gray-100 text-gray-400 hover:text-gray-600 transition-all">
          <X size={18} />
        </button>
      </div>

      {/* Tabs */}
      <div className="flex border-b border-gray-100 px-5">
        <button
          onClick={() => setTab('preview')}
          className={`flex items-center gap-1.5 px-4 py-3 text-xs font-medium border-b-2 transition-all ${
            tab === 'preview'
              ? 'border-blue-500 text-blue-600'
              : 'border-transparent text-gray-400 hover:text-gray-600'
          }`}
        >
          <Monitor size={14} />
          💻 实时渲染预览
        </button>
        <button
          onClick={() => setTab('editor')}
          className={`flex items-center gap-1.5 px-4 py-3 text-xs font-medium border-b-2 transition-all ${
            tab === 'editor'
              ? 'border-blue-500 text-blue-600'
              : 'border-transparent text-gray-400 hover:text-gray-600'
          }`}
        >
          <FileCode2 size={14} />
          📝 源码编辑器
        </button>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-hidden">
        {tab === 'preview' ? (
          <div className="h-full p-5">
            <div className="h-full rounded-2xl border border-gray-200 bg-white shadow-inner overflow-hidden">
              <div className="flex items-center gap-1.5 px-4 py-2.5 bg-gray-50 border-b border-gray-100">
                <span className="w-2.5 h-2.5 rounded-full bg-red-400"></span>
                <span className="w-2.5 h-2.5 rounded-full bg-yellow-400"></span>
                <span className="w-2.5 h-2.5 rounded-full bg-green-400"></span>
                <span className="ml-3 text-[10px] text-gray-400 font-mono">preview</span>
              </div>
              <iframe
                srcDoc={code}
                className="w-full h-[calc(100%-36px)] border-0"
                sandbox="allow-scripts"
                title="preview"
              />
            </div>
          </div>
        ) : (
          <div className="h-full flex flex-col">
            <textarea
              value={code}
              onChange={e => setCode(e.target.value)}
              spellCheck={false}
              className="flex-1 w-full p-5 font-mono text-sm text-gray-200 bg-gray-900 resize-none outline-none leading-6"
            />
            <div className="px-5 py-3 bg-gray-900 border-t border-gray-700 flex justify-end">
              <button
                onClick={handleSave}
                className="px-4 py-1.5 rounded-lg bg-blue-500 text-white text-xs font-medium hover:bg-blue-600 transition-colors"
              >
                保存修改
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
