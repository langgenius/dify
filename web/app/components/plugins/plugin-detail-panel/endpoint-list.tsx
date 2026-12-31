import type { EndpointProviderDeclarationResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { PluginDetail } from '@/app/components/plugins/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { toast } from '@/app/notifications'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { getErrorMessage } from '@/utils/error-message'
import EndpointCard from './endpoint-card'
import EndpointModal from './endpoint-modal'

const ENDPOINT_PAGE_SIZE = 100

type Props = {
  detail: PluginDetail
}

type EndpointListContentProps = {
  declaration: EndpointProviderDeclarationResponse
  detail: PluginDetail
}

const EndpointListContent = ({ declaration, detail }: EndpointListContentProps) => {
  const { t } = useTranslation(['common', 'plugin'])
  const docLink = useDocLink()
  const pluginUniqueID = detail.plugin_unique_identifier
  const showTopBorder = detail.declaration.tool
  const [page, setPage] = useState(1)
  const { data, isPlaceholderData } = useQuery(
    consoleQuery.workspaces.current.endpoints.list.plugin.get.queryOptions({
      input: { query: { plugin_id: detail.plugin_id, page, page_size: ENDPOINT_PAGE_SIZE } },
      placeholderData: keepPreviousDataForKey(
        consoleQuery.workspaces.current.endpoints.list.plugin.get.key({
          input: { query: { plugin_id: detail.plugin_id } },
          type: 'query',
        }),
      ),
    }),
  )
  const [isShowEndpointModal, setIsShowEndpointModal] = useState(false)
  const showSaveError = (error: unknown) => {
    toast.error(
      getErrorMessage(error) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
    )
  }
  const { mutate: createEndpoint, isPending } = useMutation(
    consoleQuery.workspaces.current.endpoints.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: () => setIsShowEndpointModal(false),
      onError: showSaveError,
    }),
  )

  if (!data) return null

  const hasNextPage = data.endpoints.length >= ENDPOINT_PAGE_SIZE
  const showPagination = page > 1 || hasNextPage

  return (
    <div className={cn('border-divider-subtle px-4 py-2', showTopBorder && 'border-t')}>
      <div className="mb-1 flex h-6 items-center justify-between system-sm-semibold-uppercase text-text-secondary">
        <div className="flex items-center gap-0.5">
          {t(($) => $['detailPanel.endpoints'], { ns: 'plugin' })}
          <Popover>
            <PopoverTrigger
              openOnHover
              aria-label={t(($) => $['detailPanel.endpointsTip'], { ns: 'plugin' })}
              render={
                <button
                  type="button"
                  className="flex size-4 shrink-0 items-center justify-center rounded-sm p-px hover:bg-state-base-hover"
                >
                  <span
                    aria-hidden
                    className="i-ri-question-line size-3.5 text-text-quaternary hover:text-text-tertiary"
                  />
                </button>
              }
            />
            <PopoverContent
              side="right"
              className="w-60 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-4"
            >
              <div className="flex flex-col gap-2">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg border-[0.5px] border-components-panel-border-subtle bg-background-default-subtle">
                  <span aria-hidden className="i-ri-apps-2-add-line size-4 text-text-tertiary" />
                </div>
                <div className="system-xs-regular text-text-tertiary">
                  {t(($) => $['detailPanel.endpointsTip'], { ns: 'plugin' })}
                </div>
                <TextLink
                  href={docLink('/develop-plugin/getting-started/getting-started-dify-plugin')}
                  target="_blank"
                  className="w-fit system-xs-regular"
                >
                  {t(($) => $['detailPanel.endpointsDocLink'], { ns: 'plugin' })}
                </TextLink>
              </div>
            </PopoverContent>
          </Popover>
        </div>
        <IconButton
          aria-label={t(($) => $['detailPanel.endpointModalTitle'], { ns: 'plugin' })}
          onClick={() => setIsShowEndpointModal(true)}
          disabled={isPending}
          focusableWhenDisabled
        >
          <span
            aria-hidden
            className={
              isPending
                ? 'i-ri-loader-2-line size-4 animate-spin motion-reduce:animate-none'
                : 'i-ri-add-line size-4'
            }
          />
        </IconButton>
      </div>
      {data.endpoints.length === 0 && (
        <div className="mb-1 flex justify-center rounded-[10px] bg-background-section p-3 system-xs-regular text-text-tertiary">
          {t(($) => $['detailPanel.endpointsEmpty'], { ns: 'plugin' })}
        </div>
      )}
      <div className="flex flex-col gap-2">
        {data.endpoints.map((item) => (
          <EndpointCard key={item.id} data={item} pluginDetail={detail} />
        ))}
      </div>
      {showPagination && (
        <div className="mt-2 flex items-center justify-between gap-2">
          <Button
            variant="secondary"
            size="sm"
            disabled={page <= 1 || isPlaceholderData}
            onClick={() => setPage((current) => Math.max(1, current - 1))}
          >
            {t(($) => $['pagination.previous'], { ns: 'common' })}
          </Button>
          <span className="system-xs-medium text-text-tertiary tabular-nums">{page}</span>
          <Button
            variant="secondary"
            size="sm"
            disabled={!hasNextPage || isPlaceholderData}
            onClick={() => setPage((current) => current + 1)}
          >
            {t(($) => $['pagination.next'], { ns: 'common' })}
          </Button>
        </div>
      )}
      <EndpointModal
        open={isShowEndpointModal}
        settings={declaration.settings ?? []}
        onCancel={() => setIsShowEndpointModal(false)}
        onSaved={(body) =>
          createEndpoint({ body: { ...body, plugin_unique_identifier: pluginUniqueID } })
        }
        isPending={isPending}
        pluginDetail={detail}
      />
    </div>
  )
}

const EndpointList = ({ detail }: Props) => {
  const declaration = detail.declaration.endpoint
  if (!declaration) return null

  return <EndpointListContent key={detail.plugin_id} declaration={declaration} detail={detail} />
}

export default EndpointList
