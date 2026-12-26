import type { StructuredDataContent } from 'fumadocs-core/mdx-plugins/remark-structure'
import type { Blockquote, Heading, Link, PhrasingContent, Root, RootContent, Table } from 'mdast'
import type {
  MdxjsEsm,
  MdxJsxAttribute,
  MdxJsxFlowElement,
  MdxJsxTextElement,
} from 'mdast-util-mdx'
import type { VFile } from 'vfile'
import type { ApiFunctionView, ApiPartView } from '../data/api-reference'
import type { ReleaseEntry } from '../data/releases'
import type { createPaths } from '../site/paths'
import type { JsonValue } from './estree'
import fs from 'node:fs'
import path from 'node:path'
import { replaceSource } from 'fumadocs-core/mdx-plugins/stringifier'
import { visit } from 'unist-util-visit'
import { authoredComponents, foundationBlocks } from '../mdx/contract'
import { loadModuleAttributes } from './api/dify-attributes'
import { inspectApiReference } from './api/extract'
import { constDeclarationProgram, expressionProgram, valueToEstree } from './estree'
import { foundationSourcePaths } from './foundations/sources'
import { reportProblem } from './problems'
import { readChangelog, releasesStructuredData } from './releases'
import { highlightApiFunction, highlightApiPart } from './syntax-tokens'

type JsxElement = MdxJsxFlowElement | MdxJsxTextElement

type RemarkDocsOptions = {
  contentDir: string
  paths: ReturnType<typeof createPaths>
}

const componentTemplate = ['Usage guidelines', 'Anatomy', 'Examples', 'Keyboard', 'API reference']

const optionalTemplateSections = new Set(['Keyboard'])

// Providers that render no UI and have no visual behavior to demonstrate live.
const nonVisualComponents = new Set(['csp-provider'])

const alertTypes = {
  NOTE: 'note',
  TIP: 'tip',
  IMPORTANT: 'note',
  WARNING: 'warning',
  CAUTION: 'danger',
} as const

function isAuthoredComponent(name: string): name is keyof typeof authoredComponents {
  return Object.hasOwn(authoredComponents, name)
}

function isFoundationBlock(name: string): name is keyof typeof foundationBlocks {
  return Object.hasOwn(foundationBlocks, name)
}

