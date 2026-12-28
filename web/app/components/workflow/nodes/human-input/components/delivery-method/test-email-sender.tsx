import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { EmailConfig, FormInputItem } from '../../types'
import type { BlockEnum, Node, NodeOutPutVar, Var } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Separator } from '@langgenius/dify-ui/separator'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import unionBy from 'es-toolkit/compat/unionBy'
import { noop } from 'es-toolkit/function'
import { useAtomValue } from 'jotai'
import { useCallback, useMemo, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { getInputVars as doGetInputVars } from '@/app/components/base/prompt-editor/constants'
import { editorAppIdAtom } from '@/app/components/workflow/editor-resource/state'
import FormItem from '@/app/components/workflow/nodes/_base/components/before-run-form/form-item'
import { formatValue } from '@/app/components/workflow/nodes/_base/components/before-run-form/helpers'
import { getNodeInfoById } from '@/app/components/workflow/nodes/_base/components/variable/node-used-vars'
import {
  isConversationVar,
  isENV,
  isSystemVar,
} from '@/app/components/workflow/nodes/_base/components/variable/var-prefix'
import { InputVarType, VarType } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { currentWorkspaceAtom } from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'
import { getHumanInputFormDependencySelectors, isOutput } from '../../utils'
import EmailInput from './recipient/email-input'

const i18nPrefix = 'nodes.humanInput'

type EmailSenderModalProps = Required<Pick<DialogProps, 'open' | 'onOpenChange'>> & {
  nodeId: string
  deliveryId: string
  jumpToEmailConfigModal: () => void
  config?: EmailConfig
  formContent?: string
  formInputs?: FormInputItem[]
  nodesOutputVars?: NodeOutPutVar[]
  availableNodes?: Node[]
}

type EmailSenderContentProps = Omit<EmailSenderModalProps, 'open' | 'onOpenChange'>

const getOriginVar = (valueSelector: string[], list: NodeOutPutVar[]) => {
  const targetVar = list.find((item) => item.nodeId === valueSelector[0])
  if (!targetVar) return undefined

  let curr: Var[] | undefined = targetVar.vars
  for (let i = 1; i < valueSelector.length; i++) {
    const key = valueSelector[i]
    const isLast = i === valueSelector.length - 1
    const currentVar: Var | undefined = curr?.find(
      (v) => v.variable.replace('conversation.', '') === key,
    )

    if (!currentVar) return undefined

    if (isLast) return currentVar

    if (
      (currentVar.type === VarType.object || currentVar.type === VarType.file) &&
      Array.isArray(currentVar.children)
    )
      curr = currentVar.children
    else return undefined
  }

  return undefined
}

const varTypeToInputVarType = (type: VarType) => {
  const structuredVariableTypes: readonly VarType[] = [
    VarType.object,
    VarType.array,
    VarType.arrayNumber,
    VarType.arrayString,
    VarType.arrayObject,
  ]

  if (type === VarType.number) return InputVarType.number
  if (type === VarType.boolean) return InputVarType.checkbox
  if (structuredVariableTypes.includes(type)) return InputVarType.json
  if (type === VarType.file) return InputVarType.singleFile
  if (type === VarType.arrayFile) return InputVarType.multiFiles

  return InputVarType.textInput
}

const formatEmailSenderInputs = (
  variables: Array<{ variable: string; type: InputVarType; label: unknown }>,
  values: Record<string, unknown>,
) => {
  const formattedValues: Record<string, unknown> = {}
  let parseErrorJsonField = ''

  variables.forEach((variable) => {
    try {
      formattedValues[variable.variable] = formatValue(values[variable.variable], variable.type)
    } catch {
      parseErrorJsonField =
        typeof variable.label === 'object' &&
        variable.label !== null &&
        'variable' in variable.label
          ? String(variable.label.variable)
          : variable.variable
    }
  })

  return {
    formattedValues,
    parseErrorJsonField,
  }
}

const EmailSenderContent = ({
  nodeId,
  deliveryId,
  jumpToEmailConfigModal,
  config,
  formContent,
  formInputs,
  nodesOutputVars = [],
  availableNodes = [],
}: EmailSenderContentProps) => {
  const { t } = useTranslation(['common', 'workflow', 'workflowHumanInput'])
  const { data: userProfileEmail } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.email,
  })
  const currentWorkspace = useAtomValue(currentWorkspaceAtom)
  const appId = useAtomValue(editorAppIdAtom)
  const { mutateAsync: testEmailSender } = useMutation(
    consoleQuery.apps.byAppId.workflows.draft.humanInput.nodes.byNodeId.deliveryTest.post.mutationOptions(),
  )

  const debugEnabled = !!config?.debug_mode
  const onlyWholeTeam =
    config?.recipients?.whole_workspace &&
    (!config?.recipients?.items || config?.recipients?.items.length === 0)
  const onlySpecificUsers =
    !config?.recipients?.whole_workspace &&
    config?.recipients?.items &&
    config?.recipients?.items.length > 0
  const combinedRecipients =
    config?.recipients?.whole_workspace &&
    config?.recipients?.items &&
    config?.recipients?.items.length > 0

  const { data: members } = useQuery(
    consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }),
  )
  const accounts = members?.accounts || []

  const generatedInputs = useMemo(() => {
    const formInputDependencySelectors = getHumanInputFormDependencySelectors(formInputs || [])
    const valueSelectors = doGetInputVars((formContent || '') + (config?.body || ''))
    const variables = unionBy([...valueSelectors, ...formInputDependencySelectors], (item) =>
      item.join('.'),
    ).map((item) => {
      const varInfo = getNodeInfoById(availableNodes, item[0]!)?.data

      return {
        label: {
          nodeType: varInfo?.type as BlockEnum,
          nodeName: varInfo?.title || availableNodes[0]?.data.title || '',
          variable: isSystemVar(item) ? item.join('.') : item[item.length - 1]!,
          isChatVar: isConversationVar(item),
        },
        variable: `#${item.join('.')}#`,
        value_selector: item,
        required: true,
      }
    })
    const varInputs = variables
      .filter((item) => !isENV(item.value_selector) && !isOutput(item.value_selector))
      .map((item) => {
        const originalVar = getOriginVar(item.value_selector, nodesOutputVars)
        if (!originalVar) {
          return {
            label: item.label || item.variable,
            variable: item.variable,
            type: InputVarType.textInput,
            required: true,
            value_selector: item.value_selector,
          }
        }
        return {
          label: item.label || item.variable,
          variable: item.variable,
          type: varTypeToInputVarType(originalVar.type),
          required: true,
        }
      })
    return varInputs
  }, [availableNodes, config?.body, formContent, formInputs, nodesOutputVars])

  const [inputs, setInputs] = useState<Record<string, unknown>>({})
  const [collapsed, setCollapsed] = useState(!(generatedInputs.length > 0))
  const [sendingEmail, setSendingEmail] = useState(false)
  const [done, setDone] = useState(false)

  const handleValueChange = (variable: string, v: string) => {
    setInputs({
      ...inputs,
      [variable]: v,
    })
  }

  const confirmChecked = useMemo(() => {
    for (const variable of generatedInputs) {
      if (variable.required) {
        const value = inputs[variable.variable]
        if (value === undefined || value === null || value === '') {
          return false
        }
      }
    }
    return true
  }, [generatedInputs, inputs])

  const handleConfirm = useCallback(async () => {
    if (!confirmChecked || !appId) return
    const { formattedValues, parseErrorJsonField } = formatEmailSenderInputs(
      generatedInputs,
      inputs,
    )
    if (parseErrorJsonField) {
      toast.error(
        t(($) => $['errorMsg.invalidJson'], { ns: 'workflow', field: parseErrorJsonField }),
      )
      return
    }
    setSendingEmail(true)
    try {
      await testEmailSender({
        params: { app_id: appId, node_id: nodeId },
        body: { delivery_method_id: deliveryId, inputs: formattedValues },
      })
      setDone(true)
    } finally {
      setSendingEmail(false)
    }
  }, [confirmChecked, generatedInputs, inputs, testEmailSender, appId, nodeId, deliveryId, t])

  const hasBody =
    ((onlySpecificUsers || combinedRecipients) && !debugEnabled) || generatedInputs.length > 0

  if (done) {
    return (
      <>
        <DialogHeader>
          <DialogTitle>
            {t(($) => $[`${i18nPrefix}.deliveryMethod.emailSender.done`], {
              ns: 'workflowHumanInput',
            })}
          </DialogTitle>
        </DialogHeader>
        <DialogBody>
          <div className="space-y-2">
            {debugEnabled && (
              <div className="system-md-regular text-text-secondary">
                <Trans
                  i18nKey={($) => $[`${i18nPrefix}.deliveryMethod.emailSender.debugDone`]}
                  ns="workflowHumanInput"
                  components={{
                    email: <span className="system-md-semibold text-text-secondary"></span>,
                  }}
                  values={{ email: userProfileEmail }}
                />
              </div>
            )}
            {!debugEnabled && onlyWholeTeam && (
              <div className="system-md-regular text-text-secondary">
                <Trans
                  i18nKey={($) => $[`${i18nPrefix}.deliveryMethod.emailSender.wholeTeamDone2`]}
                  ns="workflowHumanInput"
                  components={{
                    team: <span className="system-md-medium text-text-secondary"></span>,
                  }}
                  values={{ team: currentWorkspace.name.replace(/'/g, '’') }}
                />
              </div>
            )}
            {!debugEnabled && onlySpecificUsers && (
              <div className="system-md-regular text-text-secondary">
                {t(($) => $[`${i18nPrefix}.deliveryMethod.emailSender.wholeTeamDone3`], {
                  ns: 'workflowHumanInput',
                })}
              </div>
            )}
            {!debugEnabled && combinedRecipients && (
              <div className="system-md-regular text-text-secondary">
                <Trans
                  i18nKey={($) => $[`${i18nPrefix}.deliveryMethod.emailSender.wholeTeamDone1`]}
                  ns="workflowHumanInput"
                  components={{
                    team: <span className="system-md-medium text-text-secondary"></span>,
                  }}
                  values={{ team: currentWorkspace.name.replace(/'/g, '’') }}
                />
              </div>
            )}
          </div>
          {(onlySpecificUsers || combinedRecipients) && !debugEnabled && (
            <div className="mt-4">
              <EmailInput
                disabled
                email={userProfileEmail}
                value={config?.recipients?.items}
                list={accounts}
                onDelete={noop}
                onSelect={noop}
                onAdd={noop}
              />
            </div>
          )}
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button variant="primary" className="w-18" />}>
            {t(($) => $['operation.ok'], { ns: 'common' })}
          </DialogClose>
        </DialogFooter>
      </>
    )
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {t(($) => $[`${i18nPrefix}.deliveryMethod.emailSender.title`], {
            ns: 'workflowHumanInput',
          })}
        </DialogTitle>
        {debugEnabled && (
          <>
            <div className="system-sm-regular text-text-secondary">
              {t(($) => $[`${i18nPrefix}.deliveryMethod.emailSender.debugModeTip`], {
                ns: 'workflowHumanInput',
              })}
            </div>
            <div className="system-sm-regular text-text-secondary">
              <Trans
                i18nKey={($) => $[`${i18nPrefix}.deliveryMethod.emailSender.debugModeTip2`]}
                ns="workflowHumanInput"
                components={{
                  email: <span className="system-sm-semibold text-text-primary"></span>,
                }}
                values={{ email: userProfileEmail }}
              />
            </div>
          </>
        )}
        {!debugEnabled && onlyWholeTeam && (
          <div className="system-sm-regular text-text-secondary">
            <Trans
              i18nKey={($) => $[`${i18nPrefix}.deliveryMethod.emailSender.wholeTeamTip2`]}
              ns="workflowHumanInput"
              components={{
                team: <span className="system-sm-semibold text-text-primary"></span>,
              }}
              values={{ team: currentWorkspace.name.replace(/'/g, '’') }}
            />
          </div>
        )}
        {!debugEnabled && onlySpecificUsers && (
          <div className="system-sm-regular text-text-secondary">
            {t(($) => $[`${i18nPrefix}.deliveryMethod.emailSender.wholeTeamTip3`], {
              ns: 'workflowHumanInput',
            })}
          </div>
        )}
        {!debugEnabled && combinedRecipients && (
          <div className="system-sm-regular text-text-secondary">
            <Trans
              i18nKey={($) => $[`${i18nPrefix}.deliveryMethod.emailSender.wholeTeamTip1`]}
              ns="workflowHumanInput"
              components={{
                team: <span className="system-sm-semibold text-text-primary"></span>,
              }}
              values={{ team: currentWorkspace.name.replace(/'/g, '’') }}
            />
          </div>
        )}
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      {hasBody && (
        <DialogBody>
          {(onlySpecificUsers || combinedRecipients) && !debugEnabled && (
            <>
              <EmailInput
                disabled
                email={userProfileEmail}
                value={config?.recipients?.items}
                list={accounts}
                onDelete={noop}
                onSelect={noop}
                onAdd={noop}
              />
              <div className="mt-1 system-xs-regular text-text-tertiary">
                <Trans
                  i18nKey={($) => $[`${i18nPrefix}.deliveryMethod.emailSender.tip`]}
                  ns="workflowHumanInput"
                  components={{
                    strong: (
                      <button
                        type="button"
                        onClick={jumpToEmailConfigModal}
                        className="inline border-none bg-transparent p-0 text-start system-xs-regular text-text-accent"
                      />
                    ),
                  }}
                />
              </div>
            </>
          )}
          {/* vars */}
          {generatedInputs.length > 0 && (
            <>
              <div>
                <Separator className="mt-4 mb-2 w-12" />
              </div>
              <div className="py-2">
                <button
                  type="button"
                  aria-expanded={!collapsed}
                  className="group flex h-6 items-center border-none bg-transparent p-0 text-start"
                  onClick={() => setCollapsed(!collapsed)}
                >
                  <div className="me-1 system-sm-semibold-uppercase text-text-secondary">
                    {t(($) => $[`${i18nPrefix}.deliveryMethod.emailSender.vars`], {
                      ns: 'workflowHumanInput',
                    })}
                  </div>
                  <span
                    aria-hidden="true"
                    className={cn(
                      'i-ri-arrow-right-s-fill size-4 text-text-quaternary group-hover:text-text-primary',
                      !collapsed && 'rotate-90',
                    )}
                  />
                </button>
                <div className="system-xs-regular text-text-tertiary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.emailSender.varsTip`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
                {!collapsed && (
                  <div className="mt-3 space-y-4">
                    {generatedInputs.map((variable, index) => (
                      <div
                        key={`${variable.variable}:${variable.type}`}
                        className="mb-4 last-of-type:mb-0"
                      >
                        <FormItem
                          focusOnMount={index === 0}
                          payload={variable}
                          value={inputs[variable.variable]}
                          onChange={(v) => handleValueChange(variable.variable, v)}
                        />
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </DialogBody>
      )}
      <DialogFooter>
        <DialogClose render={<Button className="w-18" />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button
          disabled={!confirmChecked}
          loading={sendingEmail}
          variant="primary"
          onClick={handleConfirm}
        >
          {t(($) => $[`${i18nPrefix}.deliveryMethod.emailSender.send`], {
            ns: 'workflowHumanInput',
          })}
        </Button>
      </DialogFooter>
    </>
  )
}

const EmailSenderModal = ({ open, onOpenChange, ...props }: EmailSenderModalProps) => {
  return (
    <Dialog open={open} onOpenChange={onOpenChange} disablePointerDismissal>
      <DialogContent>
        <EmailSenderContent {...props} />
      </DialogContent>
    </Dialog>
  )
}

export default EmailSenderModal
