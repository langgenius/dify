import type { PopoverContentProps } from '@langgenius/dify-ui/popover'
import { Button } from '@langgenius/dify-ui/button'
import { PopoverContent } from '@langgenius/dify-ui/popover'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import KeyValueItem from '../base/key-value-item'
import { PluginSidecarPanel } from './plugin-sidecar-panel'

function DebugConnection() {
  const { t } = useTranslation(['common'])
  const {
    data: info,
    isPending,
    refetch,
  } = useQuery(consoleQuery.workspaces.current.plugin.debuggingKey.get.queryOptions())

  if (isPending) {
    return (
      <div role="status" aria-label={t(($) => $.loading, { ns: 'common' })} className="w-full">
        <div className="flex h-6 items-center">
          <SkeletonText className="w-40 system-xs-medium" />
        </div>
        <div className="mt-1 flex h-6 items-center">
          <SkeletonText className="w-56 system-xs-medium" />
        </div>
      </div>
    )
  }

  if (!info) {
    return (
      <div className="flex h-13 w-full items-center gap-2">
        <span role="alert" className="system-xs-regular text-text-tertiary">
          {t(($) => $['errorBoundary.title'], { ns: 'common' })}
        </span>
        <Button size="sm" onClick={() => void refetch()}>
          {t(($) => $['operation.retry'], { ns: 'common' })}
        </Button>
      </div>
    )
  }

  return (
    <>
      <KeyValueItem label="Port" value={`${info.host}:${info.port}`} />
      <KeyValueItem
        label="Key"
        value={info.key}
        maskedValue={info.key.replace(/(.{8})(.*)(.{8})/, '$1********$3')}
        valueMaxWidthClassName="max-w-[224px]"
      />
    </>
  )
}

/** The key loads when the popover opens. */
export function DebugInfoContent(props: Pick<PopoverContentProps, 'align' | 'side'>) {
  const { t } = useTranslation(['plugin'])
  const docLink = useDocLink()

  return (
    <PopoverContent {...props} className="border-0 bg-transparent p-0 shadow-none">
      <PluginSidecarPanel
        title={t(($) => $['debugInfo.title'], { ns: 'plugin' })}
        footer={
          <div className="flex w-full shrink-0 flex-col items-start">
            <div className="flex w-full shrink-0 items-center justify-end gap-2 px-4 pt-2 pb-4">
              <div className="flex min-w-0 flex-1 items-center gap-1">
                <TextLink
                  href={docLink(
                    '/develop-plugin/features-and-specs/plugin-types/remote-debug-a-plugin',
                  )}
                  target="_blank"
                  className="system-xs-regular"
                >
                  {t(($) => $['debugInfo.viewDocs'], { ns: 'plugin' })}
                </TextLink>
              </div>
            </div>
          </div>
        }
      >
        <div className="flex w-full shrink-0 flex-col items-start justify-center gap-1 px-4 py-2">
          <DebugConnection />
        </div>
      </PluginSidecarPanel>
    </PopoverContent>
  )
}
