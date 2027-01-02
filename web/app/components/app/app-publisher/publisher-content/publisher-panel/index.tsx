import type { PopoverProps } from '@langgenius/dify-ui/popover'
import type { ComponentProps } from 'react'
import type { AppPublisherProps } from '../../types'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { WorkflowLaunchDialog } from '@/app/components/app/overview/workflow-launch-dialog'
import { BuiltInPublisher } from '../../built-in-publisher'
import { PublisherEnvironmentFlow } from '../../environment-deployment-flow'

type PublisherPanelProps = Pick<AppPublisherProps, 'alignOffset' | 'disabled'> &
  Required<Pick<PopoverProps, 'open' | 'onOpenChange'>> & {
    builtInPublisher: Omit<ComponentProps<typeof BuiltInPublisher>, 'keyboardTarget'>
    environmentPublisher: Omit<
      ComponentProps<typeof PublisherEnvironmentFlow>,
      'onConfigurationOpenChange'
    >
    environmentPublisherKey: string
    showBuiltInPublisher: boolean
    workflowLaunch: ComponentProps<typeof WorkflowLaunchDialog>
  }

export function PublisherPanel({
  builtInPublisher,
  alignOffset,
  disabled = false,
  environmentPublisher,
  environmentPublisherKey,
  onOpenChange,
  open,
  showBuiltInPublisher,
  workflowLaunch,
}: PublisherPanelProps) {
  const popupRef = useRef<HTMLDivElement>(null)
  const { t } = useTranslation(['workflow'])
  const [deploymentConfigurationOpen, setDeploymentConfigurationOpen] = useState(false)
  const handleOpenChange: NonNullable<PopoverProps['onOpenChange']> = (nextOpen, eventDetails) => {
    const isOutsideDismiss =
      eventDetails.reason === 'outside-press' || eventDetails.reason === 'focus-out'
    if (!nextOpen && deploymentConfigurationOpen && isOutsideDismiss) {
      eventDetails.cancel()
      return
    }

    if (!nextOpen) setDeploymentConfigurationOpen(false)
    onOpenChange(nextOpen, eventDetails)
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger
        render={
          <Button variant="primary" className="py-2 ps-3 pe-2" disabled={disabled}>
            {t(($) => $['common.publish'], { ns: 'workflow' })}
            <span className="i-ri-arrow-down-s-line size-4 text-components-button-primary-text" />
          </Button>
        }
      />
      <PopoverContent
        ref={popupRef}
        align="end"
        sideOffset={4}
        alignOffset={alignOffset}
        className="border-none bg-transparent shadow-none"
      >
        <div className="flex max-h-[calc(100dvh-32px)] w-88 flex-col overflow-hidden rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl shadow-shadow-shadow-5">
          {showBuiltInPublisher ? (
            <BuiltInPublisher {...builtInPublisher} keyboardTarget={popupRef} />
          ) : (
            <PublisherEnvironmentFlow
              key={environmentPublisherKey}
              {...environmentPublisher}
              onConfigurationOpenChange={setDeploymentConfigurationOpen}
            />
          )}
        </div>
      </PopoverContent>
      <WorkflowLaunchDialog {...workflowLaunch} />
    </Popover>
  )
}
