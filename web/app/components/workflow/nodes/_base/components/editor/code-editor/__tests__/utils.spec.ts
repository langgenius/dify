import { serializeCodeEditorValue } from '../utils'

describe('serializeCodeEditorValue', () => {
  it('should serialize objects with or without pretty printing enabled', () => {
    const schema = {
      type: 'object',
      properties: { id: { type: 'string' } },
    }

    expect(serializeCodeEditorValue(schema)).toBe(JSON.stringify(schema, null, 2))
    expect(serializeCodeEditorValue(schema, true)).toBe(JSON.stringify(schema, null, 2))
  })

  it('should preserve existing JSON text without double encoding it', () => {
    expect(serializeCodeEditorValue('{"type":"object"}')).toBe('{"type":"object"}')
  })

  it('should return empty text for missing values', () => {
    expect(serializeCodeEditorValue(undefined)).toBe('')
    expect(serializeCodeEditorValue(null as never)).toBe('')
  })

  it.each([false, true])('should return empty text for circular values when pretty printing is %s', (pretty) => {
    const circular: Record<string, unknown> = {}
    circular.self = circular

    expect(serializeCodeEditorValue(circular, pretty)).toBe('')
  })
})
