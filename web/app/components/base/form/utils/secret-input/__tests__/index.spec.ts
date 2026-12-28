// @vitest-environment node

import { FieldApi, FormApi } from '@tanstack/react-form'
import { FormTypeEnum } from '../../../types'
import { getValuesKeepingSavedSecrets } from '../index'

const schemas = [
  { name: 'token', type: FormTypeEnum.secretInput, label: 'Token', required: true },
  { name: 'name', type: FormTypeEnum.textInput, label: 'Name', required: true },
]
const KEEP = '[__HIDDEN__]'
type Values = { token?: string; name: string }

function startSession(defaultValues: Values) {
  const form = new FormApi({ onSubmitMeta: {}, defaultValues })
  onTestFinished(form.mount())
  return {
    form,
    showToken: () => new FieldApi({ form, name: 'token' }).mount(),
    submit: (savedValues: Record<string, unknown>) =>
      getValuesKeepingSavedSecrets(schemas, form, savedValues),
  }
}

describe('getValuesKeepingSavedSecrets', () => {
  const saved = { token: 'ab****yz', name: 'Alice' }

  it('keeps an unchanged secret whether or not its field was ever shown', () => {
    const { form, showToken, submit } = startSession(saved)
    expect(submit(saved)).toEqual({ token: KEEP, name: 'Alice' })
    onTestFinished(showToken())
    expect(submit(saved)).toEqual({ token: KEEP, name: 'Alice' })
    expect(form.state.values.token).toBe('ab****yz')
  })

  it.each([
    { edit: 'a replacement', value: 'new-token', expected: 'new-token' },
    { edit: 'a cleared secret', value: '', expected: '' },
    { edit: 'an edit undone by hand', value: 'ab****yz', expected: KEEP },
  ])('sends $edit for what it reads', ({ value, expected }) => {
    const { form, showToken, submit } = startSession(saved)
    onTestFinished(showToken())
    form.setFieldValue('token', 'something-else')
    form.setFieldValue('token', value)
    expect(submit(saved)).toEqual({ token: expected, name: 'Alice' })
  })

  it('sends an edit after its field is hidden again', () => {
    const { form, showToken, submit } = startSession(saved)
    const hideToken = showToken()
    form.setFieldValue('token', 'new-token')
    hideToken()
    expect(submit(saved)).toEqual({ token: 'new-token', name: 'Alice' })
  })

  it.each([{ savedValues: {} }, { savedValues: { token: '' } }, { savedValues: { token: null } }])(
    'sends a default for a secret the server has not saved ($savedValues)',
    ({ savedValues }) => {
      const { showToken, submit } = startSession({ token: 'schema-default', name: 'Alice' })
      onTestFinished(showToken())
      expect(submit(savedValues)).toEqual({ token: 'schema-default', name: 'Alice' })
    },
  )

  it('leaves other field types alone', () => {
    const { submit } = startSession(saved)
    expect(submit(saved).name).toBe('Alice')
  })
})
