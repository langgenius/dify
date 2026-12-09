import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { useEvaluationStore, useIsEvaluationConfigDirty } from '../../store'
import EvaluationFrameworkSelector from '../evaluation-framework-selector'

const ConfigStatus = () => {
  const isDirty = useIsEvaluationConfigDirty('apps', 'app-1')
  return <output>{isDirty ? 'Unsaved' : 'Saved'}</output>
}

describe('EvaluationFrameworkSelector', () => {
  it('selects DeepEval, tracks the draft, and restores Ragas on reset', async () => {
    const user = userEvent.setup()
    act(() => useEvaluationStore.getState().ensureResource('apps', 'app-1'))
    render(
      <>
        <EvaluationFrameworkSelector resourceType="apps" resourceId="app-1" />
        <ConfigStatus />
      </>,
    )

    const trigger = screen.getByRole('combobox', { name: 'evaluation.judgeFramework.title' })
    expect(trigger).toHaveTextContent('Ragas')
    expect(screen.getByText('Saved')).toBeInTheDocument()

    await user.click(trigger)
    await user.click(await screen.findByRole('option', { name: 'DeepEval' }))

    expect(trigger).toHaveTextContent('DeepEval')
    expect(screen.getByText('Unsaved')).toBeInTheDocument()

    act(() => useEvaluationStore.getState().resetResourceConfig('apps', 'app-1'))

    expect(trigger).toHaveTextContent('Ragas')
    expect(screen.getByText('Saved')).toBeInTheDocument()
  })

  it('marks the field as required without adding the marker to its name', () => {
    act(() => useEvaluationStore.getState().ensureResource('apps', 'app-1'))
    render(<EvaluationFrameworkSelector resourceType="apps" resourceId="app-1" />)

    expect(
      screen.getByRole('combobox', { name: 'evaluation.judgeFramework.title' }),
    ).toBeInTheDocument()
    expect(screen.getByText('evaluation.judgeFramework.title').textContent).toBe(
      'evaluation.judgeFramework.title',
    )
    expect(screen.getByText('*')).toHaveAttribute('aria-hidden', 'true')
  })

  it.each([
    {
      edition: 'CLOUD',
      href: 'https://docs.dify.ai/en/cloud/use-dify/evaluate/metrics#choose-a-framework',
    },
    {
      edition: 'ENTERPRISE',
      href: 'https://enterprise-docs.dify.ai/en/use/evaluate/metrics#choose-a-framework',
    },
  ] as const)(
    'explains the framework choice and links to the $edition docs',
    async ({ edition, href }) => {
      const user = userEvent.setup()
      act(() => useEvaluationStore.getState().ensureResource('apps', 'app-1'))
      renderWithConsoleQuery(
        <EvaluationFrameworkSelector resourceType="apps" resourceId="app-1" />,
        { systemFeatures: { deployment_edition: edition } },
      )

      await user.click(screen.getByRole('button', { name: 'evaluation.judgeFramework.title' }))

      expect(await screen.findByText(/evaluation\.judgeFramework\.description/)).toBeInTheDocument()
      expect(screen.getByRole('link', { name: /common\.operation\.learnMore/ })).toHaveAttribute(
        'href',
        href,
      )
    },
  )
})
