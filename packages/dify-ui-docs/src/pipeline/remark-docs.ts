import type { Heading, Root, RootContent } from 'mdast'
import type { MdxJsxAttribute, MdxJsxFlowElement, MdxJsxTextElement } from 'mdast-util-mdx'
import type { VFile } from 'vfile'
import type { ApiPart } from '../data/api-reference'
import fs from 'node:fs'
import path from 'node:path'
import { replaceSource } from 'fumadocs-core/mdx-plugins/stringifier'
import { visit } from 'unist-util-visit'
import { authoredComponents } from '../mdx/contract'
import { findNavigationEntry } from '../site/navigation'
import { isKnownInternalHref } from '../site/paths'
import { extractApiReference } from './api/extract'
import { apiReferenceToMarkdown } from './api/markdown'
import { expressionProgram, namedImportProgram, valueToEstree } from './estree'

type JsxElement = MdxJsxFlowElement | MdxJsxTextElement

type RemarkDocsOptions = {
  contentDir: string
  output: 'page' | 'markdown'
}

const componentTemplate = ['Usage guidelines', 'Anatomy', 'Examples', 'Keyboard', 'API reference']

const optionalTemplateSections = new Set(['Keyboard'])

function isAuthoredComponent(name: string): name is keyof typeof authoredComponents {
  return Object.hasOwn(authoredComponents, name)
}

function readStringAttributes(node: JsxElement, file: VFile) {
  const attributes: Record<string, string> = {}
  for (const attribute of node.attributes) {
    if (attribute.type !== 'mdxJsxAttribute' || typeof attribute.value !== 'string')
      file.fail(`<${node.name}> accepts string attributes only`, node)
    attributes[attribute.name] = attribute.value
  }
  return attributes
}

function headingText(heading: Heading) {
  return heading.children.map((child) => ('value' in child ? child.value : '')).join('')
}

function checkComponentTemplate(tree: Root, file: VFile) {
  const sections = tree.children
    .filter((node): node is Heading => node.type === 'heading' && node.depth === 2)
    .map(headingText)
  const expected = componentTemplate.filter(
    (section) => !optionalTemplateSections.has(section) || sections.includes(section),
  )
  if (sections.join('\n') !== expected.join('\n')) {
    file.fail(
      `Component pages use the sections ${componentTemplate.join(', ')} (Keyboard is optional); found ${sections.join(', ') || 'none'}`,
    )
  }
  const firstSection = tree.children.findIndex((node) => node.type === 'heading')
  const hero = tree.children.findIndex(
    (node) => node.type === 'mdxJsxFlowElement' && node.name === 'Demo',
  )
  if (hero === -1 || hero > firstSection) file.fail('Component pages start with a hero <Demo>')
}

function readDemoExport(source: string, file: VFile, demoPath: string) {
  const names = [
    ...Array.from(source.matchAll(/^export (?:function|const) ([A-Z]\w*)/gm), (match) => match[1]),
    ...Array.from(source.matchAll(/^export \{\s*([A-Z]\w*)\s*\}/gm), (match) => match[1]),
  ]
  const [name] = names
  if (names.length !== 1 || !name) file.fail(`${demoPath} must export exactly one component`)
  return name
}

function expressionAttribute(
  name: string,
  value: string,
  program: ReturnType<typeof expressionProgram>,
): MdxJsxAttribute {
  return {
    type: 'mdxJsxAttribute',
    name,
    value: { type: 'mdxJsxAttributeValueExpression', value, data: { estree: program } },
  }
}

function readDemoSource(node: MdxJsxFlowElement, src: string, file: VFile) {
  const demoPath = path.resolve(path.dirname(file.path), src)
  if (!fs.existsSync(demoPath)) file.fail(`Demo ${src} does not exist`, node)
  return fs.readFileSync(demoPath, 'utf8').trimEnd()
}

function demoMarkdown(source: string, src: string) {
  return `\`\`\`tsx title="${path.basename(src)}"\n${source}\n\`\`\``
}

