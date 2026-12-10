import type { EmailConfig } from '../../types'
import type { Node, NodeOutPutVar } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Input } from '@langgenius/dify-ui/input'
import { Switch } from '@langgenius/dify-ui/switch'
import { useSuspenseQuery } from '@tanstack/react-query'
import { memo, useCallback, useId, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import MailBodyInput from './mail-body-input'
import Recipient from './recipient'

const i18nPrefix = 'nodes.humanInput'

type EmailConfigureModalProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: (data: EmailConfig) => void
  config?: EmailConfig
  nodesOutputVars?: NodeOutPutVar[]
  availableNodes?: Node[]
}

const EMPTY_NODES_OUTPUT_VARS: NodeOutPutVar[] = []
const EMPTY_NODES: Node[] = []

const EmailConfigureModal = ({
  open,
  onOpenChange,
  onConfirm,
  config,
  nodesOutputVars = EMPTY_NODES_OUTPUT_VARS,
  availableNodes = EMPTY_NODES,
}: EmailConfigureModalProps) => {
  const { t } = useTranslation(['common', 'workflow', 'workflowHumanInput'])
  const subjectId = useId()
  const bodyLabelId = useId()
  const debugModeId = useId()
  const debugDescriptionId = useId()
  const { data: email } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.email,
  })
  const [recipients, setRecipients] = useState(
    config?.recipients || { whole_workspace: false, items: [] },
  )
  const [subject, setSubject] = useState(config?.subject || '')
  const [body, setBody] = useState(config?.body || '{{#url#}}')
  const [debugMode, setDebugMode] = useState(config?.debug_mode || false)

  const checkValidConfig = useCallback(() => {
    if (!subject.trim()) {
      toast.error(
        t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.subjectRequired`], {
          ns: 'workflowHumanInput',
        }),
      )
      return false
    }
    if (!body.trim()) {
      toast.error(
        t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.bodyRequired`], {
          ns: 'workflowHumanInput',
        }),
      )
      return false
    }
    if (!/\{\{#url#\}\}/.test(body.trim())) {
      toast.error(
        t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.bodyMustContainRequestURL`], {
          ns: 'workflowHumanInput',
          field: t(($) => $['promptEditor.requestURL.item.title'], { ns: 'common' }),
        }),
      )
      return false
    }
    if (!recipients || (recipients.items.length === 0 && !recipients.whole_workspace)) {
      toast.error(
        t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.recipientsRequired`], {
          ns: 'workflowHumanInput',
        }),
      )
      return false
    }
    return true
  }, [recipients, subject, body, t])

  const handleConfirm = useCallback(() => {
    if (!checkValidConfig()) return
    onConfirm({
      recipients,
      subject,
      body,
      debug_mode: debugMode,
    })
  }, [checkValidConfig, onConfirm, recipients, subject, body, debugMode])

  return (
    <Dialog open={open} onOpenChange={onOpenChange} disablePointerDismissal>
      <DialogContent className="max-h-[calc(100dvh-4rem)] w-180">
        <DialogHeader>
          <DialogTitle>
            {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.title`], {
              ns: 'workflowHumanInput',
            })}
          </DialogTitle>
          <DialogDescription>
            {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.description`], {
              ns: 'workflowHumanInput',
            })}
          </DialogDescription>
          <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </DialogHeader>
        <form
          className="contents"
          onSubmit={(event) => {
            event.preventDefault()
            handleConfirm()
          }}
        >
          <DialogBody className="space-y-5">
            <div>
              <label
                htmlFor={subjectId}
                className="mb-1 flex h-6 items-center system-sm-medium text-text-secondary"
              >
                {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.subject`], {
                  ns: 'workflowHumanInput',
                })}
              </label>
              <Input
                id={subjectId}
                className="w-full"
                value={subject}
                onValueChange={setSubject}
                placeholder={t(
                  ($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.subjectPlaceholder`],
                  { ns: 'workflowHumanInput' },
                )}
              />
            </div>
            <div>
              <div
                id={bodyLabelId}
                className="mb-1 flex h-6 items-center system-sm-medium text-text-secondary"
              >
                {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.body`], {
                  ns: 'workflowHumanInput',
                })}
              </div>
              <MailBodyInput
                aria-labelledby={bodyLabelId}
                value={body}
                onChange={setBody}
                nodesOutputVars={nodesOutputVars}
                availableNodes={availableNodes}
              />
            </div>
            <div>
              <div className="mb-1 flex h-6 items-center system-sm-medium text-text-secondary">
                {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.recipient`], {
                  ns: 'workflowHumanInput',
                })}
              </div>
              <Recipient data={recipients} onChange={setRecipients} />
            </div>
            <div className="flex items-start justify-between gap-2 rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg p-3 ps-2.5 shadow-xs">
              <div className="rounded-sm border border-divider-regular bg-components-icon-bg-orange-dark-solid p-0.5">
                <span
                  aria-hidden="true"
                  className="i-ri-bug-line size-3.5 text-text-primary-on-surface"
                />
              </div>
              <div className="grow space-y-1">
                <label
                  htmlFor={debugModeId}
                  className="cursor-pointer system-sm-medium text-text-secondary"
                >
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.debugMode`], {
                    ns: 'workflowHumanInput',
                  })}
                </label>
                <div id={debugDescriptionId} className="body-xs-regular text-text-tertiary">
                  <Trans
                    i18nKey={($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.debugModeTip1`]}
                    ns="workflowHumanInput"
                    components={{
                      email: <span className="body-md-medium text-text-primary">{email}</span>,
                    }}
                    values={{ email }}
                  />
                  <div>
                    {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.debugModeTip2`], {
                      ns: 'workflowHumanInput',
                    })}
                  </div>
                </div>
              </div>
              <Switch
                id={debugModeId}
                aria-describedby={debugDescriptionId}
                checked={debugMode}
                onCheckedChange={(checked) => setDebugMode(checked)}
              />
            </div>
          </DialogBody>
          <DialogFooter>
            <Button className="w-18" onClick={() => onOpenChange(false)}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </Button>
            <Button variant="primary" className="w-18" type="submit">
              {t(($) => $['operation.save'], { ns: 'common' })}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export default memo(EmailConfigureModal)
