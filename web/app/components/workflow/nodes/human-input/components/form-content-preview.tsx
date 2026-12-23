'use client'
import type { ReactNode, RefObject } from 'react'
import type { FormInputItem, UserAction } from '../types'
import type { InputVar, Node, NodeOutPutVar } from '@/app/components/workflow/types'
import { zFormInputConfig, zUserActionConfig } from '@dify/contracts/api/console/apps/zod.gen'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Fieldset } from '@langgenius/dify-ui/fieldset'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useMutation } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getButtonStyle } from '@/app/components/base/chat/chat/answer/human-input-content/utils'
import { Markdown, MarkdownSkeleton } from '@/app/components/base/markdown'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import useInspectVarsCrud from '@/app/components/workflow/hooks/use-inspect-vars-crud'
import { useNodesSyncDraft } from '@/app/components/workflow/hooks/use-nodes-sync-draft'
import { useStore } from '@/app/components/workflow/store/workflow'
import useNodes from '@/app/components/workflow/store/workflow/use-nodes'
import { consoleClient } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import Form from '../../_base/components/before-run-form/form'
import {
  buildSubmitData,
  getFormErrorMessage,
  isFilesLoaded,
} from '../../_base/components/before-run-form/helpers'
import { HumanInputDraftSyncError, syncHumanInputDraft } from '../shared/sync-draft'
import { normalizeHumanInputFormInput } from '../shared/types'
import { getHumanInputPreviewInputs } from './form-content-preview-inputs'
import { Note, Variable } from './variable-in-markdown'
import { rehypeNotes, rehypeVariable } from './variable-in-markdown-rehype'

const NODE_ID_RE = /#([^#.]+)([.#])/g
const i18nPrefix = 'nodes.humanInput'

type FormContentPreviewProps = {
  content: string
  formInputs: FormInputItem[]
  userActions: UserAction[]
  onClose: () => void
  nodeId?: string
  readOnly?: boolean
}

function PreviewSurface({ children, onClose }: { children: ReactNode; onClose: () => void }) {
  const { t } = useTranslation(['common', 'workflowHumanInput'])
  const panelWidth = useStore((state) => state.panelWidth)

  return (
    <div
      className="fixed top-28 z-10 max-h-[calc(100vh-116px)] w-150 rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg py-3 shadow-xl"
      style={{
        right: panelWidth + 8,
      }}
    >
      <div className="flex h-6.5 items-center justify-between px-4">
        <Badge tone="accent">
          {t(($) => $[`${i18nPrefix}.formContent.preview`], { ns: 'workflowHumanInput' })}
        </Badge>
        <IconButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} onClick={onClose}>
          <span aria-hidden className="i-ri-close-line size-5 text-text-tertiary" />
        </IconButton>
      </div>
      <div className="max-h-[calc(100vh-167px)] overflow-y-auto px-4">{children}</div>
    </div>
  )
}

const FormContentPreview = memo(
  ({ content, formInputs, userActions, onClose }: FormContentPreviewProps) => {
    const { t } = useTranslation(['workflowHumanInput'])
    const nodes = useNodes()

    const nodeName = useCallback(
      (nodeId: string) => {
        const node = nodes.find((n) => n.id === nodeId)
        return node?.data.title || nodeId
      },
      [nodes],
    )

    const renderInputPreview = useCallback(
      ({ node }: { node?: { properties?: Record<string, unknown> } }) => {
        const dataName = node?.properties?.dataName
        const name = typeof dataName === 'string' ? dataName : ''
        const input = formInputs.find((i) => i.output_variable_name === name)
        if (!input) {
          return (
            <div>
              Can't find note:
              {name}
            </div>
          )
        }

        return <Note input={input} nodeName={nodeName} />
      },
      [formInputs, nodeName],
    )

    return (
      <PreviewSurface onClose={onClose}>
        <Markdown
          content={content}
          rehypePlugins={[rehypeVariable, rehypeNotes]}
          customComponents={{
            variable: ({ node }) => {
              const path = String(node?.properties?.dataPath ?? '')
              let newPath = path
              if (path) {
                newPath = path.replace(NODE_ID_RE, (match, nodeId, sep) => {
                  return `#${nodeName(nodeId)}${sep}`
                })
              }
              return <Variable path={newPath} />
            },
            section: renderInputPreview,
          }}
        />
        <div className="mt-3 flex flex-wrap gap-1 py-1">
          {userActions.map((action: UserAction) => (
            <Button key={action.id} variant={getButtonStyle(action.button_style)}>
              {action.title}
            </Button>
          ))}
        </div>
        <div className="mt-1 system-xs-regular text-text-tertiary">
          {t(($) => $['nodes.humanInput.editor.previewTip'], { ns: 'workflowHumanInput' })}
        </div>
      </PreviewSurface>
    )
  },
)

