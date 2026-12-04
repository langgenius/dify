import type { FC, Ref } from 'react'
import type { Theme } from '../../embedded-chatbot/theme/theme'
import type { EnableType } from '../../types'
import type { FileUpload } from '@/app/components/base/features/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import FileUploaderInChatInput from '@/app/components/base/file-uploader/file-uploader-in-chat-input'

type OperationProps = {
  readonly?: boolean
  fileConfig?: FileUpload
  speechToTextConfig?: EnableType
  onShowVoiceInput?: () => void
  onSend: () => void
  sendButtonLabel?: string
  sendButtonLoading?: boolean
  disabled?: boolean
  sendDisabled?: boolean
  theme?: Theme | null
  ref?: Ref<HTMLDivElement>
}
const Operation: FC<OperationProps> = ({
  readonly,
  ref,
  fileConfig,
  speechToTextConfig,
  onShowVoiceInput,
  onSend,
  sendButtonLabel,
  sendButtonLoading,
  disabled,
  sendDisabled,
  theme,
}) => {
  const { t } = useTranslation(['common'])
  const actionsDisabled = readonly || disabled

  return (
    <div className={cn('flex shrink-0 items-center justify-end')}>
      <div className="flex items-center ps-1" ref={ref}>
        <div className="flex items-center gap-1">
          {fileConfig?.enabled && (
            <FileUploaderInChatInput readonly={actionsDisabled} fileConfig={fileConfig} />
          )}
          {speechToTextConfig?.enabled && onShowVoiceInput && (
            <IconButton
              className="shrink-0"
              size="lg"
              aria-label={t(($) => $['voiceInput.start'], { ns: 'common' })}
              disabled={actionsDisabled}
              onClick={onShowVoiceInput}
            >
              <span className="i-ri-mic-line size-5" aria-hidden="true" />
            </IconButton>
          )}
        </div>
        <Button
          aria-label={sendButtonLabel ? undefined : t(($) => $['operation.send'], { ns: 'common' })}
          className={cn(
            'ms-3 focus-visible:-outline-offset-2',
            sendButtonLabel ? 'px-3' : 'w-8 px-0',
          )}
          variant="primary"
          disabled={actionsDisabled || sendDisabled}
          loading={sendButtonLoading}
          onClick={onSend}
          style={
            theme
              ? {
                  backgroundColor: theme.primaryColor,
                }
              : {}
          }
        >
          {sendButtonLabel || <span className="i-ri-send-plane-2-fill size-4" aria-hidden="true" />}
        </Button>
      </div>
    </div>
  )
}
Operation.displayName = 'Operation'

export default memo(Operation)
