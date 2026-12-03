type MarkdownPage = {
  title: string
  description: string
  markdownUrl: string
  body: string
}

type LlmsSection = {
  title: string
  pages: MarkdownPage[]
}

const llmsPreamble = [
  '# Dify UI',
  '',
  "> Dify UI is the design system of Dify's frontend: React primitives built on Base UI, design tokens, Tailwind CSS styles and the `cn()` utility. Components are imported from `@langgenius/dify-ui/<subpath>`.",
].join('\n')

function mapProseLines(markdown: string, mapProse: (line: string) => string, keepCode: boolean) {
  let fence: string | null = null
  return markdown
    .split('\n')
    .map((line) => {
      const marker = /^(`{3,}|~{3,})/.exec(line)?.[1]
      if (fence === null && marker) fence = marker
      else if (fence !== null && marker && line.startsWith(fence)) fence = null
      else if (fence === null) return mapProse(line)
      return keepCode ? line : ''
    })
    .join('\n')
}

function shiftHeadings(markdown: string) {
  return mapProseLines(
    markdown,
    (line) => line.replace(/^#{1,4}(?= )/, (hashes) => `##${hashes}`),
    true,
  )
}

function stripCode(markdown: string) {
  return mapProseLines(markdown, (line) => line.replace(/`+[^`]*`+/g, ''), false)
}

function findJsxResidue(markdown: string) {
  const prose = stripCode(markdown)
  return [
    ...Array.from(prose.matchAll(/<\/?[A-Z_][\w.]*(?=[\s/>])/g), (match) => match[0]),
    ...Array.from(prose.matchAll(/^(?:import|export) .+$/gm), (match) => match[0]),
    ...Array.from(prose.matchAll(/\{[^}\n]*\}/g), (match) => match[0]),
  ]
}

function pageMarkdown(page: MarkdownPage) {
  const residue = findJsxResidue(page.body)
  if (residue.length > 0)
    throw new Error(
      `${page.markdownUrl} contains MDX that has no Markdown form: ${residue.join(', ')}`,
    )
  return `# ${page.title}\n\n> ${page.description}\n\n${page.body.trim()}\n`
}

function llmsIndex(sections: LlmsSection[]) {
  const blocks = [llmsPreamble]
  for (const section of sections) {
    if (section.pages.length === 0) continue
    blocks.push(
      `## ${section.title}`,
      section.pages
        .map((page) => `- [${page.title}](${page.markdownUrl}): ${page.description}`)
        .join('\n'),
    )
  }
  return `${blocks.join('\n\n')}\n`
}

function llmsFull(sections: LlmsSection[]) {
  const blocks = [llmsPreamble]
  for (const section of sections) {
    if (section.pages.length === 0) continue
    blocks.push(`## ${section.title}`)
    for (const page of section.pages) blocks.push(shiftHeadings(pageMarkdown(page)).trim())
  }
  return `${blocks.join('\n\n')}\n`
}

export { findJsxResidue, llmsFull, llmsIndex, pageMarkdown }