type PreviewTriggerProps = Omit<FormContentPreviewProps, 'onClose' | 'readOnly'> & {
  availableVars?: NodeOutPutVar[]
  availableNodes?: Node[]
}

const PreviewButton = ({
  open,
  onClick,
  buttonRef,
}: {
  open: boolean
  onClick: () => void
  buttonRef: RefObject<HTMLButtonElement | null>
}) => {
  const { t } = useTranslation(['workflowHumanInput'])
  return (
    <Button
      ref={buttonRef}
      variant="ghost"
      size="sm"
      aria-pressed={open}
      className="flex items-center px-2 aria-pressed:bg-state-accent-active aria-pressed:text-text-accent"
      onClick={onClick}
    >
      <span className="i-ri-eye-line size-3.5" aria-hidden />
      <span className="system-xs-medium">
        {t(($) => $['nodes.humanInput.formContent.preview'], { ns: 'workflowHumanInput' })}
      </span>
    </Button>
  )
}

const ServerPreviewTrigger = ({
  nodeId,
  content,
  formInputs,
  userActions,
  availableVars = [],
  availableNodes = [],
}: PreviewTriggerProps & { nodeId: string }) => {
  const { t } = useTranslation(['appDebug', 'workflow', 'common', 'workflowHumanInput'])
  const describeRequestError = useRequestErrorDescriber()
  const resource = useAtomValue(editorResourceAtom)
  const { doSyncWorkflowDraft } = useNodesSyncDraft()
  const { hasSetInspectVar, systemVars, conversationVars } = useInspectVarsCrud()
  const panelWidth = useStore((state) => state.panelWidth)
  const [open, setOpen] = useState(false)
  const [inputVars, setInputVars] = useState<InputVar[]>([])
  const [inputValues, setInputValues] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState('')
  const buttonRef = useRef<HTMLButtonElement>(null)
  const previewSessionRef = useRef(0)
  const dependencyInputs = getHumanInputPreviewInputs({
    content,
    formInputs,
    availableVars,
    availableNodes,
  })
  const hasCachedValue = (input: InputVar) => {
    const selector = input.value_selector
    return !!selector && hasSetInspectVar(selector[0]!, selector[1]!, systemVars, conversationVars)
  }
  const forms = [
    {
      inputs: inputVars.map((input) => ({ ...input, required: !hasCachedValue(input) })),
      values: inputValues,
      onChange: (values: Record<string, string>) => {
        setInputValues(values)
        setFormError('')
      },
    },
  ]
  const preview = useMutation({
    meta: { errorToast: false },
    mutationFn: async ({ inputs }: { inputs: Record<string, unknown>; session: number }) => {
      if (resource.kind !== 'app') throw new Error('Missing application')
      await syncHumanInputDraft(doSyncWorkflowDraft)
      const api =
        resource.mode === 'workflow'
          ? consoleClient.apps.byAppId.workflows.draft.humanInput.nodes.byNodeId.form
          : consoleClient.apps.byAppId.advancedChat.workflows.draft.humanInput.nodes.byNodeId.form
      const response = await api.preview.post({
        params: { app_id: resource.appId, node_id: nodeId },
        body: { inputs },
      })
      return {
        content: response.form_content,
        formInputs: (response.inputs ?? []).map((input) =>
          normalizeHumanInputFormInput(zFormInputConfig.parse(input)),
        ),
        userActions: (response.actions ?? []).map((action) => {
          const parsed = zUserActionConfig.parse(action)
          return { ...parsed, button_style: parsed.button_style ?? 'default' }
        }),
      }
    },
    onError: (_error, { session }) => {
      if (session !== previewSessionRef.current) return
      // A cached root may still lack a nested value. Let the user supply it instead of retrying empty inputs.
      if (dependencyInputs.length) setInputVars(dependencyInputs)
    },
  })
  const requestPreview = (inputs: Record<string, unknown>) => {
    preview.mutate({ inputs, session: previewSessionRef.current })
  }
  const submitPreview = () => {
    const error = getFormErrorMessage(forms, [{}], t)
    if (error) {
      setFormError(error)
      return
    }
    const { submitData, parseErrorJsonField } = buildSubmitData(forms)
    if (parseErrorJsonField) {
      setFormError(
        t(($) => $['errorMsg.invalidJson'], { ns: 'workflow', field: parseErrorJsonField }),
      )
      return
    }
    setFormError('')
    const cachedInputKeys = new Set(inputVars.filter(hasCachedValue).map((input) => input.variable))
    requestPreview(
      Object.fromEntries(
        Object.entries(submitData).filter(
          ([key, value]) =>
            value !== undefined && (key in inputValues || !cachedInputKeys.has(key)),
        ),
      ),
    )
  }
  const close = () => {
    previewSessionRef.current += 1
    setOpen(false)
    preview.reset()
    setInputVars([])
    setInputValues({})
    setFormError('')
    buttonRef.current?.focus()
  }
  const toggle = () => {
    if (open) close()
    else {
      previewSessionRef.current += 1
      setOpen(true)
      const missingInputs = dependencyInputs.filter((input) => !hasCachedValue(input))
      setInputVars(missingInputs)
      if (!missingInputs.length) requestPreview({})
    }
  }
  return (
    <>
      <p role="status" className="sr-only">
        {open && preview.isPending ? t(($) => $.loading, { ns: 'common' }) : ''}
      </p>
      <PreviewButton open={open} onClick={toggle} buttonRef={buttonRef} />
      {open &&
        (preview.data ? (
          <FormContentPreview {...preview.data} onClose={close} />
        ) : !preview.isError && !inputVars.length ? (
          <PreviewSurface onClose={close}>
            <MarkdownSkeleton>
              <SkeletonText className="w-1/3" />
              <SkeletonText className="w-full" />
              <SkeletonText className="w-2/3" />
            </MarkdownSkeleton>
            <div className="mt-3 flex flex-wrap gap-1 py-1">
              {userActions.map((action) => (
                <Skeleton key={action.id} className="h-8 w-20 rounded-lg" />
              ))}
            </div>
            <div className="mt-1 system-xs-regular text-text-tertiary">
              {t(($) => $['nodes.humanInput.editor.previewTip'], { ns: 'workflowHumanInput' })}
            </div>
          </PreviewSurface>
        ) : (
          <div
            className="fixed top-28 z-10 max-h-[calc(100vh-116px)] w-150 overflow-y-auto rounded-2xl border border-components-panel-border bg-components-panel-bg p-4 shadow-xl"
            style={{ right: panelWidth + 8 }}
          >
            <div className="flex items-center justify-between gap-4">
              {preview.isError ? (
                <p role="alert">
                  {preview.error instanceof HumanInputDraftSyncError
                    ? describeRequestError(
                        preview.error.cause,
                        t(($) => $['nodes.humanInputV2.template.testSaveFailed'], {
                          ns: 'workflow',
                        }),
                      )
                    : describeRequestError(
                        preview.error,
                        t(($) => $.error, { ns: 'common' }),
                      )}
                </p>
              ) : (
                <p className="system-sm-semibold text-text-secondary">
                  {t(($) => $['nodes.humanInput.formContent.preview'], {
                    ns: 'workflowHumanInput',
                  })}
                </p>
              )}
              <IconButton
                aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                onClick={close}
              >
                <span aria-hidden className="i-ri-close-line size-5" />
              </IconButton>
            </div>
            {!!inputVars.length && (
              <form
                aria-label={t(($) => $['nodes.humanInput.formContent.preview'], {
                  ns: 'workflowHumanInput',
                })}
                onSubmit={(event) => {
                  event.preventDefault()
                  submitPreview()
                }}
              >
                <Fieldset disabled={preview.isPending} className="mt-3">
                  <Form
                    {...forms[0]!}
                    label={t(($) => $['nodes.humanInput.singleRun.label'], {
                      ns: 'workflowHumanInput',
                    })}
                  />
                </Fieldset>
                {formError && (
                  <p role="alert" className="mt-2 text-text-destructive">
                    {formError}
                  </p>
                )}
                <Button
                  type="submit"
                  className="mt-3"
                  loading={preview.isPending}
                  disabled={preview.isPending || !isFilesLoaded(forms)}
                >
                  {preview.isError
                    ? t(($) => $['operation.retry'], { ns: 'common' })
                    : t(($) => $['nodes.humanInput.formContent.preview'], {
                        ns: 'workflowHumanInput',
                      })}
                </Button>
              </form>
            )}
            {preview.isError && !inputVars.length && (
              <Button className="mt-3" onClick={() => requestPreview({})}>
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            )}
          </div>
        ))}
    </>
  )
}

const LocalPreviewTrigger = (props: PreviewTriggerProps) => {
  const [open, setOpen] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const close = () => {
    setOpen(false)
    buttonRef.current?.focus()
  }
  return (
    <>
      <PreviewButton open={open} onClick={() => setOpen(!open)} buttonRef={buttonRef} />
      {open && <FormContentPreview {...props} onClose={close} />}
    </>
  )
}

export const FormContentPreviewTrigger = (props: PreviewTriggerProps) =>
  props.nodeId ? (
    <ServerPreviewTrigger key={props.nodeId} {...props} nodeId={props.nodeId} />
  ) : (
    <LocalPreviewTrigger {...props} />
  )

export default FormContentPreview