function renderDemo(
  node: MdxJsxFlowElement,
  src: string,
  source: string,
  local: string,
  file: VFile,
): RootContent {
  node.attributes.push(
    expressionAttribute('component', local, expressionProgram({ type: 'Identifier', name: local })),
  )
  node.children = [
    { type: 'code', lang: 'tsx', meta: `title="${path.basename(src)}"`, value: source },
  ]
  const exported = readDemoExport(source, file, src)
  return {
    type: 'mdxjsEsm',
    value: `import { ${exported} as ${local} } from '${src}'`,
    data: { estree: namedImportProgram(src, exported, local) },
  }
}

function renderApiReference(node: MdxJsxFlowElement, parts: ApiPart[]) {
  node.children = parts.flatMap((part): MdxJsxFlowElement['children'] => [
    { type: 'heading', depth: 3, children: [{ type: 'text', value: part.name }] },
    {
      type: 'mdxJsxFlowElement',
      name: 'ApiPart',
      attributes: [
        expressionAttribute('part', JSON.stringify(part), expressionProgram(valueToEstree(part))),
      ],
      children: [],
    },
  ])
}

function remarkDocs({ contentDir, output }: RemarkDocsOptions) {
  return async function transform(tree: Root, file: VFile) {
    const relative = path.relative(contentDir, file.path).split(path.sep)
    const [section, slug, fileName] = relative
    if (relative.length !== 3 || fileName !== 'page.mdx' || !section || !slug)
      file.fail('Content pages live at content/<section>/<slug>/page.mdx')
    if (!findNavigationEntry(section, slug))
      file.fail(`${section}/${slug} is missing from src/site/navigation.ts`)

    visit(tree, (node, _index, parent) => {
      if (node.type === 'mdxjsEsm')
        file.fail(
          'MDX pages take components from the components map; remove the import or export',
          node,
        )
      if (node.type === 'mdxFlowExpression' || node.type === 'mdxTextExpression')
        file.fail('MDX pages do not use JavaScript expressions', node)
      if (node.type === 'link' && node.url.startsWith('/') && !isKnownInternalHref(node.url))
        file.fail(`Broken internal link ${node.url}`, node)
      if (node.type === 'link' && /^\.\.?\//.test(node.url))
        file.fail(`Use an absolute site path instead of ${node.url}`, node)
      if (node.type !== 'mdxJsxFlowElement' && node.type !== 'mdxJsxTextElement') return
      const name = node.name ?? ''
      if (!isAuthoredComponent(name))
        file.fail(`<${name || 'fragment'}> is not a documentation component`, node)
      if (node.type === 'mdxJsxTextElement' || parent !== tree)
        file.fail(`<${name}> must be a top-level block`, node)
      const result = authoredComponents[name].safeParse(readStringAttributes(node, file))
      if (!result.success)
        file.fail(
          `<${name}>: ${result.error.issues.map((issue) => `${issue.path.join('.') || 'props'} ${issue.message}`).join('; ')}`,
          node,
        )
    })

    if (section === 'components') checkComponentTemplate(tree, file)

    const imports: RootContent[] = []
    for (const node of tree.children) {
      if (node.type !== 'mdxJsxFlowElement') continue
      const attributes = readStringAttributes(node, file)
      if (node.name === 'Demo' && attributes.src) {
        const source = readDemoSource(node, attributes.src, file)
        replaceSource(file, node, demoMarkdown(source, attributes.src))
        if (output === 'page')
          imports.push(renderDemo(node, attributes.src, source, `DocsDemo${imports.length}`, file))
      }
      if (node.name === 'ApiReference' && attributes.module) {
        const parts = await extractApiReference(attributes.module)
        replaceSource(file, node, apiReferenceToMarkdown(parts))
        if (output === 'page') renderApiReference(node, parts)
      }
    }
    tree.children.unshift(...imports)
  }
}

export { remarkDocs }
