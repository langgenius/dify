import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import EvaluationPreviewLayout from '../preview-layout'
import EvaluationUpgradePreview from '../upgrade-preview'

vi.mock('@/app/components/billing/upgrade-btn', () => ({
  default: ({ loc }: { loc?: string }) => <button type="button">Upgrade from {loc}</button>,
}))

const renderPreview = (resourceType: 'apps' | 'datasets') =>
  renderWithConsoleQuery(<EvaluationUpgradePreview resourceType={resourceType} />, {
    systemFeatures: { deployment_edition: 'CLOUD' },
  })

describe('EvaluationUpgradePreview', () => {
  it('shows an empty configuration that cannot be changed, with an upgrade card', () => {
    renderPreview('apps')

    expect(screen.getByText('evaluation.upgradePreview.title')).toBeInTheDocument()
    expect(screen.getByText('evaluation.upgradePreview.description')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Upgrade from evaluation-preview' }),
    ).toBeInTheDocument()
    expect(screen.getByText('evaluation.conditions.emptyDescription')).toBeInTheDocument()
    expect(screen.getByText('evaluation.batch.noticeDescription')).toBeInTheDocument()
    expect(screen.queryByText('Faithfulness')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /evaluation\.metrics\.add/ })).toBeDisabled()
    expect(
      screen.getByRole('button', { name: /evaluation\.conditions\.addCondition/ }),
    ).toBeDisabled()
    expect(screen.getByRole('button', { name: /evaluation\.batch\.uploadAndRun/ })).toBeDisabled()
  })

  it('does not offer to add metrics to a knowledge base, which has a fixed list', () => {
    renderPreview('datasets')

    expect(screen.getByText('evaluation.upgradePreview.title')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /evaluation\.metrics\.add/ }),
    ).not.toBeInTheDocument()
  })

  it('shares its read-only layout without the upgrade card, keeping the docs link usable', () => {
    renderWithConsoleQuery(<EvaluationPreviewLayout resourceType="snippets" />, {
      systemFeatures: { deployment_edition: 'CLOUD' },
    })

    expect(screen.queryByText('evaluation.upgradePreview.title')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Upgrade from/ })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: /common\.operation\.learnMore/ })).toHaveAttribute(
      'href',
      expect.stringContaining('/use-dify/evaluate/run-evaluations'),
    )
    expect(screen.getByRole('button', { name: /evaluation\.metrics\.add/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /evaluation\.batch\.uploadAndRun/ })).toBeDisabled()
  })

  it('marks the framework and judge model as required and keeps the framework help usable', async () => {
    const user = userEvent.setup()
    renderWithConsoleQuery(<EvaluationPreviewLayout resourceType="apps" />, {
      systemFeatures: { deployment_edition: 'CLOUD' },
    })

    expect(screen.getByRole('combobox', { name: 'evaluation.judgeFramework.title' })).toBeDisabled()
    const markers = screen.getAllByText('*')
    expect(markers).toHaveLength(2)
    markers.forEach((marker) => expect(marker).toHaveAttribute('aria-hidden', 'true'))

    await user.click(screen.getByRole('button', { name: 'evaluation.judgeFramework.title' }))

    expect(await screen.findByText(/evaluation\.judgeFramework\.description/)).toBeInTheDocument()
    expect(
      screen
        .getAllByRole('link', { name: /common\.operation\.learnMore/ })
        .map((link) => link.getAttribute('href')),
    ).toContain('https://docs.dify.ai/en/cloud/use-dify/evaluate/metrics#choose-a-framework')
  })
})
