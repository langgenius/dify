import type { Element, ElementContent, Root } from 'hast'
import type {
  ApiFunction,
  ApiFunctionView,
  ApiPart,
  ApiPartView,
  ApiProp,
  ApiPropView,
  ApiReturn,
  ApiReturnView,
} from '../data/api-reference'
import type { SyntaxColor, SyntaxToken } from '../data/syntax'
import { syntaxColors } from '../data/syntax'
import { docsHighlighter } from './highlighter'

const typePrefix = 'type T = '
const functionPrefix = 'declare function '

const highlighter = docsHighlighter({ transformers: [] })

let languagesReady: Promise<void> | undefined

function isSyntaxColor(value: string): value is SyntaxColor {
  return syntaxColors.some((color) => color === value)
}

function tokenColor(element: Element): SyntaxColor {
  const style = element.properties.style
  const name = typeof style === 'string' ? /--docs-syntax-([a-z]+)/.exec(style)?.[1] : undefined
  return name && isSyntaxColor(name) ? name : 'plain'
}

function collectTokens(nodes: ElementContent[], color: SyntaxColor, tokens: SyntaxToken[]) {
  for (const node of nodes) {
    if (node.type === 'text') {
      const previous = tokens.at(-1)
      if (previous?.color === color) previous.text += node.value
      else tokens.push({ text: node.value, color })
    } else if (node.type === 'element') {
      if (node.tagName === 'br') {
        const previous = tokens.at(-1)
        if (previous?.color === 'plain') previous.text += '\n'
        else tokens.push({ text: '\n', color: 'plain' })
      } else {
        collectTokens(node.children, node.tagName === 'span' ? tokenColor(node) : color, tokens)
      }
    }
  }
}

function dropPrefix(tokens: SyntaxToken[], length: number) {
  let remaining = length
  const output: SyntaxToken[] = []
  for (const token of tokens) {
    if (remaining >= token.text.length) {
      remaining -= token.text.length
      continue
    }
    output.push({ text: token.text.slice(remaining), color: token.color })
    remaining = 0
  }
  return output
}

async function highlightPrefixed(prefix: string, code: string): Promise<SyntaxToken[]> {
  languagesReady ??= Promise.resolve(highlighter.loadLanguage?.('ts')).then(() => undefined)
  await languagesReady
  const root: Root = highlighter.codeToHast(`${prefix}${code}`, {
    lang: 'ts',
    structure: 'inline',
    meta: { __raw: '' },
  })
  const tokens: SyntaxToken[] = []
  collectTokens(
    root.children.filter((node): node is ElementContent => node.type !== 'doctype'),
    'plain',
    tokens,
  )
  return dropPrefix(tokens, prefix.length)
}

function highlightType(type: string): Promise<SyntaxToken[]> {
  return highlightPrefixed(typePrefix, type)
}

function highlightSignature(signature: string): Promise<SyntaxToken[]> {
  return highlightPrefixed(functionPrefix, signature)
}

async function highlightProp(prop: ApiProp): Promise<ApiPropView> {
  const [typeTokens, defaultTokens] = await Promise.all([
    highlightType(prop.type),
    prop.default === null ? null : highlightType(prop.default),
  ])
  return { ...prop, typeTokens, defaultTokens }
}

async function highlightReturn(value: ApiReturn): Promise<ApiReturnView> {
  const [typeTokens, callSignatureTokens, members] = await Promise.all([
    highlightType(value.type),
    Promise.all(value.callSignatures.map(highlightType)),
    Promise.all(value.members.map(highlightProp)),
  ])
  return { ...value, typeTokens, callSignatureTokens, members }
}

async function highlightApiFunction(fn: ApiFunction): Promise<ApiFunctionView> {
  const [signatureTokens, parameters, returns] = await Promise.all([
    highlightSignature(fn.signature),
    Promise.all(fn.parameters.map(highlightProp)),
    fn.returns ? highlightReturn(fn.returns) : null,
  ])
  return { ...fn, signatureTokens, parameters, returns }
}

async function highlightApiPart(part: ApiPart): Promise<ApiPartView> {
  const [props, inheritedProps] = await Promise.all([
    Promise.all(part.props.map(highlightProp)),
    part.inherited ? Promise.all(part.inherited.props.map(highlightProp)) : null,
  ])
  return {
    ...part,
    props,
    inherited:
      part.inherited && inheritedProps ? { ...part.inherited, props: inheritedProps } : null,
  }
}

export { highlightApiFunction, highlightApiPart, highlightType }
