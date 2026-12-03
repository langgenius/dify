type Rgba = {
  r: number
  g: number
  b: number
  a: number
}

function parseHex(hex: string): Rgba | null {
  const digits = hex.length <= 4 ? Array.from(hex, (digit) => digit + digit).join('') : hex
  if (digits.length !== 6 && digits.length !== 8) return null
  const channel = (index: number) => Number.parseInt(digits.slice(index, index + 2), 16)
  return {
    r: channel(0),
    g: channel(2),
    b: channel(4),
    a: digits.length === 8 ? channel(6) / 255 : 1,
  }
}

function parseAlpha(value: string | undefined) {
  if (value === undefined) return 1
  return value.endsWith('%') ? Number.parseFloat(value) / 100 : Number.parseFloat(value)
}

function parseColor(value: string): Rgba {
  const color = value.trim().toLowerCase()
  const hex = /^#([0-9a-f]{3,8})$/.exec(color)
  const parsedHex = hex?.[1] ? parseHex(hex[1]) : null
  if (parsedHex) return parsedHex
  const modern = /^rgba?\(\s*(\d+)\s+(\d+)\s+(\d+)\s*(?:\/\s*([\d.]+%?)\s*)?\)$/.exec(color)
  const legacy = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+%?)\s*)?\)$/.exec(color)
  const match = modern ?? legacy
  if (match) {
    const [, r = '', g = '', b = '', a] = match
    return { r: Number(r), g: Number(g), b: Number(b), a: parseAlpha(a) }
  }
  if (color === 'transparent') return { r: 0, g: 0, b: 0, a: 0 }
  throw new Error(`Unsupported color value ${value}`)
}

function isTranslucent(value: string) {
  return parseColor(value).a < 1
}

function composite(foreground: Rgba, background: Rgba): Rgba {
  const mix = (top: number, bottom: number) => top * foreground.a + bottom * (1 - foreground.a)
  return {
    r: mix(foreground.r, background.r),
    g: mix(foreground.g, background.g),
    b: mix(foreground.b, background.b),
    a: 1,
  }
}

function relativeLuminance({ r, g, b }: Rgba) {
  const linear = (channel: number) => {
    const value = channel / 255
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
}

function contrastRatio(foreground: string, background: string) {
  const surface = parseColor(background)
  if (surface.a < 1) throw new Error(`Contrast background ${background} must be opaque`)
  const text = relativeLuminance(composite(parseColor(foreground), surface))
  const base = relativeLuminance(surface)
  const ratio = (Math.max(text, base) + 0.05) / (Math.min(text, base) + 0.05)
  return Math.floor(ratio * 100) / 100
}

export { contrastRatio, isTranslucent, parseColor }
