function commentLines(comment: string) {
  return comment
    .split('\n')
    .map((line) => line.replace(/^\s*\*\s?/, '').trimEnd())
    .filter((line, index, lines) => line !== '' || (index > 0 && index < lines.length - 1))
}

function cleanDocumentation(text: string) {
  return text
    .split('\n')
    .filter((line) => !/^(?:Documentation|Upstream):/.test(line.trim()))
    .join('\n')
    .trim()
}

function readDeclarationComment(source: string, declaration: string) {
  const pattern = new RegExp(`/\\*\\*((?:(?!\\*/)[\\s\\S])*)\\*/\\s*${declaration}\\b`)
  const comment = pattern.exec(source)?.[1]
  if (!comment) return ''
  return cleanDocumentation(commentLines(comment).join('\n'))
}

export { cleanDocumentation, commentLines, readDeclarationComment }
