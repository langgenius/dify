type CustomProperty = {
  name: string
  value: string
}

function stripComments(source: string) {
  return source.replace(/\/\*[\s\S]*?\*\//g, '')
}

function readBlock(source: string, header: RegExp, file: string) {
  const match = header.exec(source)
  if (!match) throw new Error(`${file}: no block matches ${header}`)
  const start = match.index + match[0].length
  let depth = 1
  for (let index = start; index < source.length; index++) {
    if (source[index] === '{') depth++
    if (source[index] === '}') depth--
    if (depth === 0) return source.slice(start, index)
  }
  throw new Error(`${file}: unclosed block after ${header}`)
}

function readCustomProperties(block: string): CustomProperty[] {
  return Array.from(block.matchAll(/--([\w-]+)\s*:([^;]+);/g), ([, name = '', value = '']) => ({
    name,
    value: value.replace(/\s+/g, ' ').trim(),
  }))
}

function readThemeBlock(source: string, file: string, inline: boolean) {
  const header = inline ? /@theme\s+inline\s*\{/ : /@theme\s*\{/
  return readCustomProperties(readBlock(stripComments(source), header, file))
}

function readThemeSelector(source: string, theme: 'light' | 'dark', file: string) {
  return readCustomProperties(
    readBlock(stripComments(source), new RegExp(`html\\[data-theme='${theme}'\\]\\s*\\{`), file),
  )
}

type UtilityRule = {
  name: string
  declarations: Record<string, string>
}

function readUtilities(source: string): UtilityRule[] {
  return Array.from(
    stripComments(source).matchAll(/@utility\s+([\w-]+)\s*\{([^}]*)\}/g),
    ([, name = '', body = '']) => ({
      name,
      declarations: Object.fromEntries(
        Array.from(body.matchAll(/([\w-]+)\s*:([^;]+);/g), ([, property = '', value = '']) => [
          property,
          value.trim(),
        ]),
      ),
    }),
  )
}

export { readThemeBlock, readThemeSelector, readUtilities }

export type { CustomProperty, UtilityRule }
