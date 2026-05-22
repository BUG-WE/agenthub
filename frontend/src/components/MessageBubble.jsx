import { CheckCircle2, Loader2, Circle, Code2, ExternalLink, Maximize2 } from 'lucide-react'

export default function MessageBubble({ message, onOpenArtifact, onOpenPreview }) {
  const { sender, avatar, content, isUser, taskStatus, artifact, deployment } = message

  return (
    <div className={`flex gap-3 ${isUser ? 'flex-row-reverse' : ''}`}>
      {/* Avatar */}
      <div className={`w-9 h-9 rounded-xl flex items-center justify-center text-lg shrink-0 shadow-sm ${
        isUser ? 'bg-gradient-to-br from-blue-500 to-blue-600' : 'bg-gradient-to-br from-gray-700 to-gray-800'
      }`}>
        <span>{avatar}</span>
      </div>

      {/* Content */}
      <div className={`max-w-[75%] space-y-2 ${isUser ? 'items-end' : 'items-start'}`}>
        {/* Sender name */}
        {!isUser && (
          <div className="text-xs font-medium text-gray-500 ml-1">{sender}</div>
        )}

        {/* Text bubble */}
        {content && (
          <div className={`px-4 py-2.5 rounded-2xl text-sm leading-relaxed ${
            isUser
              ? 'bg-gradient-to-r from-blue-500 to-blue-600 text-white rounded-tr-md'
              : 'bg-white border border-gray-100 text-gray-700 shadow-sm rounded-tl-md'
          }`}>
            {content}
          </div>
        )}

        {/* Task Status Card */}
        {taskStatus && <TaskStatusCard steps={taskStatus} />}

        {/* Artifact Card */}
        {artifact && <ArtifactCard artifact={artifact} onOpen={() => onOpenArtifact(artifact)} />}

        {/* Deployment Card */}
        {deployment && <DeploymentCard deployment={deployment} onOpen={() => onOpenPreview(deployment)} />}
      </div>
    </div>
  )
}

function TaskStatusCard({ steps }) {
  return (
    <div className="bg-white border border-gray-100 rounded-2xl p-4 shadow-sm space-y-2.5 min-w-[280px]">
      <div className="text-xs font-semibold text-gray-400 uppercase tracking-wider">任务进度</div>
      {steps.map((step, i) => (
        <div key={i} className="flex items-center gap-3">
          {step.status === 'success' && <CheckCircle2 size={16} className="text-emerald-500" />}
          {step.status === 'processing' && <Loader2 size={16} className="text-blue-500 animate-spin" />}
          {step.status === 'pending' && <Circle size={16} className="text-gray-300" />}
          <span className={`text-sm ${
            step.status === 'success' ? 'text-gray-700' :
            step.status === 'processing' ? 'text-blue-600 font-medium' : 'text-gray-400'
          }`}>{step.name}</span>
        </div>
      ))}
    </div>
  )
}

function ArtifactCard({ artifact, onOpen }) {
  return (
    <div className="bg-gradient-to-br from-gray-900 to-gray-800 rounded-2xl overflow-hidden shadow-lg min-w-[320px]">
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-gray-700/50">
        <div className="flex items-center gap-2">
          <Code2 size={14} className="text-emerald-400" />
          <span className="text-xs font-medium text-gray-300">{artifact.title}</span>
        </div>
        <span className="text-[10px] px-2 py-0.5 rounded-full bg-gray-700 text-gray-400 uppercase">
          {artifact.type}
        </span>
      </div>
      <pre className="px-4 py-3 text-xs text-gray-300 font-mono overflow-hidden max-h-32 leading-5">
        {artifact.code?.slice(0, 300)}
      </pre>
      <div className="px-4 py-2.5 border-t border-gray-700/50">
        <button
          onClick={onOpen}
          className="flex items-center gap-1.5 text-xs text-blue-400 hover:text-blue-300 font-medium transition-colors"
        >
          <Maximize2 size={12} />
          全屏查看 / 编辑
        </button>
      </div>
    </div>
  )
}

function DeploymentCard({ deployment, onOpen }) {
  return (
    <div className="bg-white border border-emerald-100 rounded-2xl p-4 shadow-sm min-w-[280px]">
      <div className="flex items-center gap-2 mb-3">
        <span className="relative flex h-2.5 w-2.5">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
          <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-emerald-500"></span>
        </span>
        <span className="text-xs font-semibold text-emerald-700 uppercase tracking-wider">已部署上线</span>
      </div>
      <div className="text-sm text-gray-600 mb-3 font-mono truncate">{deployment.url}</div>
      <button
        onClick={onOpen}
        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-50 text-emerald-700 text-xs font-medium hover:bg-emerald-100 transition-colors"
      >
        <ExternalLink size={12} />
        打开实时预览
      </button>
    </div>
  )
}
