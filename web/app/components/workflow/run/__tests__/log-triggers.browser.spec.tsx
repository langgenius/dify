import type { NodeTracing } from '@/types/workflow'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import workflowLogicEn from '@/i18n/locales/en-US/workflow-logic.json'
import workflowEn from '@/i18n/locales/en-US/workflow.json'
import workflowLogicJa from '@/i18n/locales/ja-JP/workflow-logic.json'
import workflowJa from '@/i18n/locales/ja-JP/workflow.json'
import workflowLogicZh from '@/i18n/locales/zh-Hans/workflow-logic.json'
import workflowZh from '@/i18n/locales/zh-Hans/workflow.json'
import IterationLogTrigger from '../iteration-log/iteration-log-trigger'
import LoopLogTrigger from '../loop-log/loop-log-trigger'
import RetryLogTrigger from '../retry-log/retry-log-trigger'

vi.unmock('react-i18next')

const resources = {
  'en-US': { workflow: workflowEn, workflowLogic: workflowLogicEn },
  'zh-Hans': { workflow: workflowZh, workflowLogic: workflowLogicZh },
  'ja-JP': { workflow: workflowJa, workflowLogic: workflowLogicJa },
} as const

type Locale = keyof typeof resources

const step = (id: string, status: NodeRunningStatus = NodeRunningStatus.Succeeded): NodeTracing =>
  createNodeTracing({ id, status })

async function renderTriggers(
  locale: Locale,
  props: {
    iterationNode: NodeTracing
    loopNode: NodeTracing
    retryNode: NodeTracing
  },
) {
  const i18n = createInstance()
  await i18n.init({
    lng: locale,
    keySeparator: false,
    resources,
  })
  return render(
    <I18nextProvider i18n={i18n}>
      <div className="flex flex-col gap-2 bg-components-panel-bg p-3" style={{ width: 400 }}>
        <IterationLogTrigger nodeInfo={props.iterationNode} onShowIterationResultList={vi.fn()} />
        <LoopLogTrigger nodeInfo={props.loopNode} onShowLoopResultList={vi.fn()} />
        <RetryLogTrigger nodeInfo={props.retryNode} onShowRetryResultList={vi.fn()} />
      </div>
    </I18nextProvider>,
  )
}

describe('Tracing nested log triggers', () => {
  it('renders count badges for Iterations, Loops, and Retries with right-aligned error counts', async () => {
    const screen = await renderTriggers('en-US', {
      iterationNode: createNodeTracing({
        node_type: BlockEnum.Iteration,
        details: [
          [step('i-0')],
          [step('i-1', NodeRunningStatus.Failed)],
          [step('i-2')],
          [step('i-3')],
          [step('i-4')],
          [step('i-5')],
        ],
      }),
      loopNode: createNodeTracing({
        node_type: BlockEnum.Loop,
        details: [[step('l-0')], [step('l-1')], [step('l-2')]],
      }),
      retryNode: createNodeTracing({
        retryDetail: [step('r-0'), step('r-1'), step('r-2')],
      }),
    })

    const iterButton = screen.getByRole('button', { name: 'Iterations 6 1 error' })
    const loopButton = screen.getByRole('button', { name: 'Loops 3' })
    const retryButton = screen.getByRole('button', { name: 'Retries 3' })

    await expect.element(iterButton).toBeVisible()
    await expect.element(loopButton).toBeVisible()
    await expect.element(retryButton).toBeVisible()

    const countBadge = iterButton.getByText('6', { exact: true })
    const errorMeta = iterButton.getByText('1 error', { exact: true })
    expect(countBadge.element().getBoundingClientRect().right).toBeLessThan(
      errorMeta.element().getBoundingClientRect().left,
    )
  })

  it('shows right-aligned error counts for Loops when rounds fail and keeps 0-round entries visible', async () => {
    const screen = await renderTriggers('en-US', {
      iterationNode: createNodeTracing({
        node_type: BlockEnum.Iteration,
        execution_metadata: {
          total_tokens: 0,
          total_price: 0,
          currency: 'USD',
          iteration_duration_map: {},
        },
        details: [],
      }),
      loopNode: createNodeTracing({
        node_type: BlockEnum.Loop,
        details: [[step('l-0', NodeRunningStatus.Failed)], [step('l-1', NodeRunningStatus.Failed)]],
      }),
      retryNode: createNodeTracing({
        retryDetail: [],
      }),
    })

    await expect.element(screen.getByRole('button', { name: 'Iterations 0' })).toBeVisible()
    await expect.element(screen.getByRole('button', { name: 'Loops 2 2 errors' })).toBeVisible()
    await expect.element(screen.getByRole('button', { name: 'Retries 0' })).toBeVisible()
  })

  it.each<{
    locale: Locale
    iterations: string
    loops: string
    retries: string
  }>([
    {
      locale: 'zh-Hans',
      iterations: '迭代 6 1 个失败',
      loops: '循环 0',
      retries: '重试 3',
    },
    {
      locale: 'ja-JP',
      iterations: 'イテレーション 6 1 件のエラー',
      loops: 'ループ 0',
      retries: '再試行 3',
    },
  ])('renders localized badge copy for $locale', async ({ locale, iterations, loops, retries }) => {
    const screen = await renderTriggers(locale, {
      iterationNode: createNodeTracing({
        node_type: BlockEnum.Iteration,
        details: [
          [step('i-0', NodeRunningStatus.Failed)],
          [step('i-1')],
          [step('i-2')],
          [step('i-3')],
          [step('i-4')],
          [step('i-5')],
        ],
      }),
      loopNode: createNodeTracing({
        node_type: BlockEnum.Loop,
        execution_metadata: {
          total_tokens: 0,
          total_price: 0,
          currency: 'USD',
          loop_duration_map: {},
        },
        details: [],
      }),
      retryNode: createNodeTracing({
        retryDetail: [step('r-0'), step('r-1'), step('r-2')],
      }),
    })

    await expect.element(screen.getByRole('button', { name: iterations })).toBeVisible()
    await expect.element(screen.getByRole('button', { name: loops })).toBeVisible()
    await expect.element(screen.getByRole('button', { name: retries })).toBeVisible()
  })
})
