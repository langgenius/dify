import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useParams } from 'react-router'
import { isInstalledAppPath } from '@/app/components/explore/installed-app/routes'
import { AudioPlayerManager } from './audio.player.manager'

type AudioBtnProps = {
  id?: string
  voice?: string
  value?: string
  className?: string
  variant?: 'default' | 'audition'
}

type AudioState = 'initial' | 'loading' | 'playing' | 'paused' | 'ended'

function resolveAudioEndpoint(
  params: { agentId?: string; appId?: string; token?: string },
  pathname: string,
) {
  if (params.token) return { url: '/text-to-audio', isPublic: true }
  if (params.agentId) return { url: `/agent/${params.agentId}/text-to-audio`, isPublic: false }
  if (params.appId) {
    return {
      url: isInstalledAppPath(pathname)
        ? `/installed-apps/${params.appId}/text-to-audio`
        : `/apps/${params.appId}/text-to-audio`,
      isPublic: false,
    }
  }
  return { url: '', isPublic: false }
}

export function AudioBtn({ id, voice, value, className, variant = 'default' }: AudioBtnProps) {
  const { t } = useTranslation(['appApi'])
  const [audioState, setAudioState] = useState<AudioState>('initial')

  const params = useParams<{ agentId?: string; appId?: string; token?: string }>()
  const { pathname } = useLocation()
  const { url, isPublic } = resolveAudioEndpoint(params, pathname)

  const handleAudioEvent = (event: string): void => {
    switch (event) {
      case 'ended':
      case 'paused':
      case 'error':
        setAudioState('ended')
        break
      case 'loaded':
        setAudioState('loading')
        break
      case 'play':
        setAudioState('playing')
        break
    }
  }

  const isLoading = audioState === 'loading'
  const isPlaying = audioState === 'playing'
  const isAudition = variant === 'audition'

  const handleToggle = () => {
    if (isLoading) return

    if (isPlaying) {
      setAudioState('paused')
      AudioPlayerManager.getInstance()
        .getAudioPlayer(url, isPublic, id, value, voice, handleAudioEvent)
        .pauseAudio()
    } else {
      setAudioState('loading')
      AudioPlayerManager.getInstance()
        .getAudioPlayer(url, isPublic, id, value, voice, handleAudioEvent)
        .playAudio()
    }
  }

  const tooltipContent = {
    initial: t(($) => $.play, { ns: 'appApi' }),
    ended: t(($) => $.play, { ns: 'appApi' }),
    paused: t(($) => $.play, { ns: 'appApi' }),
    playing: t(($) => $.pause, { ns: 'appApi' }),
    loading: t(($) => $.loading, { ns: 'appApi' }),
  }[audioState]

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <IconButton
            variant={isAudition ? 'tertiary' : undefined}
            size={isAudition ? 'lg' : 'md'}
            data-audio-active={!isAudition && isPlaying ? '' : undefined}
            className={cn(
              !isAudition &&
                'data-audio-active:bg-state-accent-active data-audio-active:text-text-accent data-audio-active:hover:bg-state-accent-active-alt',
              className,
            )}
            aria-label={tooltipContent}
            disabled={isLoading}
            focusableWhenDisabled
            onClick={handleToggle}
          >
            {isLoading ? (
              <SpinnerIcon />
            ) : (
              <span
                aria-hidden="true"
                className={cn(
                  'size-4',
                  isAudition
                    ? isPlaying
                      ? 'i-ri-pause-circle-fill'
                      : 'i-ri-play-large-fill'
                    : 'i-ri-volume-up-line',
                )}
              />
            )}
          </IconButton>
        }
      />
      <TooltipContent>{tooltipContent}</TooltipContent>
    </Tooltip>
  )
}
