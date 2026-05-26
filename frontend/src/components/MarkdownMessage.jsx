import CopyButton from './CopyButton'

function safeHref(value) {
  const href = String(value || '').trim()
  if (/^(https?:|mailto:)/i.test(href)) return href
  return '#'
}

function parseInline(text, isUser) {
  const nodes = []
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g
  let cursor = 0
  let match

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > cursor) nodes.push(text.slice(cursor, match.index))

    const token = match[0]
    if (token.startsWith('`')) {
      nodes.push(
        <code
          key={`${match.index}-code`}
          className={`rounded px-1 py-0.5 font-mono text-[12px] ${
            isUser ? 'bg-white/15 text-white' : 'bg-slate-100 text-slate-700'
          }`}
        >
          {token.slice(1, -1)}
        </code>,
      )
    } else if (token.startsWith('**')) {
      nodes.push(<strong key={`${match.index}-bold`} className="font-semibold">{token.slice(2, -2)}</strong>)
    } else {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/)
      if (link) {
        nodes.push(
          <a
            key={`${match.index}-link`}
            href={safeHref(link[2])}
            target="_blank"
            rel="noreferrer"
            className={`${isUser ? 'text-white underline' : 'text-[#3370ff] hover:text-[#2860e1]'}`}
          >
            {link[1]}
          </a>,
        )
      }
    }
    cursor = match.index + token.length
  }

  if (cursor < text.length) nodes.push(text.slice(cursor))
  return nodes.length ? nodes : text
}

function splitInlineLines(text, isUser) {
  return text.split('\n').flatMap((line, index, lines) => {
    const content = parseInline(line, isUser)
    return index < lines.length - 1 ? [content, <br key={`br-${index}`} />] : [content]
  })
}

function parseBlocks(content) {
  const normalized = String(content || '').replace(/\r\n/g, '\n')
  const blocks = []
  const fencePattern = /```([^\n`]*)\n([\s\S]*?)```/g
  let cursor = 0
  let match

  while ((match = fencePattern.exec(normalized)) !== null) {
    if (match.index > cursor) {
      blocks.push(...parseTextBlocks(normalized.slice(cursor, match.index)))
    }
    blocks.push({
      type: 'code',
      language: match[1].trim(),
      code: match[2].replace(/\n$/, ''),
    })
    cursor = match.index + match[0].length
  }

  if (cursor < normalized.length) {
    blocks.push(...parseTextBlocks(normalized.slice(cursor)))
  }
  return blocks
}

function parseTextBlocks(text) {
  const lines = text.split('\n')
  const blocks = []
  let paragraph = []
  let list = null

  const flushParagraph = () => {
    if (!paragraph.length) return
    blocks.push({ type: 'paragraph', text: paragraph.join('\n') })
    paragraph = []
  }

  const flushList = () => {
    if (!list) return
    blocks.push(list)
    list = null
  }

  for (const line of lines) {
    if (!line.trim()) {
      flushParagraph()
      flushList()
      continue
    }

    const heading = line.match(/^(#{1,3})\s+(.+)$/)
    if (heading) {
      flushParagraph()
      flushList()
      blocks.push({ type: 'heading', level: heading[1].length, text: heading[2] })
      continue
    }

    const unordered = line.match(/^\s*[-*]\s+(.+)$/)
    const ordered = line.match(/^\s*\d+[.)]\s+(.+)$/)
    if (unordered || ordered) {
      flushParagraph()
      const kind = ordered ? 'ol' : 'ul'
      if (!list || list.kind !== kind) {
        flushList()
        list = { type: 'list', kind, items: [] }
      }
      list.items.push((unordered || ordered)[1])
      continue
    }

    const quote = line.match(/^>\s?(.+)$/)
    if (quote) {
      flushParagraph()
      flushList()
      blocks.push({ type: 'quote', text: quote[1] })
      continue
    }

    flushList()
    paragraph.push(line)
  }

  flushParagraph()
  flushList()
  return blocks
}

export default function MarkdownMessage({ content, isUser = false }) {
  const blocks = parseBlocks(content)
  const textColor = isUser ? 'text-white' : 'text-slate-700'

  return (
    <div className={`space-y-2 ${textColor}`}>
      {blocks.map((block, index) => {
        if (block.type === 'code') {
          return (
            <div key={index} className="group relative overflow-hidden rounded-lg border border-black/10 bg-slate-950">
              <div className="flex items-center justify-between border-b border-white/10 px-3 py-1">
                <span className="text-[10px] font-medium uppercase tracking-wide text-slate-400">
                  {block.language || 'text'}
                </span>
                <CopyButton
                  text={block.code}
                  variant="pill"
                  size={11}
                  label="复制"
                  className="!py-0.5 !text-[10px]"
                />
              </div>
              <pre className="overflow-x-auto p-3 text-[12px] leading-5 text-slate-100">
                <code>{block.code}</code>
              </pre>
            </div>
          )
        }

        if (block.type === 'heading') {
          const size = block.level === 1 ? 'text-[16px]' : block.level === 2 ? 'text-[15px]' : 'text-[14px]'
          return (
            <div key={index} className={`${size} font-semibold leading-snug`}>
              {parseInline(block.text, isUser)}
            </div>
          )
        }

        if (block.type === 'list') {
          const ListTag = block.kind
          return (
            <ListTag key={index} className={`pl-5 ${block.kind === 'ol' ? 'list-decimal' : 'list-disc'} space-y-1`}>
              {block.items.map((item, itemIndex) => (
                <li key={itemIndex}>{parseInline(item, isUser)}</li>
              ))}
            </ListTag>
          )
        }

        if (block.type === 'quote') {
          return (
            <blockquote
              key={index}
              className={`border-l-2 pl-3 ${isUser ? 'border-white/40 text-white/90' : 'border-slate-300 text-slate-500'}`}
            >
              {parseInline(block.text, isUser)}
            </blockquote>
          )
        }

        return (
          <p key={index} className="m-0">
            {splitInlineLines(block.text, isUser)}
          </p>
        )
      })}
    </div>
  )
}
