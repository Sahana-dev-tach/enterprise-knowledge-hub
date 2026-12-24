// Displays the small subset of Markdown the language model uses in answers:
// **bold**, *italic*, `code`, headings, bullet and numbered lists.
//
// Safe by design: text is only ever rendered as React text (escaped),
// never as HTML, so an answer cannot inject markup or scripts.

const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\s][^*\n]*\*)/g
const HEADING = /^#{1,6}\s+(.*)$/
const BULLET = /^\s*[-*•]\s+(.*)$/
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/

function renderInline(text) {
  return text.split(INLINE).map((part, index) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={index} className="font-semibold">{part.slice(2, -2)}</strong>
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return <code key={index} className="rounded bg-slate-100 px-1 py-0.5 text-[0.85em]">{part.slice(1, -1)}</code>
    }
    if (part.startsWith('*') && part.endsWith('*') && part.length > 2) {
      return <em key={index}>{part.slice(1, -1)}</em>
    }
    return part
  })
}

// Group lines into blocks: paragraphs, headings and lists.
function parseBlocks(text) {
  const blocks = []
  let current = null

  for (const line of text.split('\n')) {
    const heading = line.match(HEADING)
    const bullet = line.match(BULLET)
    const numbered = line.match(NUMBERED)

    if (!line.trim()) {
      current = null
    } else if (heading) {
      blocks.push({ type: 'heading', lines: [heading[1]] })
      current = null
    } else if (bullet || numbered) {
      const type = bullet ? 'bullets' : 'numbers'
      if (current?.type !== type) {
        current = { type, lines: [] }
        blocks.push(current)
      }
      current.lines.push((bullet || numbered)[1])
    } else if (current?.type === 'paragraph') {
      current.lines.push(line)
    } else {
      current = { type: 'paragraph', lines: [line] }
      blocks.push(current)
    }
  }

  return blocks
}

// While an answer is still being written, a marker such as "**" may not
// be closed yet. Hide the last unclosed one so it does not flash on screen.
function hideUnclosedMarker(text, marker) {
  const count = text.split(marker).length - 1
  if (count % 2 === 0) return text
  const index = text.lastIndexOf(marker)
  return text.slice(0, index) + text.slice(index + marker.length)
}

// `after` (e.g. the typing cursor) is placed at the end of the last block.
// `streaming` hides markers that are not closed yet.
export default function Markdown({ text, after = null, streaming = false }) {
  let source = text || ''
  if (streaming) source = hideUnclosedMarker(hideUnclosedMarker(source, '**'), '`')

  const blocks = parseBlocks(source)

  if (blocks.length === 0) return <p>{after}</p>

  return (
    <div className="space-y-2">
      {blocks.map((block, index) => {
        const tail = index === blocks.length - 1 ? after : null

        if (block.type === 'heading') {
          return <p key={index} className="font-semibold text-slate-900">{renderInline(block.lines[0])}{tail}</p>
        }

        if (block.type === 'bullets' || block.type === 'numbers') {
          const List = block.type === 'bullets' ? 'ul' : 'ol'
          return (
            <List key={index} className={`space-y-1 pl-5 ${block.type === 'bullets' ? 'list-disc' : 'list-decimal'}`}>
              {block.lines.map((line, lineIndex) => (
                <li key={lineIndex}>
                  {renderInline(line)}
                  {lineIndex === block.lines.length - 1 ? tail : null}
                </li>
              ))}
            </List>
          )
        }

        return (
          <p key={index}>
            {block.lines.map((line, lineIndex) => (
              <span key={lineIndex}>
                {lineIndex > 0 && <br />}
                {renderInline(line)}
              </span>
            ))}
            {tail}
          </p>
        )
      })}
    </div>
  )
}
