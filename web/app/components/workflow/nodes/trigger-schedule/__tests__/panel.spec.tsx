import type { ScheduleTriggerNodeType } from '../types'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { BlockEnum } from '@/app/components/workflow/types'
import { renderNodePanel } from '../../__tests__/render-node-panel'
import Panel from '../panel'

// Execution previews own their scheduling service; this suite edits the persisted schedule.
vi.mock('../components/next-execution-times', () => ({ default: () => null }))

const createData = (overrides: Partial<ScheduleTriggerNodeType> = {}): ScheduleTriggerNodeType => ({
  title: 'Schedule Trigger',
  desc: '',
  type: BlockEnum.TriggerSchedule,
  mode: 'visual',
  frequency: 'daily',
  timezone: 'UTC',
  visual_config: {
    time: '11:30 AM',
    weekdays: ['mon'],
    on_minute: 15,
    monthly_days: [1],
  },
  ...overrides,
})

const renderPanel = (data = createData(), readOnly = false) =>
  renderNodePanel(Panel, data, {
    initialStoreState: { canvasReadOnly: readOnly },
  })
const cronButton = () =>
  screen.getByRole('button', {
    name: 'workflowIntegrations.nodes.triggerSchedule.useCronExpression',
  })
const frequencyPicker = () => screen.getByRole('combobox', { name: /frequencyLabel/ })

describe('TriggerSchedulePanel', () => {
  it('lets a read-only workflow browse the time without editing it', async () => {
    const user = userEvent.setup()
    const { data } = renderPanel(createData(), true)
    const trigger = screen.getByRole('button', { name: /11:30 AM.*UTC/ })
    expect(trigger).toHaveAttribute('data-readonly')
    await user.click(trigger)
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    const [hours] = screen.getAllByRole('listbox')
    await user.click(within(hours!).getByRole('option', { name: '2' }))
    expect(within(hours!).getByRole('option', { name: '11' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.queryByRole('button', { name: /operation\.ok/i })).not.toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(data()).toMatchObject(createData())
  })

  it('saves frequency and time before switching to cron mode', async () => {
    const user = userEvent.setup()
    const { data } = renderPanel()
    await user.click(frequencyPicker())
    await user.click(
      screen.getByRole('option', {
        name: 'workflowIntegrations.nodes.triggerSchedule.frequency.weekly',
      }),
    )
    await user.click(screen.getByText('workflow.nodes.triggerSchedule.time', { exact: true }))
    const trigger = screen.getByRole('button', { name: /11:30 AM.*UTC/ })
    expect(trigger).toHaveFocus()
    await user.keyboard('{Enter}')
    await user.click(screen.getByRole('option', { name: '2' }))
    await user.click(screen.getByText('45'))
    await user.click(screen.getByText('PM'))
    await user.click(screen.getByRole('button', { name: /operation\.ok/i }))
    expect(data()).toMatchObject({
      frequency: 'weekly',
      visual_config: { time: '2:45 PM' },
      timezone: 'UTC',
    })
    expect(screen.getByRole('button', { name: /2:45 PM.*UTC/ })).toBeInTheDocument()
    await user.click(cronButton())
    expect(data().mode).toBe('cron')
    expect(
      screen.getByRole('textbox', { name: 'workflow.nodes.triggerSchedule.cronExpression' }),
    ).toBeInTheDocument()
  })

  it('updates weekly and monthly selections while preserving other schedule settings', async () => {
    const user = userEvent.setup()
    const { data } = renderPanel(createData({ frequency: 'weekly' }))
    await user.click(screen.getByRole('button', { name: 'Wed' }))
    expect(data().visual_config?.weekdays).toEqual(['mon', 'wed'])
    await user.click(frequencyPicker())
    await user.click(
      screen.getByRole('option', {
        name: 'workflowIntegrations.nodes.triggerSchedule.frequency.monthly',
      }),
    )
    await user.click(
      screen.getByRole('button', {
        name: 'workflowIntegrations.nodes.triggerSchedule.lastDay',
        pressed: false,
      }),
    )
    expect(data()).toMatchObject({
      frequency: 'monthly',
      timezone: 'UTC',
      visual_config: { monthly_days: [1, 'last'], time: '11:30 AM' },
    })
  })

  it('saves an edited cron expression', async () => {
    const user = userEvent.setup()
    const { data } = renderPanel(
      createData({ mode: 'cron', frequency: undefined, cron_expression: '0 0 * * *' }),
    )
    const input = screen.getByRole('textbox', {
      name: 'workflow.nodes.triggerSchedule.cronExpression',
    })
    await user.clear(input)
    await user.type(input, '*/5 * * * *')
    expect(data().cron_expression).toBe('*/5 * * * *')
    expect(input).toHaveValue('*/5 * * * *')
  })

  it('uses daily and empty cron defaults when schedule values are missing', async () => {
    const user = userEvent.setup()
    renderPanel(createData({ frequency: undefined }))
    expect(frequencyPicker()).toHaveTextContent(
      'workflowIntegrations.nodes.triggerSchedule.frequency.daily',
    )
    expect(screen.getByRole('button', { name: /11:30 AM/ })).toBeInTheDocument()
    await user.click(cronButton())
    expect(
      screen.getByRole('textbox', { name: 'workflow.nodes.triggerSchedule.cronExpression' }),
    ).toHaveValue('')
  })

  it('saves the hourly minute selected with the slider', async () => {
    const user = userEvent.setup()
    const { data } = renderPanel(createData({ frequency: 'hourly' }))
    screen.getByRole('slider').focus()
    await user.keyboard('{ArrowRight}')
    expect(data().visual_config?.on_minute).toBe(16)
  })

  async function renderReadOnlySchedule(frequency: 'weekly' | 'monthly' | 'hourly') {
    const user = userEvent.setup()
    const initial = createData({ frequency })
    const { data } = renderPanel(initial, true)
    expect(cronButton()).toBeDisabled()
    await user.click(cronButton())
    expect(frequencyPicker()).toBeDisabled()
    return { user, initial, data }
  }

  it.each([
    { frequency: 'weekly' as const, dayLabel: 'Wed' },
    { frequency: 'monthly' as const, dayLabel: '2' },
  ])('disables schedule editing in read-only $frequency mode', async ({ frequency, dayLabel }) => {
    const { user, initial, data } = await renderReadOnlySchedule(frequency)
    const day = screen.getByRole('button', { name: dayLabel })
    expect(day).toBeDisabled()
    await user.click(day)
    expect(data()).toMatchObject(initial)
  })

  it('disables schedule editing in read-only hourly mode', async () => {
    const { initial, data } = await renderReadOnlySchedule('hourly')
    expect(screen.getByRole('slider')).toBeDisabled()
    expect(data()).toMatchObject(initial)
  })

  it('keeps cron expressions read-only when editing is denied', async () => {
    const user = userEvent.setup()
    const initial = createData({ mode: 'cron', cron_expression: '0 0 * * *' })
    const { data } = renderPanel(initial, true)
    const input = screen.getByRole('textbox', {
      name: 'workflow.nodes.triggerSchedule.cronExpression',
    })
    await user.type(input, '5')
    expect(input).toHaveValue('0 0 * * *')
    expect(data()).toMatchObject(initial)
  })
})