function isAlertType(value: string): value is keyof typeof alertTypes {
  return Object.hasOwn(alertTypes, value)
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

function checkComponentTemplate(tree: Root, file: VFile, slug: string) {
  const sections = tree.children
    .filter((node): node is Heading => node.type === 'heading' && node.depth === 2)
    .map(headingText)
  const expected = componentTemplate.filter(
    (section) => !optionalTemplateSections.has(section) || sections.includes(section),
  )
  if (sections.join('\n') !== expected.join('\n')) {
    reportProblem(
      file,
      `Component pages use the sections ${componentTemplate.join(', ')} (Keyboard is optional); found ${sections.join(', ') || 'none'}`,
    )
  }
  if (nonVisualComponents.has(slug)) return
  const firstSection = tree.children.findIndex((node) => node.type === 'heading')
  const hero = tree.children.findIndex(
    (node) => node.type === 'mdxJsxFlowElement' && node.name === 'Demo',
  )
  if (hero === -1 || hero > firstSection)
    reportProblem(file, 'Component pages start with a hero <Demo>')
}

const demoImportPattern = /^\.\/demos\/[a-z0-9-]+(?:\.tsx)?$/

function readDemoImports(node: MdxjsEsm, file: VFile): string[] {
  const body = node.data?.estree?.body ?? []
  const imported: string[] = []
  for (const statement of body) {
    if (
      statement.type !== 'ImportDeclaration' ||
      typeof statement.source.value !== 'string' ||
      !demoImportPattern.test(statement.source.value)
    ) {
      file.fail('MDX pages may only import demo components from ./demos/<kebab-case>', node)
    }
    for (const specifier of statement.specifiers) {
      if (specifier.type !== 'ImportSpecifier') {
        file.fail('Demo imports must use named imports', node)
      }
      imported.push(specifier.local.name)
    }
  }
  return imported
}

function validateDemoElement(
  node: MdxJsxFlowElement,
  demoImports: ReadonlySet<string>,
  file: VFile,
) {
  if (node.attributes.length !== 1)
    file.fail('<Demo> accepts only the preview={<DemoComponent />} attribute', node)
  const [attribute] = node.attributes
  if (
    attribute?.type !== 'mdxJsxAttribute' ||
    attribute.name !== 'preview' ||
    !attribute.value ||
    typeof attribute.value === 'string'
  ) {
    file.fail('<Demo> requires preview={<DemoComponent />}', node)
  }
  const statement = attribute.value.data?.estree?.body[0]
  const expression = statement?.type === 'ExpressionStatement' ? statement.expression : null
  const previewName =
    expression?.type === 'JSXElement' &&
    expression.openingElement.name.type === 'JSXIdentifier' &&
    expression.openingElement.attributes.length === 0 &&
    expression.children.length === 0
      ? expression.openingElement.name.name
      : null
  if (!previewName || !demoImports.has(previewName)) {
    file.fail('<Demo> preview must render an imported component from ./demos/', node)
  }
  if (node.children.length === 0 || !node.children.every((child) => child.type === 'code')) {
    file.fail(
      '<Demo> must include its source file with <include meta=\'title="..."\'>./demos/...</include>',
      node,
    )
  }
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

function apiStructuredData(
  parts: ApiPartView[],
  functions: ApiFunctionView[],
): StructuredDataContent[] {
  const partNames: string[] = []
  const propNames = new Set<string>()
  const attributeNames = new Set<string>()

  for (const part of parts) {
    partNames.push(part.name)
    for (const prop of part.props) propNames.add(prop.name)
    for (const attribute of part.dataAttributes) attributeNames.add(attribute.name)
    for (const variable of part.cssVariables) attributeNames.add(variable.name)
  }

  for (const fn of functions) {
    partNames.push(fn.name)
    for (const parameter of fn.parameters) {
      const cleanName = parameter.name.replace(/^\.\.\./, '')
      if (cleanName) propNames.add(cleanName)
    }
    for (const member of fn.returns?.members ?? []) propNames.add(member.name)
  }

  const sections = [
    partNames.join(', '),
    Array.from(propNames).join(', '),
    Array.from(attributeNames).join(', '),
  ].filter(Boolean)

  if (sections.length === 0) return []
  return [{ heading: 'api-reference', content: sections.join(' · ') }]
}

function renderApiReference(
  node: MdxJsxFlowElement,
  data: { parts: ApiPartView[]; functions: ApiFunctionView[] },
  local: string,
): RootContent {
  node.data = {
    ...node.data,
    structuredData: {
      contents: apiStructuredData(data.parts, data.functions),
    },
  }
  const member = (property: 'parts' | 'functions') => ({
    type: 'MemberExpression' as const,
    object: { type: 'Identifier' as const, name: local },
    property: { type: 'Identifier' as const, name: property },
    computed: false,
    optional: false,
  })
  const indexed = (property: 'parts' | 'functions', index: number) => ({
    type: 'MemberExpression' as const,
    object: member(property),
    property: { type: 'Literal' as const, value: index },
    computed: true,
    optional: false,
  })
  node.attributes.push(
    expressionAttribute('parts', `${local}.parts`, expressionProgram(member('parts'))),
    expressionAttribute('functions', `${local}.functions`, expressionProgram(member('functions'))),
  )
  node.children = [
    ...data.parts.flatMap((part, index): MdxJsxFlowElement['children'] => [
      { type: 'heading', depth: 3, children: [{ type: 'text', value: part.name }] },
      {
        type: 'mdxJsxFlowElement',
        name: 'ApiPart',
        attributes: [
          expressionAttribute(
            'part',
            `${local}.parts[${index}]`,
            expressionProgram(indexed('parts', index)),
          ),
        ],
        children: [],
      },
    ]),
    ...data.functions.flatMap((fn, index): MdxJsxFlowElement['children'] => [
      { type: 'heading', depth: 3, children: [{ type: 'text', value: fn.name }] },
      {
        type: 'mdxJsxFlowElement',
        name: 'ApiFunction',
        attributes: [
          expressionAttribute(
            'fn',
            `${local}.functions[${index}]`,
            expressionProgram(indexed('functions', index)),
          ),
        ],
        children: [],
      },
    ]),
  ]
  return {
    type: 'mdxjsEsm',
    value: `const ${local} = ${JSON.stringify(data)}`,
    data: { estree: constDeclarationProgram(local, data) },
  }
}

function renderReleaseList(
  node: MdxJsxFlowElement,
  releases: ReleaseEntry[],
  local: string,
): RootContent {
  node.data = {
    ...node.data,
    structuredData: {
      contents: releasesStructuredData(releases),
    },
  }
  const indexed = (index: number) => ({
    type: 'MemberExpression' as const,
    object: { type: 'Identifier' as const, name: local },
    property: { type: 'Literal' as const, value: index },
    computed: true,
    optional: false,
  })
  node.attributes.push(
    expressionAttribute('releases', local, expressionProgram({ type: 'Identifier', name: local })),
  )
  node.children = releases.map((release, index) => ({
    type: 'mdxJsxFlowElement',
    name: 'ReleaseItem',
    attributes: [
      expressionAttribute('release', `${local}[${index}]`, expressionProgram(indexed(index))),
      ...(index === 0
        ? [
            expressionAttribute(
              'latest',
              'true',
              expressionProgram({ type: 'Literal', value: true }),
            ),
          ]
        : []),
    ],
    children: [{ type: 'heading', depth: 2, children: [{ type: 'text', value: release.version }] }],
  }))
  return {
    type: 'mdxjsEsm',
    value: `const ${local} = ${JSON.stringify(releases)}`,
    data: { estree: constDeclarationProgram(local, releases) },
  }
}

function isInternalTarget(
  contentDir: string,
  href: string,
  isKnownInternalHref: (href: string) => boolean,
) {
  if (isKnownInternalHref(href)) return true
  const [pathname = ''] = href.split('#')
  const match = /^\/([a-z0-9-]+)\/([a-z0-9-]+)(?:\.md)?$/.exec(pathname)
  return (
    match !== null &&
    fs.existsSync(path.join(contentDir, match[1] ?? '', match[2] ?? '', 'index.mdx'))
  )
}

function sourceOf(file: VFile, node: RootContent | PhrasingContent) {
  return String(file.value).slice(node.position?.start.offset, node.position?.end.offset)
}

function readAlert(node: Blockquote) {
  const [first] = node.children
  if (first?.type !== 'paragraph') return null
  const [head] = first.children
  if (head?.type !== 'text') return null
  const match = /^\[!([A-Z]+)\][ \t]*(?:\n|$)/.exec(head.value)
  const marker = match?.[1]
  if (!match || !marker || !isAlertType(marker)) return null
  return { type: alertTypes[marker], length: match[0].length }
}

function renderAlerts(tree: Root) {
  tree.children = tree.children.map((node): RootContent => {
    if (node.type !== 'blockquote') return node
    const alert = readAlert(node)
    if (!alert) return node
    const [first, ...rest] = node.children
    const children = [...rest]
    if (first?.type === 'paragraph') {
      const [head, ...inline] = first.children
      const remainder = head?.type === 'text' ? head.value.slice(alert.length) : ''
      const paragraphChildren: PhrasingContent[] = remainder
        ? [{ type: 'text', value: remainder }, ...inline]
        : inline
      if (paragraphChildren.length > 0)
        children.unshift({ type: 'paragraph', children: paragraphChildren })
    }
    return {
      type: 'mdxJsxFlowElement',
      name: 'Callout',
      attributes: [{ type: 'mdxJsxAttribute', name: 'type', value: alert.type }],
      children,
    }
  })
}

function readKeyCombos(cell: PhrasingContent[]) {
  const combos: string[][] = [[]]
  for (const child of cell) {
    if (child.type === 'inlineCode') {
      combos.at(-1)?.push(child.value)
      continue
    }
    if (child.type !== 'text') return null
    const separator = child.value.trim()
    if (separator === '+') continue
    if (separator !== ',' && separator !== 'or' && separator !== ', or') return null
    combos.push([])
  }
  return combos.every((combo) => combo.length > 0) ? combos : null
}

function renderKeyboardTable(table: Table) {
  table.data = {
    ...table.data,
    structuredData: { contents: [] },
  }
  for (const row of table.children.slice(1)) {
    const [cell] = row.children
    const combos = cell ? readKeyCombos(cell.children) : null
    if (!cell || !combos) continue
    cell.children = [
      {
        type: 'mdxJsxTextElement',
        name: 'KeyboardKeys',
        attributes: [
          expressionAttribute(
            'combos',
            JSON.stringify(combos),
            expressionProgram(valueToEstree(combos)),
          ),
        ],
        children: [],
      },
    ]
  }
}

function renderKeyboardSection(tree: Root) {
  const start = tree.children.findIndex(
    (node) => node.type === 'heading' && node.depth === 2 && headingText(node) === 'Keyboard',
  )
  if (start === -1) return
  for (const node of tree.children.slice(start + 1)) {
    if (node.type === 'heading' && node.depth <= 2) break
    if (node.type === 'table') renderKeyboardTable(node)
  }
}

function rewriteMarkdownLinks(tree: Root, file: VFile, markdownHref: (href: string) => string) {
  visit(tree, 'link', (node: Link) => {
    const href = markdownHref(node.url)
    if (href === node.url) return
    replaceSource(file, node, sourceOf(file, node).replace(node.url, href), 'markdown')
  })
}

function remarkDocs({ contentDir, paths }: RemarkDocsOptions) {
  return async function transform(tree: Root, file: VFile) {
    const relative = path.relative(contentDir, file.path).split(path.sep)
    const [section, slug, fileName] = relative
    if (relative.length !== 3 || fileName !== 'index.mdx' || !section || !slug)
      file.fail('Content pages live at content/<section>/<slug>/index.mdx')

    const demoImports = new Set<string>()

    visit(tree, (node, _index, parent) => {
      if (node.type === 'mdxjsEsm') {
        for (const name of readDemoImports(node, file)) demoImports.add(name)
        return
      }
      if (node.type === 'mdxFlowExpression' || node.type === 'mdxTextExpression')
        file.fail('MDX pages do not use JavaScript expressions', node)
      if (
        node.type === 'link' &&
        node.url.startsWith('/') &&
        !isInternalTarget(contentDir, node.url, paths.isKnownInternalHref)
      )
        reportProblem(file, `Broken internal link ${node.url}`, node)
      if (node.type === 'link' && /^\.\.?\//.test(node.url))
        file.fail(`Use an absolute site path instead of ${node.url}`, node)
      if (node.type !== 'mdxJsxFlowElement' && node.type !== 'mdxJsxTextElement') return
      const name = node.name ?? ''
      if (name === 'Demo') {
        if (node.type === 'mdxJsxTextElement' || parent !== tree)
          file.fail('<Demo> must be a top-level block', node)
        validateDemoElement(node, demoImports, file)
        return
      }
      if (!isAuthoredComponent(name) && !isFoundationBlock(name))
        file.fail(`<${name || 'fragment'}> is not a documentation component`, node)
      if (node.type === 'mdxJsxTextElement' || parent !== tree)
        file.fail(`<${name}> must be a top-level block`, node)
      const schema = isAuthoredComponent(name)
        ? authoredComponents[name]
        : foundationBlocks[name].attributes
      const result = schema.safeParse(readStringAttributes(node, file))
      if (!result.success)
        file.fail(
          `<${name}>: ${result.error.issues.map((issue) => `${issue.path.join('.') || 'props'} ${issue.message}`).join('; ')}`,
          node,
        )
    })

    if (section === 'components') checkComponentTemplate(tree, file, slug)

    const declarations: RootContent[] = []
    let apiCount = 0
    let releaseCount = 0
    let usedFoundation = false

    for (const node of tree.children) {
      if (node.type !== 'mdxJsxFlowElement') continue
      if (node.name === 'ReleaseList') {
        const { file: changelogFile, releases } = readChangelog()
        file.data._compiler?.addDependency(changelogFile)
        declarations.push(renderReleaseList(node, releases, `DocsReleases${releaseCount++}`))
        continue
      }
      if (node.name !== 'ApiReference') continue
      const attributes = readStringAttributes(node, file)
      if (attributes.module) {
        const pageAttributes = await loadModuleAttributes(path.dirname(file.path))
        const { parts, functions, problems, dependencies } = await inspectApiReference(
          attributes.module,
          pageAttributes.attributes,
        )
        for (const dependency of dependencies) file.data._compiler?.addDependency(dependency)
        if (pageAttributes.file) file.data._compiler?.addDependency(pageAttributes.file)
        for (const problem of problems) reportProblem(file, problem, node)
        const [highlightedParts, highlightedFunctions] = await Promise.all([
          Promise.all(parts.map(highlightApiPart)),
          Promise.all(functions.map(highlightApiFunction)),
        ])
        declarations.push(
          renderApiReference(
            node,
            { parts: highlightedParts, functions: highlightedFunctions },
            `DocsApi${apiCount++}`,
          ),
        )
      }
    }
    for (const node of tree.children) {
      if (node.type !== 'mdxJsxFlowElement') continue
      const name = node.name ?? ''
      if (!isFoundationBlock(name)) continue
      usedFoundation = true
      const block = foundationBlocks[name]
      const props = block.expand(block.attributes.parse(readStringAttributes(node, file)))
      node.attributes = Object.entries<JsonValue>(props).map(([key, value]) =>
        expressionAttribute(key, JSON.stringify(value), expressionProgram(valueToEstree(value))),
      )
    }
    if (usedFoundation) {
      for (const cssFile of foundationSourcePaths()) file.data._compiler?.addDependency(cssFile)
    }
    renderAlerts(tree)
    renderKeyboardSection(tree)
    rewriteMarkdownLinks(tree, file, paths.markdownHref)
    tree.children.unshift(...declarations)
  }
}

export { remarkDocs }
