// @vitest-environment node

import { isErrorHandled } from '@/service/handled-error'
import {
  HumanInputSubmissionPreparationError,
  prepareHumanInputFormSubmission,
} from '@/service/human-input-submission'

afterEach(() => vi.useRealTimers())

it('reports a disposed or failed reconnect instead of treating it as a successful submission', async () => {
  await expect(
    prepareHumanInputFormSubmission(() => Promise.resolve(false)),
  ).rejects.toBeInstanceOf(HumanInputSubmissionPreparationError)
})

it('times out when workflow readiness never arrives', async () => {
  vi.useFakeTimers()
  const pending = prepareHumanInputFormSubmission(() => new Promise<boolean>(() => {}))
  await Promise.all([
    expect(pending).rejects.toBeInstanceOf(HumanInputSubmissionPreparationError),
    vi.advanceTimersByTimeAsync(15_000),
  ])
})

it('clears its timeout after readiness succeeds', async () => {
  vi.useFakeTimers()
  await prepareHumanInputFormSubmission(() => Promise.resolve(true))
  expect(vi.getTimerCount()).toBe(0)
})

it('marks its failure handled because the form renders it inline', async () => {
  const error = await prepareHumanInputFormSubmission(() => Promise.resolve(false)).catch(
    (caught: unknown) => caught,
  )

  expect(isErrorHandled(error)).toBe(true)
})
