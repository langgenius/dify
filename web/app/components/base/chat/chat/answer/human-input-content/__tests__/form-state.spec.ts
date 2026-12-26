// @vitest-environment node

import type { ChatItem } from '../../../../types'
import type { HumanInputFilledFormData, HumanInputFormData } from '@/types/workflow'
import { areMessagePropsEqual } from '../../../utils'
import {
  updateFilledHumanInputForm,
  updateHumanInputFormTimeout,
  updatePendingHumanInputForm,
} from '../form-state'

const createPendingForm = (form_id: string): HumanInputFormData => ({
  form_id,
  node_id: 'tool',
  node_title: 'Workflow Tool',
  form_content: `Approval ${form_id}`,
  inputs: [],
  actions: [],
  form_token: `token-${form_id}`,
  display_in_ui: true,
  expiration_time: 100,
  resolved_default_values: {},
})
const filledForm: HumanInputFilledFormData = {
  form_id: 'second',
  node_id: 'tool',
  node_title: 'Workflow Tool',
  rendered_content: 'Approved',
  action_id: 'approve',
  action_text: 'Approve',
}

it('updates only the addressed form when several forms share a Tool node', () => {
  const state: Parameters<typeof updatePendingHumanInputForm>[0] = {}
  const first = createPendingForm('first')
  const second = createPendingForm('second')
  updatePendingHumanInputForm(state, first)
  updatePendingHumanInputForm(state, second)
  updatePendingHumanInputForm(state, { ...second, form_token: 'refreshed' })
  updateHumanInputFormTimeout(state, { ...second, expiration_time: 200 })
  updateHumanInputFormTimeout(state, { ...createPendingForm('missing'), expiration_time: 300 })

  expect(state.humanInputFormDataList).toEqual([
    first,
    { ...second, form_token: 'refreshed', expiration_time: 200 },
  ])

  updateFilledHumanInputForm(state, filledForm)
  updateFilledHumanInputForm(state, { ...filledForm, rendered_content: 'Replayed approval' })
  updateHumanInputFormTimeout(state, { ...second, expiration_time: 300 })

  expect(state.humanInputFormDataList).toEqual([first])
  expect(state.humanInputFilledFormDataList).toEqual([
    {
      ...filledForm,
      rendered_content: 'Replayed approval',
      form_content: second.form_content,
      inputs: [],
    },
  ])
  updateFilledHumanInputForm(state, { ...filledForm, form_id: 'first' })
  expect(state.humanInputFormDataList).toEqual([])
  expect(state.humanInputFilledFormDataList?.map((form) => form.form_id)).toEqual([
    'second',
    'first',
  ])
})

it('accepts submitted replay without a pending form and ignores its later timeout', () => {
  const state: Parameters<typeof updateFilledHumanInputForm>[0] = {}
  updateFilledHumanInputForm(state, filledForm)
  updateFilledHumanInputForm(state, filledForm)
  updateHumanInputFormTimeout(state, { ...filledForm, expiration_time: 200 })
  expect(state).toEqual({ humanInputFilledFormDataList: [filledForm] })
})

it('lets a memoized paused answer re-render after each form update', () => {
  const pending = createPendingForm('first')
  const paused: ChatItem = {
    id: 'answer',
    content: '',
    isAnswer: true,
    humanInputFormDataList: [pending],
  }
  // The chat streams each update into a shallow copy of the answer while nothing is responding.
  const updateAnswer = (previous: ChatItem, update: (next: ChatItem) => void) => {
    const next = { ...previous }
    update(next)
    expect(
      areMessagePropsEqual(
        { item: previous, responding: false },
        { item: next, responding: false },
      ),
    ).toBe(false)
    return next
  }

  const timedOut = updateAnswer(paused, (next) =>
    updateHumanInputFormTimeout(next, { ...pending, expiration_time: 50 }),
  )
  expect(paused.humanInputFormDataList).toEqual([pending])
  const required = updateAnswer(timedOut, (next) =>
    updatePendingHumanInputForm(next, createPendingForm('second')),
  )
  updateAnswer(required, (next) =>
    updateFilledHumanInputForm(next, { ...filledForm, form_id: 'first' }),
  )
})
