import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import type { PluginDetail } from '@/app/components/plugins/types'
import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import { AlertDialog, AlertDialogTrigger } from '@langgenius/dify-ui/alert-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { deleteTriggerSubscriptionMutationOptions } from '@/service/trigger-queries'
import { DeleteSubscriptionDialogContent } from './delete-subscription-dialog'
import { EditModal } from './edit'

type Props = {
  data: TriggerSubscription
  pluginDetail: PluginDetail
}

const SubscriptionCard = ({ data, pluginDetail }: Props) => {
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const deleteActionsRef = useRef<AlertDialogActions>(null)
  const { mutate: deleteSubscription, isPending: isDeleting } = useMutation(
    deleteTriggerSubscriptionMutationOptions({ meta: { errorToast: false } }),
  )
  const [isShowEditModal, setIsShowEditModal] = useState(false)

  return (
    <>
      <div
        className={cn(
          'group relative cursor-pointer rounded-lg border-[0.5px] px-4 py-3 shadow-xs transition-all',
          'border-components-panel-border-subtle bg-components-panel-on-panel-item-bg',
          'hover:bg-components-panel-on-panel-item-bg-hover',
          'has-[.subscription-delete-btn:hover]:border-state-destructive-border! has-[.subscription-delete-btn:hover]:bg-state-destructive-hover!',
        )}
      >
        <div className="flex items-center justify-between">
          <div className="flex h-6 items-center gap-1">
            <span aria-hidden className="i-ri-webhook-line size-4 text-text-secondary" />
            <span className="system-md-semibold text-text-secondary">{data.name}</span>
          </div>

          <div className="flex w-0 items-center gap-1 overflow-hidden opacity-0 group-hover:w-auto group-hover:overflow-visible group-hover:opacity-100 focus-within:w-auto focus-within:overflow-visible focus-within:opacity-100 has-data-popup-open:w-auto has-data-popup-open:overflow-visible has-data-popup-open:opacity-100">
            <IconButton
              aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
              onClick={() => setIsShowEditModal(true)}
              className="transition-colors"
            >
              <span aria-hidden="true" className="i-ri-edit-line size-4" />
            </IconButton>
            <AlertDialog
              actionsRef={deleteActionsRef}
              onOpenChange={(open, details) => {
                if (!open && isDeleting && details.reason !== 'imperative-action') details.cancel()
              }}
            >
              <AlertDialogTrigger
                render={
                  <IconButton
                    aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                    tone="destructive"
                    className="subscription-delete-btn transition-colors"
                  >
                    <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
                  </IconButton>
                }
              />
              <DeleteSubscriptionDialogContent
                subscription={data}
                deleteSubscription={deleteSubscription}
                isDeleting={isDeleting}
                onDeleted={() => deleteActionsRef.current?.close()}
              />
            </AlertDialog>
          </div>
        </div>

        <div className="mt-1 flex items-center justify-between">
          {data.endpoint ? (
            <Popover>
              <PopoverTrigger
                openOnHover
                className="flex-1 truncate border-0 bg-transparent p-0 text-start system-xs-regular text-text-tertiary"
              >
                {data.endpoint}
              </PopoverTrigger>
              <PopoverContent
                side="left"
                className="max-w-[320px] px-3 py-2 system-xs-regular break-all text-text-tertiary"
              >
                {data.endpoint}
              </PopoverContent>
            </Popover>
          ) : (
            <div className="flex-1 truncate system-xs-regular text-text-tertiary">
              {data.endpoint}
            </div>
          )}
          <div className="mx-2 text-xs text-text-tertiary opacity-30">·</div>
          <div className="shrink-0 system-xs-regular text-text-tertiary">
            {data.workflows_in_use > 0
              ? t(($) => $['subscription.list.item.usedByNum'], {
                  ns: 'pluginTrigger',
                  num: data.workflows_in_use,
                })
              : t(($) => $['subscription.list.item.noUsed'], { ns: 'pluginTrigger' })}
          </div>
        </div>
      </div>

      <EditModal
        open={isShowEditModal}
        onClose={() => setIsShowEditModal(false)}
        subscription={data}
        pluginDetail={pluginDetail}
      />
    </>
  )
}

export default SubscriptionCard
