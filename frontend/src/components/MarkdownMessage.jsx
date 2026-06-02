import { useMemo } from 'react'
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
            isUser ? 'bg-black/5 text-[#1f1f1f]' : 'bg-[#eeeeef] text-[#1f1f1f]'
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
  return String(text || '').replace(/<br\s*\/?>/gi, '\n').split('\n').flatMap((line, index, lines) => {
    const content = parseInline(line, isUser)
    return index < lines.length - 1 ? [content, <br key={`br-${index}`} />] : [content]
  })
}

function isTableRow(line) {
  const trimmed = line.trim()
  return trimmed.startsWith('|') && trimmed.endsWith('|') && trimmed.slice(1, -1).includes('|')
}

function isTableDivider(line) {
  if (!isTableRow(line)) return false
  return splitTableRow(line).every(cell => /^:?-{3,}:?$/.test(cell.trim()))
}

function splitTableRow(line) {
  return line.trim().slice(1, -1).split('|').map(cell => cell.trim())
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
  let i = 0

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

  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) {
      flushParagraph()
      flushList()
      i += 1
      continue
    }

    if (/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)) {
      flushParagraph()
      flushList()
      blocks.push({ type: 'hr' })
      i += 1
      continue
    }

    if (isTableRow(line) && isTableDivider(lines[i + 1] || '')) {
      flushParagraph()
      flushList()
      const header = splitTableRow(line)
      i += 2
      const rows = []
      while (i < lines.length && isTableRow(lines[i])) {
        const cells = splitTableRow(lines[i])
        rows.push(header.map((_, cellIndex) => cells[cellIndex] || ''))
        i += 1
      }
      blocks.push({ type: 'table', header, rows })
      continue
    }

    const heading = line.match(/^(#{1,6})\s+(.+)$/)
    if (heading) {
      flushParagraph()
      flushList()
      blocks.push({ type: 'heading', level: heading[1].length, text: heading[2] })
      i += 1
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
      i += 1
      continue
    }

    const quote = line.match(/^>\s?(.+)$/)
    if (quote) {
      flushParagraph()
      flushList()
      blocks.push({ type: 'quote', text: quote[1] })
      i += 1
      continue
    }

    flushList()
    paragraph.push(line)
    i += 1
  }

  flushParagraph()
  flushList()
  return blocks
}

export default function MarkdownMessage({ content, isUser = false }) {
  const blocks = useMemo(() => parseBlocks(content), [content])
  const textColor = 'text-[#1f1f1f]'

  return (
    <div className={`space-y-4 ${textColor}`}>
      {blocks.map((block, index) => {
        if (block.type === 'code') {
          return (
            <div key={index} className="group relative overflow-hidden rounded-lg bg-[#e9e7e8]">
              <div className="flex items-center justify-between px-3 py-2">
                <span className="text-[12px] text-slate-500">
                  {block.language || 'text'}
                </span>
                <CopyButton
                  text={block.code}
                  variant="compact"
                  size={11}
                  label="复制"
                  className="!py-0.5 !text-[11px]"
                />
              </div>
              <pre className="overflow-x-auto px-3 pb-3 text-[13px] leading-6 text-[#1f1f1f]">
                <code>{block.code}</code>
              </pre>
            </div>
          )
        }

        if (block.type === 'heading') {
          const size = block.level === 1
            ? 'text-[20px]'
            : block.level === 2
              ? 'text-[18px]'
              : block.level === 3
                ? 'text-[16px]'
                : 'text-[15px]'
          return (
            <div key={index} className={`${size} font-semibold leading-snug text-[#1f1f1f]`}>
              {parseInline(block.text, isUser)}
            </div>
          )
        }

        if (block.type === 'hr') {
          return <hr key={index} className="border-0 border-t border-[#ececec]" />
        }

        if (block.type === 'list') {
          const ListTag = block.kind
          return (
            <ListTag key={index} className={`pl-6 ${block.kind === 'ol' ? 'list-decimal' : 'list-disc'} space-y-2`}>
              {block.items.map((item, itemIndex) => (
                <li key={itemIndex}>{parseInline(item, isUser)}</li>
              ))}
            </ListTag>
          )
        }

        if (block.type === 'table') {
          return (
            <div key={index} className="overflow-x-auto rounded-lg border border-[#ececec]">
              <table className="min-w-full border-collapse text-left text-[13px] leading-6">
                <thead className="bg-[#f4f4f5] text-[#1f1f1f]">
                  <tr>
                    {block.header.map((cell, cellIndex) => (
                      <th key={cellIndex} className="border-b border-[#ececec] px-3 py-2 font-semibold align-top">
                        {splitInlineLines(cell, isUser)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.rows.map((row, rowIndex) => (
                    <tr key={rowIndex} className="border-b border-[#f1f1f2] last:border-b-0">
                      {row.map((cell, cellIndex) => (
                        <td key={cellIndex} className="min-w-[160px] px-3 py-2 align-top text-slate-700">
                          {splitInlineLines(cell, isUser)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }

        if (block.type === 'quote') {
          return (
            <blockquote
              key={index}
              className="border-l-2 border-slate-300 pl-3 text-slate-600"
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
