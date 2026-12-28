import { cn } from '@langgenius/dify-ui/cn'
import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Lightbox, LightboxContent, LightboxTrigger } from '@/app/components/base/lightbox'

type Props = {
  varList: { label: string; value: string }[]
  message_files: string[]
}

const VarPanel = ({ varList, message_files }: Props) => {
  const { t } = useTranslation(['appLog', 'common'])
  const [isCollapse, setIsCollapse] = useState(false)

  return (
    <div className="rounded-[10px] border border-divider-subtle bg-chat-bubble-bg">
      <button
        type="button"
        className={cn(
          'flex w-full items-center gap-1 border-b border-divider-subtle px-3 pt-2.5 pb-2 text-start text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          isCollapse && 'border-0 pb-2.5',
        )}
        onClick={() => setIsCollapse((prev) => !prev)}
      >
        <span aria-hidden className="i-custom-vender-solid-development-variable-02 size-4" />
        <div className="grow system-md-medium">
          {t(($) => $['detail.variables'], { ns: 'appLog' })}
        </div>
        {isCollapse ? (
          <span aria-hidden="true" className="i-ri-arrow-right-s-line size-4" />
        ) : (
          <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4" />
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
                <Lightbox items={message_files.map((src, index) => ({ value: `${index}`, src }))}>
                  {message_files.map((url, index) => (
                    <LightboxTrigger
                      aria-label={t(($) => $['operation.view'], { ns: 'common' })}
                      key={index}
                      value={`${index}`}
                      className="ms-2.5 size-16 rounded-lg bg-cover bg-center bg-no-repeat"
                      style={{ backgroundImage: `url(${url})` }}
                    />
                  ))}
                  <LightboxContent />
                </Lightbox>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
export default memo(VarPanel)
