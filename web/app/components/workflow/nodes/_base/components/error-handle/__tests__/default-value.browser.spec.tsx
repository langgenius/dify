import type { DefaultValueForm } from '../types'
import type { CodeNodeType } from '@/app/components/workflow/nodes/code/types'
import { useState } from 'react'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import DefaultValue from '../default-value'
import { getDefaultValue } from '../utils'

// boundary: isolate Monaco's worker and auto-completion while keeping the default-value editor real.
vi.mock('@monaco-editor/react', () => ({
  default: ({ value, onChange }: { value: string; onChange: (value: string) => void }) => (
    <textarea
      aria-label="JSON default value"
      value={value}
      onChange={(event) => onChange(event.target.value)}
    />
  ),
  loader: { config: vi.fn() },
}))

const codeNode: CodeNodeType = {
  title: 'Code',
  desc: '',
  type: BlockEnum.Code,
  code_language: CodeLanguage.python3,
  code: '',
  variables: [],
  outputs: {
    flag: { type: VarType.boolean, children: null },
    flags: { type: VarType.arrayBoolean, children: null },
  },
}

function DefaultValues() {
  const [forms, setForms] = useState<DefaultValueForm[]>(() => getDefaultValue(codeNode))
  return (
    <>
      <DefaultValue
        forms={forms}
        onFormChange={(changed) =>
          setForms((previous) =>
            previous.map((form) => (form.key === changed.key ? changed : form)),
          )
        }
      />
      <output aria-label="Saved defaults">{JSON.stringify(forms)}</output>
    </>
  )
}

it('initializes and edits boolean defaults while preserving their types', async () => {
  onTestFinished(guardUnexpectedFetch())
  const screen = await renderWorkflowBrowserComponent(<DefaultValues />)
  const saved = screen.getByRole('status', { name: 'Saved defaults' })
  await expect.element(saved).toHaveTextContent(
    JSON.stringify([
      { key: 'flag', type: VarType.boolean, value: false },
      { key: 'flags', type: VarType.arrayBoolean, value: '[]' },
    ]),
  )

  const flag = screen.getByRole('switch', { name: 'flag', exact: true })
  await expect.element(flag).not.toBeChecked()
  await screen.getByText('flag', { exact: true }).click()
  await expect.element(flag).toBeChecked()
  await screen.getByRole('textbox', { name: 'JSON default value' }).fill('[true,false]')
  await expect.element(saved).toHaveTextContent(
    JSON.stringify([
      { key: 'flag', type: VarType.boolean, value: true },
      { key: 'flags', type: VarType.arrayBoolean, value: '[true,false]' },
    ]),
  )
  await flag.click()
  await expect.element(saved).toHaveTextContent(
    JSON.stringify([
      { key: 'flag', type: VarType.boolean, value: false },
      { key: 'flags', type: VarType.arrayBoolean, value: '[true,false]' },
    ]),
  )
})
