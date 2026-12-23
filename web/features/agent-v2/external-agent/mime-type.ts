const aliases = new Map([
  ['image/jpg', 'image/jpeg'],
  ['application/x-pdf', 'application/pdf'],
  ['text/x-markdown', 'text/markdown'],
])

export function normalizeMime(value: string): string {
  const mime = value.split(';', 1)[0]?.trim().toLowerCase() ?? ''
  return aliases.get(mime) ?? mime
}
