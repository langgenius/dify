'use client'
import type { ApiProviderSchemaType } from '@dify/contracts/api/console/workspaces/types.gen'
import type {
  Credential,
  CustomCollectionBackend,
  CustomParamSchema,
} from '@/app/components/tools/types'
import { Button } from '@langgenius/dify-ui/button'
import { Input } from '@langgenius/dify-ui/input'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useMutation } from '@tanstack/react-query'
import { memo, useCallback, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { AuthType } from '@/app/components/tools/types'
import { getPluginLanguage } from '@/i18n/metadata'
import { consoleQuery } from '@/service/console'
import ConfigCredentials from './config-credentials'

type Props = {
  open?: boolean
  customCollection: CustomCollectionBackend
  tool: CustomParamSchema
  onHide: () => void
}

const TestApi = ({ open = true, customCollection, tool, onHide }: Props) => {
  const { t } = useTranslation(['common', 'tools'])
  const handleOpenChange = useCallback(
    (nextOpen: boolean) => {
      if (!nextOpen) onHide()
    },
    [onHide],
  )

  return (
    <Sheet open={open} modal disablePointerDismissal onOpenChange={handleOpenChange}>
      <SheetContent className="w-150">
        <SheetHeader>
          <SheetTitle>{`${t(($) => $['test.title'], { ns: 'tools' })}  ${tool.operation_id}`}</SheetTitle>
          <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </SheetHeader>
        <TestApiContent customCollection={customCollection} tool={tool} />
      </SheetContent>
    </Sheet>
  )
}

function TestApiContent({ customCollection, tool }: Omit<Props, 'open' | 'onHide'>) {
  const { t } = useTranslation(['common', 'tools'])
  const parameterId = useId()
  const locale = useLocale()
  const language = getPluginLanguage(locale)
  const [credentialsModalShow, setCredentialsModalShow] = useState(false)
  const [tempCredential, setTempCredential] = useState<Credential>(customCollection.credentials)
  const [result, setResult] = useState<string>('')
  const { operation_id: toolName, parameters } = tool
  const [parametersValue, setParametersValue] = useState<Record<string, string>>({})
  const { mutate: testApi, isPending: testing } = useMutation(
    consoleQuery.workspaces.current.toolProvider.api.test.pre.post.mutationOptions({
      onSuccess: (response) => setResult(response.error || response.result || ''),
    }),
  )
  const handleTest = () => {
    if (testing) return
    // clone test schema
    const credentials = JSON.parse(JSON.stringify(tempCredential)) as Credential
    if (credentials.auth_type === AuthType.none) {
      delete credentials.api_key_header_prefix
      delete credentials.api_key_header
      delete credentials.api_key_value
    }
    const data = {
      provider_name: customCollection.provider,
      tool_name: toolName,
      credentials,
      schema_type: customCollection.schema_type as ApiProviderSchemaType,
      schema: customCollection.schema,
      parameters: parametersValue,
    }
    testApi({ body: data })
  }

  return (
    <>
      <form
        className="flex min-h-0 flex-1 flex-col"
        onSubmit={(event) => {
          event.preventDefault()
          handleTest()
        }}
      >
        <SheetBody>
          <div className="space-y-4">
            <div>
              <div className="py-2 system-sm-medium text-text-primary">
                {t(($) => $['createTool.authMethod.title'], { ns: 'tools' })}
              </div>
              <button
                type="button"
                className="flex h-9 w-full items-center justify-between rounded-lg bg-components-input-bg-normal px-2.5 outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                onClick={() => setCredentialsModalShow(true)}
              >
                <span className="system-xs-regular text-text-primary">
                  {t(($) => $[`createTool.authMethod.types.${tempCredential.auth_type}`], {
                    ns: 'tools',
                  })}
                </span>
                <span
                  aria-hidden="true"
                  className="i-ri-settings-2-line size-4 text-text-secondary"
                />
              </button>
            </div>

            <div>
              <div className="py-2 system-sm-medium text-text-primary">
                {t(($) => $['test.parametersValue'], { ns: 'tools' })}
              </div>
              <div className="rounded-lg border border-divider-regular">
                <table className="w-full body-xs-regular text-text-secondary">
                  <thead className="text-text-tertiary uppercase">
                    <tr className="border-b border-divider-regular">
                      <th className="p-2 ps-3 font-medium">
                        {t(($) => $['test.parameters'], { ns: 'tools' })}
                      </th>
                      <th className="p-2 ps-3 font-medium">
                        {t(($) => $['test.value'], { ns: 'tools' })}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {parameters.map((item, index) => (
                      <tr key={index} className="border-b border-divider-regular last:border-0">
                        <td className="py-2 ps-3 pe-2.5">
                          <label htmlFor={`${parameterId}-${item.name}`}>
                            {item.label[language]}
                          </label>
                        </td>
                        <td className="">
                          <Input
                            id={`${parameterId}-${item.name}`}
                            name={item.name}
                            value={parametersValue[item.name] || ''}
                            onValueChange={(value) =>
                              setParametersValue({
                                ...parametersValue,
                                [item.name]: value,
                              })
                            }
                            type="text"
                            className="bg-transparent"
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
          <Button variant="primary" className="mt-4 h-10 w-full" loading={testing} type="submit">
            {t(($) => $['test.title'], { ns: 'tools' })}
          </Button>
          <div className="mt-6">
            <div className="flex items-center space-x-3">
              <div className="system-xs-semibold text-text-tertiary">
                {t(($) => $['test.testResult'], { ns: 'tools' })}
              </div>
              <div className="h-px w-0 grow"></div>
            </div>
            <div
              role="status"
              className="mt-2 h-50 overflow-x-hidden overflow-y-auto rounded-lg bg-components-input-bg-normal px-3 py-2 system-xs-regular text-text-secondary"
            >
              {result || (
                <span className="text-text-quaternary">
                  {t(($) => $['test.testResultPlaceholder'], { ns: 'tools' })}
                </span>
              )}
            </div>
          </div>
        </SheetBody>
      </form>
      <ConfigCredentials
        open={credentialsModalShow}
        credential={tempCredential}
        onChange={setTempCredential}
        onHide={() => setCredentialsModalShow(false)}
      />
    </>
  )
}
export default memo(TestApi)
