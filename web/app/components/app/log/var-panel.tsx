'use client'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { RiArrowDownSLine, RiArrowRightSLine } from '@remixicon/react'
import { useBoolean } from 'ahooks'
import * as React from 'react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import ImagePreview from '@/app/components/base/image-uploader/image-preview'

type Props = Readonly<{
  varList: { label: string; value: string }[]
  message_files: string[]
}>

const VarPanel: FC<Props> = ({ varList, message_files }) => {
  const { t } = useTranslation(['appLog', 'common'])
  const [isCollapse, { toggle: toggleCollapse }] = useBoolean(false)
  const [imagePreviewUrl, setImagePreviewUrl] = useState('')

  return (
    <div className="rounded-[10px] border border-divider-subtle bg-chat-bubble-bg">
      <button
        type="button"
        className={cn(
          'flex w-full items-center gap-1 border-b border-divider-subtle px-3 pt-2.5 pb-2 text-start text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          isCollapse && 'border-0 pb-2.5',
        )}
        onClick={toggleCollapse}
      >
        <span aria-hidden className="i-custom-vender-solid-development-variable-02 size-4" />
        <div className="grow system-md-medium">
          {t(($) => $['detail.variables'], { ns: 'appLog' })}
        </div>
        {isCollapse ? (
          <RiArrowRightSLine className="size-4" />
        ) : (
          <RiArrowDownSLine className="size-4" />
        )}
      </button>
      {!isCollapse && (
        <div className="flex max-h-125 flex-col gap-2 overflow-y-auto p-3">
          {varList.map(({ label, value }, index) => (
            <div key={index} className="flex py-2 system-xs-medium">
              <div className="flex w-32 shrink-0 text-text-accent">
                <span className="shrink-0 opacity-60">{'{{'}</span>
                <span className="truncate">{label}</span>
                <span className="shrink-0 opacity-60">{'}}'}</span>
              </div>
              <div className="ps-2.5 whitespace-pre-wrap text-text-secondary">{value}</div>
            </div>
          ))}

          {message_files.length > 0 && (
            <div className="mt-1 flex py-2">
              <div className="w-32 shrink-0 system-xs-medium text-text-tertiary">
                {t(($) => $['detail.uploadImages'], { ns: 'appLog' })}
              </div>
              <div className="flex space-x-2">
                {message_files.map((url, index) => (
                  <button
                    type="button"
                    aria-label={t(($) => $['operation.view'], { ns: 'common' })}
                    key={index}
                    className="ms-2.5 size-16 rounded-lg bg-cover bg-center bg-no-repeat focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                    style={{ backgroundImage: `url(${url})` }}
                    onClick={() => setImagePreviewUrl(url)}
                  />
                ))}
              </div>
            </div>
          )}
        </div>
      )}
      <ImagePreview
        open={Boolean(imagePreviewUrl)}
        url={imagePreviewUrl}
        title={imagePreviewUrl}
        onCancel={() => setImagePreviewUrl('')}
      />
    </div>
  )
}
export default React.memo(VarPanel)
