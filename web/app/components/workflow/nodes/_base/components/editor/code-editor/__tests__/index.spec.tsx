import type { EditorProps } from '@monaco-editor/react'
import { render, screen } from '@testing-library/react'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { VarType } from '@/app/components/workflow/types'
import CodeEditor from '..'
import DefaultValue from '../../../error-handle/default-value'

vi.mock('@monaco-editor/react', () => ({
  default: ({ value }: EditorProps) => <textarea readOnly value={value} />,
  loader: { config: vi.fn() },
}))

vi.mock('@/hooks/use-theme', () => ({
  default: () => ({ theme: 'light' }),
}))

const jsonObjectSchema = {
  type: 'object',
  properties: {
    id: { type: 'string' },
    name: { type: 'string' },
  },
  required: ['id', 'name'],
}

describe('CodeEditor', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should pass an object schema to Monaco as JSON text', () => {
    render(<CodeEditor language={CodeLanguage.json} value={jsonObjectSchema} noWrapper />)

    expect(screen.getByRole('textbox')).toHaveValue(JSON.stringify(jsonObjectSchema, null, 2))
  })

  it('should display an empty array as JSON text in the error handling default value editor', () => {
    render(
      <DefaultValue
        forms={[{ key: 'json', type: VarType.arrayObject, value: [] }]}
        onFormChange={vi.fn()}
      />,
    )

    expect(screen.getByRole('textbox')).toHaveValue('[]')
  })
})
