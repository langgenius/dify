'use client'
import type { DialogActions, DialogProps } from '@langgenius/dify-ui/dialog'
import type {
  AgentCliTool,
  EnvScope,
  EnvVariable,
} from '@/features/agent-v2/agent-composer/form-state'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { TextLink } from '@/app/components/base/text-link'
import { toast } from '@/app/notifications'
import { useDocLink } from '@/context/i18n'
import { EnvVariablesTable } from '../../advanced/env'

type CliToolFormValues = {
  installCommand?: string
  name?: string
}

const createCliToolId = () => `cli-tool-${uuid4()}`

const createCliEnvVariable = (): EnvVariable => ({
  id: uuid4(),
  key: '',
  value: '',
  scope: 'plain',
})

export function CliToolDialog({
  mode = 'add',
  onDeleteCliTool,
  onSaveCliTool,
  open,
  onOpenChange,
  tool,
}: Required<Pick<DialogProps, 'open' | 'onOpenChange'>> & {
  mode?: 'add' | 'edit'
  onDeleteCliTool?: (toolId: string) => void
  onSaveCliTool: (tool: AgentCliTool) => void
  tool?: AgentCliTool | null
}) {
  const { t } = useTranslation(['agentV2', 'common'])
  const { t: tCommon } = useTranslation(['common'])
  const docLink = useDocLink()
  const actionsRef = useRef<DialogActions>(null)
  const [installCommand, setInstallCommand] = useState(tool?.installCommand ?? '')
  const [toolName, setToolName] = useState(tool?.name ?? '')
  const [envVariables, setEnvVariables] = useState<EnvVariable[]>(() =>
    tool?.envVariables?.length ? tool.envVariables : [createCliEnvVariable()],
  )

  const resetForm = useCallback(() => {
    setInstallCommand(tool?.installCommand ?? '')
    setToolName(tool?.name ?? '')
    setEnvVariables(tool?.envVariables?.length ? tool.envVariables : [createCliEnvVariable()])
  }, [tool])

  const handleOpenChange: NonNullable<DialogProps['onOpenChange']> = useCallback(
    (nextOpen, details) => {
      if (nextOpen) resetForm()

      onOpenChange(nextOpen, details)
    },
    [onOpenChange, resetForm],
  )

  const updateEnvVariable = useCallback(
    (id: string, updater: (variable: EnvVariable) => EnvVariable) => {
      setEnvVariables((currentVariables) =>
        currentVariables.map((variable) => (variable.id === id ? updater(variable) : variable)),
      )
    },
    [],
  )

  const addEnvVariable = useCallback(() => {
    setEnvVariables((currentVariables) => [...currentVariables, createCliEnvVariable()])
  }, [])

  const deleteEnvVariable = useCallback((id: string) => {
    setEnvVariables((currentVariables) =>
      currentVariables.length > 1
        ? currentVariables.filter((variable) => variable.id !== id)
        : [createCliEnvVariable()],
    )
  }, [])

  const handleKeyChange = useCallback(
    (id: string, key: string) => {
      updateEnvVariable(id, (variable) => ({ ...variable, key }))
    },
    [updateEnvVariable],
  )

  const handleScopeChange = useCallback(
    (id: string, scope: EnvScope) => {
      updateEnvVariable(id, (variable) => ({ ...variable, scope }))
    },
    [updateEnvVariable],
  )

  const handleValueChange = useCallback(
    (id: string, value: string) => {
      updateEnvVariable(id, (variable) => ({ ...variable, value }))
    },
    [updateEnvVariable],
  )

  const handleSubmit = useCallback(
    (formValues: CliToolFormValues) => {
      const trimmedName = formValues.name?.trim() || toolName.trim()
      const trimmedInstallCommand = formValues.installCommand?.trim() || installCommand.trim()

      if (!trimmedInstallCommand) {
        toast.error(t(($) => $['agentDetail.configure.tools.cliDialog.installCommand.required']))
        return
      }
      if (!trimmedName) {
        toast.error(t(($) => $['agentDetail.configure.tools.cliDialog.name.required']))
        return
      }

      onSaveCliTool({
        ...tool,
        id: tool?.id ?? createCliToolId(),
        kind: 'cli',
        name: trimmedName,
        installCommand: trimmedInstallCommand,
        envVariables,
      })
      setInstallCommand('')
      setToolName('')
      setEnvVariables([createCliEnvVariable()])
      actionsRef.current?.close()
    },
    [envVariables, installCommand, onSaveCliTool, t, tool, toolName],
  )

  const handleDelete = useCallback(() => {
    if (!tool) return

    onDeleteCliTool?.(tool.id)
    actionsRef.current?.close()
  }, [onDeleteCliTool, tool])

  return (
    <Dialog
      open={open}
      actionsRef={actionsRef}
      onOpenChange={handleOpenChange}
      disablePointerDismissal
    >
      <DialogContent className="w-160">
        <DialogHeader>
          <DialogTitle>
            {t(
              ($) =>
                $[
                  mode === 'edit'
                    ? 'agentDetail.configure.tools.cliDialog.editTitle'
                    : 'agentDetail.configure.tools.cliDialog.title'
                ],
            )}
          </DialogTitle>
          <DialogDescription>
            {t(($) => $['agentDetail.configure.tools.cliDialog.description'])}
          </DialogDescription>
          <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </DialogHeader>
        <Form<CliToolFormValues> className="contents" onFormSubmit={handleSubmit}>
          <DialogBody className="flex flex-col gap-4">
            <Field name="installCommand">
              <FieldLabel>
                {t(($) => $['agentDetail.configure.tools.cliDialog.installCommand.label'])}
              </FieldLabel>
              <FieldDescription>
                {t(($) => $['agentDetail.configure.tools.cliDialog.installCommand.description'])}
              </FieldDescription>
              <Input
                autoComplete="off"
                onValueChange={setInstallCommand}
                placeholder={t(
                  ($) => $['agentDetail.configure.tools.cliDialog.installCommand.placeholder'],
                )}
                value={installCommand}
              />
            </Field>
            <Field name="name">
              <FieldLabel>
                {t(($) => $['agentDetail.configure.tools.cliDialog.name.label'])}
              </FieldLabel>
              <Input
                autoComplete="off"
                onValueChange={setToolName}
                placeholder={t(($) => $['agentDetail.configure.tools.cliDialog.name.placeholder'])}
                value={toolName}
              />
            </Field>
            <div className="pt-1">
              <div className="mb-3 h-px bg-divider-subtle" />
              <div className="mb-1 flex min-h-6 items-center gap-1">
                <span className="system-sm-medium text-text-secondary">
                  {t(($) => $['agentDetail.configure.tools.cliDialog.env.label'])}
                </span>
                <span className="system-xs-regular text-text-tertiary">
                  {t(($) => $['agentDetail.configure.tools.cliDialog.env.optional'])}
                </span>
              </div>
              <p className="mb-2 body-xs-regular text-text-tertiary">
                {t(($) => $['agentDetail.configure.tools.cliDialog.env.description'])}
              </p>
              <EnvVariablesTable
                editable
                envVariables={envVariables}
                onAdd={addEnvVariable}
                onDelete={deleteEnvVariable}
                onKeyChange={handleKeyChange}
                onScopeChange={handleScopeChange}
                onValueChange={handleValueChange}
                showDraftRow={false}
                showScope={false}
              />
            </div>
          </DialogBody>
          <DialogFooter>
            <TextLink
              href={docLink()}
              target="_blank"
              className="me-auto min-w-0 system-xs-regular"
            >
              {t(($) => $['agentDetail.configure.tools.cliDialog.learnMore'])}
            </TextLink>
            {mode === 'edit' && tool && onDeleteCliTool && (
              <>
                <Button type="button" tone="destructive" onClick={handleDelete}>
                  {tCommon(($) => $['operation.remove'])}
                </Button>
                <div className="h-4 w-px bg-divider-regular" aria-hidden />
              </>
            )}
            <DialogClose render={<Button type="button" />}>
              {tCommon(($) => $['operation.cancel'])}
            </DialogClose>
            <Button type="submit" variant="primary">
              {tCommon(($) => $[mode === 'edit' ? 'operation.save' : 'operation.add'])}
            </Button>
          </DialogFooter>
        </Form>
        <div className="flex items-start justify-center gap-1 border-t-[0.5px] border-divider-subtle bg-background-soft px-2 py-3">
          <span aria-hidden className="mt-0.5 i-ri-lock-2-fill size-3 text-text-tertiary" />
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['agentDetail.configure.tools.cliDialog.securityTip'])}
          </p>
        </div>
      </DialogContent>
    </Dialog>
  )
}
