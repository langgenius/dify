import type { HttpNodeType } from './types'
import type { NodePanelProps } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { Switch } from '@langgenius/dify-ui/switch'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import Field from '@/app/components/workflow/nodes/_base/components/field'
import OutputVars, { VarItem } from '@/app/components/workflow/nodes/_base/components/output-vars'
import Split from '@/app/components/workflow/nodes/_base/components/split'
import ApiInput from './components/api-input'
import { AuthorizationDialog } from './components/authorization'
import { CurlImportDialog } from './components/curl-import-dialog'
import EditBody from './components/edit-body'
import KeyValue from './components/key-value'
import Timeout from './components/timeout'
import useConfig from './use-config'
import { getWatchFeedUrl } from './utils'

const i18nPrefix = 'nodes.http'

const Panel = ({ id, data }: NodePanelProps<HttpNodeType>) => {
  const { t } = useTranslation(['workflow', 'workflowIntegrations'])

  const {
    readOnly,
    isDataReady,
    inputs,
    handleMethodChange,
    handleUrlChange,
    headers,
    setHeaders,
    addHeader,
    params,
    setParams,
    addParam,
    setBody,
    setAuthorization,
    setTimeout,
    handleCurlImport,
    handleSSLVerifyChange,
  } = useConfig(id, data)
  // To prevent prompt editor in body not update data.
  if (!isDataReady) return null
  const feedUrl = readOnly ? undefined : getWatchFeedUrl(inputs)

  return (
    <div className="pt-2">
      <div className="space-y-4 px-4 pb-4">
        <Field
          title={t(($) => $[`${i18nPrefix}.api`], { ns: 'workflow' })}
          required
          operations={
            <div className="flex">
              <AuthorizationDialog
                nodeId={id}
                payload={inputs.authorization}
                onChange={setAuthorization}
                readOnly={readOnly}
              />
              <CurlImportDialog readOnly={readOnly} onImport={handleCurlImport} />
            </div>
          }
        >
          <>
            <ApiInput
              nodeId={id}
              readonly={readOnly}
              method={inputs.method}
              onMethodChange={handleMethodChange}
              url={inputs.url}
              onUrlChange={handleUrlChange}
            />
            {feedUrl && (
              <div className="mt-2 flex flex-col items-start gap-1">
                <Button type="button" onClick={() => handleUrlChange(feedUrl)}>
                  {t(($) => $['nodes.http.tensorust.feed'], { ns: 'workflowIntegrations' })}
                </Button>
                <a
                  className="system-xs-regular text-text-accent hover:underline"
                  href="https://tools.tensorust.com/commercial"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {t(($) => $['nodes.http.tensorust.license'], { ns: 'workflowIntegrations' })}
                </a>
              </div>
            )}
          </>
        </Field>
        <Field title={t(($) => $[`${i18nPrefix}.headers`], { ns: 'workflowIntegrations' })}>
          <KeyValue
            nodeId={id}
            list={headers}
            onChange={setHeaders}
            onAdd={addHeader}
            readonly={readOnly}
          />
        </Field>
        <Field title={t(($) => $[`${i18nPrefix}.params`], { ns: 'workflowIntegrations' })}>
          <KeyValue
            nodeId={id}
            list={params}
            onChange={setParams}
            onAdd={addParam}
            readonly={readOnly}
          />
        </Field>
        <Field title={t(($) => $[`${i18nPrefix}.body`], { ns: 'workflowIntegrations' })} required>
          <EditBody nodeId={id} readonly={readOnly} payload={inputs.body} onChange={setBody} />
        </Field>
        <Field
          title={t(($) => $[`${i18nPrefix}.verifySSL.title`], { ns: 'workflowIntegrations' })}
          tooltip={t(($) => $[`${i18nPrefix}.verifySSL.warningTooltip`], {
            ns: 'workflowIntegrations',
          })}
          operations={
            <Switch
              checked={!!inputs.ssl_verify}
              onCheckedChange={handleSSLVerifyChange}
              size="md"
              disabled={readOnly}
            />
          }
        ></Field>
      </div>
      <Split />
      <Timeout nodeId={id} readonly={readOnly} payload={inputs.timeout} onChange={setTimeout} />
      <Split />
      <div className="">
        <OutputVars>
          <>
            <VarItem
              name="body"
              type="string"
              description={t(($) => $[`${i18nPrefix}.outputVars.body`], {
                ns: 'workflowIntegrations',
              })}
            />
            <VarItem
              name="status_code"
              type="number"
              description={t(($) => $[`${i18nPrefix}.outputVars.statusCode`], {
                ns: 'workflowIntegrations',
              })}
            />
            <VarItem
              name="headers"
              type="object"
              description={t(($) => $[`${i18nPrefix}.outputVars.headers`], {
                ns: 'workflowIntegrations',
              })}
            />
            <VarItem
              name="files"
              type="Array[File]"
              description={t(($) => $[`${i18nPrefix}.outputVars.files`], {
                ns: 'workflowIntegrations',
              })}
            />
          </>
        </OutputVars>
      </div>
    </div>
  )
}

export default memo(Panel)
