import { Buffer } from 'node:buffer'
import { waitFor } from '@testing-library/react'
import { createHttpError } from '@/service/http-error'
import { AppSourceType } from '@/service/share'
import { AudioPlayer } from '../audio'

const mockToastRequestError = vi.hoisted(() => vi.fn())
vi.mock('@/app/query-error-toast', () => ({ reportRequestError: mockToastRequestError }))

const mockTextToAudioStream = vi.hoisted(() => vi.fn())

vi.mock('@/service/share', () => ({
  AppSourceType: {
    webApp: 'webApp',
    installedApp: 'installedApp',
  },
  textToAudioStream: (...args: unknown[]) => mockTextToAudioStream(...args),
}))

type AudioEventName =
  | 'ended'
  | 'pause'
  | 'loadeddata'
  | 'play'
  | 'timeupdate'
  | 'canplay'
  | 'error'
  | 'sourceopen'
  | 'updateend'

type AudioEventListener = () => void

type ReaderResult = {
  value: Uint8Array | undefined
  done: boolean
}

type Reader = {
  read: () => Promise<ReaderResult>
}

type AudioResponse = {
  status: number
  headers: {
    get: (name: string) => string | null
  }
  body: {
    getReader: () => Reader
  }
}

class MockSourceBuffer {
  updating = false
  private listeners: Partial<Record<AudioEventName, AudioEventListener[]>> = {}

  addEventListener = vi.fn((event: AudioEventName, listener: AudioEventListener) => {
    const listeners = this.listeners[event] || []
    listeners.push(listener)
    this.listeners[event] = listeners
  })

  removeEventListener = vi.fn((event: AudioEventName, listener: AudioEventListener) => {
    this.listeners[event] = (this.listeners[event] || []).filter((item) => item !== listener)
  })

  appendBuffer = vi.fn((_buffer: ArrayBuffer) => undefined)
  abort = vi.fn(() => undefined)

  emit(event: AudioEventName) {
    const listeners = this.listeners[event] || []
    listeners.forEach((listener) => {
      listener()
    })
  }
}

class MockMediaSource {
  readyState: 'open' | 'closed' | 'ended' = 'closed'
  sourceBuffer = new MockSourceBuffer()
  private listeners: Partial<Record<AudioEventName, AudioEventListener[]>> = {}

  addEventListener = vi.fn((event: AudioEventName, listener: AudioEventListener) => {
    const listeners = this.listeners[event] || []
    listeners.push(listener)
    this.listeners[event] = listeners
  })

  removeEventListener = vi.fn((event: AudioEventName, listener: AudioEventListener) => {
    this.listeners[event] = (this.listeners[event] || []).filter((item) => item !== listener)
  })

  addSourceBuffer = vi.fn((_contentType: string) => this.sourceBuffer)
  endOfStream = vi.fn(() => undefined)

  emit(event: AudioEventName) {
    if (event === 'sourceopen') this.readyState = 'open'
    const listeners = this.listeners[event] || []
    listeners.forEach((listener) => {
      listener()
    })
  }
}

class MockAudio {
  src = ''
  load = vi.fn()
  removeAttribute(name: string) {
    if (name === 'src') this.src = ''
  }
  autoplay = false
  disableRemotePlayback = false
  controls = false
  paused = true
  ended = false
  private listeners: Partial<Record<AudioEventName, AudioEventListener[]>> = {}

  addEventListener = vi.fn((event: AudioEventName, listener: AudioEventListener) => {
    const listeners = this.listeners[event] || []
    listeners.push(listener)
    this.listeners[event] = listeners
  })

  removeEventListener = vi.fn((event: AudioEventName, listener: AudioEventListener) => {
    this.listeners[event] = (this.listeners[event] || []).filter((item) => item !== listener)
  })

  play = vi.fn(async () => {
    this.paused = false
  })

  pause = vi.fn(() => {
    this.paused = true
  })

  emit(event: AudioEventName) {
    const listeners = this.listeners[event] || []
    listeners.forEach((listener) => {
      listener()
    })
  }
}

class MockAudioContext {
  state: 'interrupted' | 'running' | 'suspended' = 'running'
  destination = {}
  connect = vi.fn(() => undefined)
  createMediaElementSource = vi.fn((_audio: MockAudio) => ({
    connect: this.connect,
  }))

  resume = vi.fn(async () => {
    this.state = 'running'
  })

  suspend = vi.fn(async () => {
    this.state = 'suspended'
  })

  close = vi.fn(async () => undefined)
}

const testState = {
  mediaSources: [] as MockMediaSource[],
  audios: [] as MockAudio[],
  audioContexts: [] as MockAudioContext[],
}

class MockMediaSourceCtor extends MockMediaSource {
  static isTypeSupported = vi.fn((_mimeType: string) => true)

  constructor() {
    super()
    testState.mediaSources.push(this)
  }
}

class MockAudioCtor extends MockAudio {
  constructor() {
    super()
    testState.audios.push(this)
  }
}

class MockAudioContextCtor extends MockAudioContext {
  constructor() {
    super()
    testState.audioContexts.push(this)
  }
}

const originalAudio = globalThis.Audio
const originalAudioContext = globalThis.AudioContext
const originalCreateObjectURL = globalThis.URL.createObjectURL
const originalRevokeObjectURL = globalThis.URL.revokeObjectURL
const originalMediaSource = window.MediaSource
const originalManagedMediaSource = window.ManagedMediaSource

const setMediaSourceSupport = (options: { mediaSource: boolean; managedMediaSource: boolean }) => {
  Object.defineProperty(window, 'MediaSource', {
    configurable: true,
    writable: true,
    value: options.mediaSource ? MockMediaSourceCtor : undefined,
  })
  Object.defineProperty(window, 'ManagedMediaSource', {
    configurable: true,
    writable: true,
    value: options.managedMediaSource ? MockMediaSourceCtor : undefined,
  })
}

const makeAudioResponse = (
  status: number,
  reads: ReaderResult[],
  contentType = 'audio/mpeg',
): AudioResponse => {
  const read = vi.fn<() => Promise<ReaderResult>>()
  reads.forEach((result) => {
    read.mockResolvedValueOnce(result)
  })

  return {
    status,
    headers: {
      get: (name: string) => (name.toLowerCase() === 'content-type' ? contentType : null),
    },
    body: {
      getReader: () => ({ read }),
    },
  }
}

describe('AudioPlayer', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockTextToAudioStream.mockReset()
    testState.mediaSources = []
    testState.audios = []
    testState.audioContexts = []
    MockMediaSourceCtor.isTypeSupported.mockReturnValue(true)

    Object.defineProperty(globalThis, 'Audio', {
      configurable: true,
      writable: true,
      value: MockAudioCtor,
    })
    Object.defineProperty(globalThis, 'AudioContext', {
      configurable: true,
      writable: true,
      value: MockAudioContextCtor,
    })
    Object.defineProperty(globalThis.URL, 'createObjectURL', {
      configurable: true,
      writable: true,
      value: vi.fn(() => 'blob:mock-url'),
    })
    Object.defineProperty(globalThis.URL, 'revokeObjectURL', {
      configurable: true,
      writable: true,
      value: vi.fn(),
    })

    setMediaSourceSupport({ mediaSource: true, managedMediaSource: false })
  })

  afterAll(() => {
    Object.defineProperty(globalThis, 'Audio', {
      configurable: true,
      writable: true,
      value: originalAudio,
    })
    Object.defineProperty(globalThis, 'AudioContext', {
      configurable: true,
      writable: true,
      value: originalAudioContext,
    })
    Object.defineProperty(globalThis.URL, 'createObjectURL', {
      configurable: true,
      writable: true,
      value: originalCreateObjectURL,
    })
    Object.defineProperty(globalThis.URL, 'revokeObjectURL', {
      configurable: true,
      writable: true,
      value: originalRevokeObjectURL,
    })
    Object.defineProperty(window, 'MediaSource', {
      configurable: true,
      writable: true,
      value: originalMediaSource,
    })
    Object.defineProperty(window, 'ManagedMediaSource', {
      configurable: true,
      writable: true,
      value: originalManagedMediaSource,
    })
  })

  describe('constructor behavior', () => {
    it('should initialize default MP3 streaming before the first play request', () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]

      expect(player.mediaSource).toBe(testState.mediaSources[0])
      expect(testState.mediaSources).toHaveLength(1)
      expect(MockMediaSourceCtor.isTypeSupported).toHaveBeenCalledWith('audio/mpeg')
      expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(1)
      expect(audio!.src).toBe('blob:mock-url')
      expect(audio!.autoplay).toBe(true)
      expect(audioContext!.createMediaElementSource).toHaveBeenCalledWith(audio)
      expect(audioContext!.connect).toHaveBeenCalledTimes(1)
    })

    it.each([false, true])(
      'uses managed media playback controls with native MediaSource=%s',
      (mediaSource) => {
        setMediaSourceSupport({ mediaSource, managedMediaSource: true })
        const player = new AudioPlayer('/text-to-audio', false, 'msg-1', 'hello', undefined, null)
        expect(player.audio).toMatchObject({ disableRemotePlayback: true, controls: true })
      },
    )
  })

  describe('event wiring', () => {
    it('should forward registered audio events to callback', () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]
      expect(player.audio).toBe(audio)

      audio!.emit('play')
      audio!.emit('ended')
      audio!.emit('error')
      audio!.emit('pause')
      audio!.emit('loadeddata')
      audio!.emit('timeupdate')
      audio!.emit('canplay')

      expect(callback.mock.calls).toEqual(
        ['play', 'ended', 'error', 'paused', 'loaded', 'timeupdate', 'canplay'].map((event) => [
          event,
        ]),
      )
    })

    it('replaces or clears the callback without accumulating event subscriptions', () => {
      const first = vi.fn()
      const second = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', undefined, first)
      const audio = testState.audios[0]!
      player.setCallback(second)
      player.setCallback(second)
      audio.emit('ended')
      expect(first).not.toHaveBeenCalled()
      expect(second).toHaveBeenCalledExactlyOnceWith('ended')
      player.setCallback(null)
      audio.emit('ended')
      expect(second).toHaveBeenCalledTimes(1)
      player.setCallback(second)
      player.destroy()
      second.mockClear()
      audio.emit('play')
      audio.emit('ended')
      expect(second).not.toHaveBeenCalled()
    })

    it('should initialize source buffer only once when sourceopen fires multiple times', async () => {
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', vi.fn())
      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const mediaSource = testState.mediaSources[0]

      mediaSource!.emit('sourceopen')
      mediaSource!.emit('sourceopen')

      expect(mediaSource!.addSourceBuffer).toHaveBeenCalledTimes(1)
      expect(player.sourceBuffer).toBe(mediaSource!.sourceBuffer)
    })
  })

  describe('playback control', () => {
    it('should request streaming audio when playAudio is called before loading', async () => {
      mockTextToAudioStream.mockResolvedValue(
        makeAudioResponse(200, [
          { value: new Uint8Array([4, 5]), done: false },
          { value: new Uint8Array([1, 2, 3]), done: true },
        ]),
      )

      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', vi.fn())
      player.playAudio()

      await waitFor(() => {
        expect(mockTextToAudioStream).toHaveBeenCalledTimes(1)
      })

      expect(mockTextToAudioStream).toHaveBeenCalledWith('/text-to-audio', AppSourceType.webApp, {
        message_id: 'msg-1',
        streaming: true,
        voice: 'en-US',
        text: 'hello',
      })
      expect(player.isLoadData).toBe(true)
    })

    it('should replace pending MP3 playback with WAV without reporting its abort', async () => {
      let rejectInitialPlay!: (reason: DOMException) => void
      let resolveWavPlay!: () => void
      mockTextToAudioStream.mockResolvedValue(
        makeAudioResponse(
          200,
          [
            { value: new Uint8Array([1, 2]), done: false },
            { value: new Uint8Array([3, 4]), done: true },
          ],
          'audio/wav; codecs=1',
        ),
      )
      vi.mocked(globalThis.URL.createObjectURL)
        .mockReturnValueOnce('blob:media-source')
        .mockReturnValueOnce('blob:wav')
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]
      audio!.play
        .mockImplementationOnce(
          () =>
            new Promise<void>((_resolve, reject) => {
              rejectInitialPlay = reject
            }),
        )
        .mockImplementationOnce(
          () =>
            new Promise<void>((resolve) => {
              resolveWavPlay = resolve
            }),
        )

      player.playAudio()

      expect(audio!.play).toHaveBeenCalledTimes(1)
      expect(mockTextToAudioStream).toHaveBeenCalledTimes(1)

      await waitFor(() => expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(2))
      expect(player.mediaSource).toBeNull()
      expect(testState.mediaSources).toHaveLength(1)
      expect(globalThis.URL.revokeObjectURL).toHaveBeenCalledWith('blob:media-source')
      const audioBlob = vi.mocked(globalThis.URL.createObjectURL).mock.calls[1]![0] as Blob
      expect(audioBlob).toMatchObject({ type: 'audio/wav', size: 4 })
      expect(new Uint8Array(await audioBlob.arrayBuffer())).toEqual(new Uint8Array([1, 2, 3, 4]))
      expect(audio!.play).toHaveBeenCalledTimes(2)

      rejectInitialPlay(new DOMException('Playback aborted', 'AbortError'))
      await Promise.resolve()
      await Promise.resolve()

      expect(callback).not.toHaveBeenCalledWith('error')
      player.playAudio()
      expect(audio!.play).toHaveBeenCalledTimes(2)

      resolveWavPlay()
      await waitFor(() => expect(callback).toHaveBeenCalledWith('play'))
      audio!.emit('ended')

      expect(callback.mock.calls.map(([event]) => event)).toEqual(['play', 'ended'])
      expect(mockTextToAudioStream).toHaveBeenCalledTimes(1)
    })

    it('reports a rejected speech request before emitting the error callback', async () => {
      MockMediaSourceCtor.isTypeSupported.mockReturnValue(false)
      const callback = vi.fn()
      const error = createHttpError(
        { status: 400, statusText: '', headers: new Headers() },
        { message: 'TTS provider quota exhausted' },
      )
      mockTextToAudioStream.mockRejectedValue(error)

      const player = new AudioPlayer('/text-to-audio', false, 'msg-3', 'hi', undefined, callback)
      player.playAudio()

      await waitFor(() => expect(callback).toHaveBeenCalledWith('error'))
      expect(mockToastRequestError).toHaveBeenCalledExactlyOnceWith(error)
      expect(player.isLoadData).toBe(false)
    })

    it('ends loading without playing a missing reply and retries when speech is available', async () => {
      MockMediaSourceCtor.isTypeSupported.mockReturnValue(false)
      const callback = vi.fn()
      mockTextToAudioStream
        .mockResolvedValueOnce(null)
        .mockResolvedValueOnce(
          makeAudioResponse(200, [{ value: new Uint8Array([1, 2]), done: true }]),
        )
      const player = new AudioPlayer('/text-to-audio', true, 'msg-2', 'world', undefined, callback)
      player.playAudio()
      await waitFor(() => expect(callback).toHaveBeenCalledWith('ended'))
      expect(player.isLoadData).toBe(false)
      expect(callback).not.toHaveBeenCalledWith('error')
      expect(mockToastRequestError).not.toHaveBeenCalled()
      expect(globalThis.URL.createObjectURL).not.toHaveBeenCalled()
      expect(testState.audios[0]!.play).not.toHaveBeenCalled()

      player.playAudio()
      await waitFor(() => expect(testState.audios[0]!.play).toHaveBeenCalledOnce())
      expect(mockTextToAudioStream).toHaveBeenCalledTimes(2)
    })

    it('should emit error callback and reset load flag when stream response status is not 200', async () => {
      MockMediaSourceCtor.isTypeSupported.mockReturnValue(false)
      const callback = vi.fn()
      mockTextToAudioStream.mockResolvedValue(
        makeAudioResponse(500, [{ value: new Uint8Array([1]), done: true }]),
      )

      const player = new AudioPlayer('/text-to-audio', false, 'msg-2', 'world', undefined, callback)
      player.playAudio()

      await waitFor(() => {
        expect(callback).toHaveBeenCalledWith('error')
      })
      expect(player.isLoadData).toBe(false)
      expect(globalThis.URL.createObjectURL).not.toHaveBeenCalled()
      expect(testState.audios[0]!.play).not.toHaveBeenCalled()
    })

    it('should play a complete MP3 blob when MediaSource does not support audio/mpeg', async () => {
      MockMediaSourceCtor.isTypeSupported.mockReturnValue(false)
      const callback = vi.fn()
      mockTextToAudioStream.mockResolvedValue(
        makeAudioResponse(200, [
          { value: new Uint8Array([1, 2]), done: false },
          { value: new Uint8Array([3, 4]), done: true },
        ]),
      )

      const player = new AudioPlayer('/text-to-audio', false, 'msg-1', 'hello', undefined, callback)
      const audio = testState.audios[0]

      player.playAudio()

      await waitFor(() => expect(audio!.play).toHaveBeenCalledTimes(1))
      expect(player.mediaSource).toBeNull()
      expect(player.cacheBuffers).toHaveLength(0)
      expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(1)
      const audioBlob = vi.mocked(globalThis.URL.createObjectURL).mock.calls[0]![0] as Blob
      expect(audioBlob).toBeInstanceOf(Blob)
      expect(audioBlob).toMatchObject({ type: 'audio/mpeg', size: 4 })
      expect(new Uint8Array(await audioBlob.arrayBuffer())).toEqual(new Uint8Array([1, 2, 3, 4]))
      expect(audio!.src).toBe('blob:mock-url')
      expect(callback).toHaveBeenCalledWith('play')
    })

    it('should wait for the complete MP3 before retrying playback without MediaSource', async () => {
      MockMediaSourceCtor.isTypeSupported.mockReturnValue(false)
      let resolveResponse!: (response: AudioResponse) => void
      mockTextToAudioStream.mockImplementationOnce(
        () =>
          new Promise<AudioResponse>((resolve) => {
            resolveResponse = resolve
          }),
      )

      const player = new AudioPlayer('/text-to-audio', false, 'msg-1', 'hello', undefined, vi.fn())
      const audio = testState.audios[0]

      player.playAudio()
      player.playAudio()

      expect(audio!.play).not.toHaveBeenCalled()

      resolveResponse(makeAudioResponse(200, [{ value: new Uint8Array([1, 2]), done: true }]))
      await waitFor(() => expect(audio!.play).toHaveBeenCalledTimes(1))
    })

    it.each(['suspended', 'interrupted'] as const)(
      'should resume and play immediately when playAudio is called in %s loaded state',
      async (audioContextState) => {
        const callback = vi.fn()
        const player = new AudioPlayer(
          '/text-to-audio',
          false,
          'msg-1',
          'hello',
          undefined,
          callback,
        )
        await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
        const audio = testState.audios[0]
        const audioContext = testState.audioContexts[0]

        player.isLoadData = true
        audioContext!.state = audioContextState
        player.playAudio()

        await waitFor(() => {
          expect(audioContext!.resume).toHaveBeenCalledTimes(1)
          expect(audio!.play).toHaveBeenCalledTimes(1)
          expect(callback).toHaveBeenCalledWith('play')
        })
      },
    )

    it('should request media playback before a suspended audio context finishes resuming', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', false, 'msg-1', 'hello', undefined, callback)
      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]
      let resolveResume!: () => void

      player.isLoadData = true
      audioContext!.state = 'suspended'
      audioContext!.resume.mockImplementationOnce(
        () =>
          new Promise<void>((resolve) => {
            resolveResume = () => {
              audioContext!.state = 'running'
              resolve()
            }
          }),
      )

      player.playAudio()

      expect(audioContext!.resume).toHaveBeenCalledTimes(1)
      expect(audio!.play).toHaveBeenCalledTimes(1)
      expect(callback).not.toHaveBeenCalledWith('play')

      resolveResume()
      await waitFor(() => expect(callback).toHaveBeenCalledWith('play'))
    })

    it.each(['suspended', 'interrupted'] as const)(
      'should resume a %s audio context when the media element is still playing',
      async (audioContextState) => {
        const callback = vi.fn()
        const player = new AudioPlayer(
          '/text-to-audio',
          false,
          'msg-1',
          'hello',
          undefined,
          callback,
        )
        await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
        const audio = testState.audios[0]
        const audioContext = testState.audioContexts[0]

        player.isLoadData = true
        audio!.paused = false
        audioContext!.state = audioContextState
        player.playAudio()

        await waitFor(() => {
          expect(audioContext!.resume).toHaveBeenCalledTimes(1)
          expect(callback).toHaveBeenCalledWith('play')
        })
        expect(audio!.play).not.toHaveBeenCalled()
      },
    )

    it('should report an error when the audio context remains interrupted and allow retry', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', false, 'msg-1', 'hello', undefined, callback)
      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]

      player.isLoadData = true
      audio!.paused = false
      audioContext!.state = 'suspended'
      audioContext!.resume.mockImplementationOnce(async () => {
        audioContext!.state = 'interrupted'
      })
      player.playAudio()

      await waitFor(() => expect(callback).toHaveBeenCalledWith('error'))
      expect(callback).not.toHaveBeenCalledWith('play')

      audioContext!.resume.mockImplementationOnce(async () => {
        audioContext!.state = 'running'
      })
      player.playAudio()

      await waitFor(() => expect(callback).toHaveBeenCalledWith('play'))
      expect(audioContext!.resume).toHaveBeenCalledTimes(2)
      expect(audio!.play).not.toHaveBeenCalled()
    })

    it('should play ended audio when data is already loaded', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', false, 'msg-1', 'hello', undefined, callback)
      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]

      player.isLoadData = true
      audioContext!.state = 'running'
      audio!.ended = true
      player.playAudio()

      await waitFor(() => {
        expect(audio!.play).toHaveBeenCalledTimes(1)
        expect(callback).toHaveBeenCalledWith('play')
      })
    })

    it('should report loaded audio that is already playing without replaying it', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', false, 'msg-1', 'hello', undefined, callback)
      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]

      player.isLoadData = true
      audioContext!.state = 'running'
      audio!.paused = false
      audio!.ended = false
      player.playAudio()

      expect(audio!.play).not.toHaveBeenCalled()
      expect(callback).toHaveBeenCalledWith('play')
    })

    it('should emit error callback when stream request throws', async () => {
      const callback = vi.fn()
      mockTextToAudioStream.mockRejectedValue(new Error('network failed'))
      const player = new AudioPlayer('/text-to-audio', false, 'msg-2', 'world', undefined, callback)

      player.playAudio()

      await waitFor(() => {
        expect(callback).toHaveBeenCalledWith('error')
      })
      expect(player.isLoadData).toBe(false)
    })

    it('should discard partial HTTP audio before a successful retry', async () => {
      MockMediaSourceCtor.isTypeSupported.mockReturnValueOnce(true).mockReturnValue(false)
      const callback = vi.fn()
      const failedReader = {
        read: vi
          .fn()
          .mockResolvedValueOnce({ value: new Uint8Array([1, 2]), done: false })
          .mockRejectedValueOnce(new Error('stream lost')),
      }
      mockTextToAudioStream
        .mockResolvedValueOnce({
          status: 200,
          headers: { get: () => 'audio/mpeg' },
          body: { getReader: () => failedReader },
        })
        .mockResolvedValueOnce(
          makeAudioResponse(200, [{ value: new Uint8Array([3, 4]), done: true }]),
        )
      const player = new AudioPlayer('/text-to-audio', false, 'msg-2', 'world', undefined, callback)
      const audio = testState.audios[0]

      player.playAudio()

      await waitFor(() => expect(callback).toHaveBeenCalledWith('error'))
      expect(player.cacheBuffers).toHaveLength(0)
      expect(player.mediaSource).toBeNull()
      expect(audio!.src).toBe('')
      expect(globalThis.URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock-url')

      audio!.paused = true
      player.playAudio()

      await waitFor(() => expect(audio!.play).toHaveBeenCalledTimes(2))
      expect(mockTextToAudioStream).toHaveBeenCalledTimes(2)
      expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(2)
      const audioBlob = vi.mocked(globalThis.URL.createObjectURL).mock.calls[1]![0] as Blob
      expect(audioBlob).toMatchObject({ type: 'audio/mpeg', size: 2 })
      expect(new Uint8Array(await audioBlob.arrayBuffer())).toEqual(new Uint8Array([3, 4]))
    })

    it('should ignore a pending HTTP response after destroy', async () => {
      let resolveResponse!: (response: AudioResponse) => void
      const getReader = vi.fn()
      const callback = vi.fn()
      mockTextToAudioStream.mockImplementationOnce(
        () =>
          new Promise<AudioResponse>((resolve) => {
            resolveResponse = resolve
          }),
      )
      const player = new AudioPlayer('/text-to-audio', false, 'msg-2', 'world', undefined, callback)

      player.playAudio()
      player.destroy()
      callback.mockClear()
      resolveResponse({
        status: 200,
        headers: { get: () => 'audio/wav' },
        body: { getReader },
      })
      await Promise.resolve()
      await Promise.resolve()

      expect(getReader).not.toHaveBeenCalled()
      expect(testState.mediaSources).toHaveLength(1)
      expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(1)
      expect(callback).not.toHaveBeenCalled()
    })

    it('should call pause flow and notify paused event when pauseAudio is invoked', () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]

      player.pauseAudio()

      expect(callback).toHaveBeenCalledWith('paused')
      expect(audio!.pause).toHaveBeenCalledTimes(1)
      expect(audioContext!.suspend).toHaveBeenCalledTimes(1)
    })
  })

  describe('message and direct-audio helpers', () => {
    it('uses the updated message ID in the next audio request', async () => {
      mockTextToAudioStream.mockResolvedValue(
        makeAudioResponse(200, [{ value: undefined, done: true }]),
      )
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', null)
      player.resetMsgId('msg-2')
      player.playAudio()
      await waitFor(() =>
        expect(mockTextToAudioStream).toHaveBeenCalledWith('/text-to-audio', AppSourceType.webApp, {
          message_id: 'msg-2',
          streaming: true,
          voice: 'en-US',
          text: 'hello',
        }),
      )
    })

    it('should end stream without playback when playAudioWithAudio receives empty content', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const mediaSource = testState.mediaSources[0]

      await player.playAudioWithAudio('', true)

      expect(player.isLoadData).toBe(false)
      expect(player.cacheBuffers).toHaveLength(1)
      expect(mediaSource!.endOfStream).not.toHaveBeenCalled()

      mediaSource!.emit('sourceopen')
      expect(mediaSource!.endOfStream).not.toHaveBeenCalled()
      mediaSource!.sourceBuffer.emit('updateend')

      expect(mediaSource!.endOfStream).toHaveBeenCalledTimes(1)
      expect(callback).not.toHaveBeenCalledWith('play')
    })

    it('should decode base64 and start playback when playAudioWithAudio is called with playable content', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]
      const audioBase64 = Buffer.from('hello').toString('base64')

      audio!.paused = true
      audioContext!.state = 'suspended'
      await player.playAudioWithAudio(audioBase64, true, 'audio/mpeg')
      const mediaSource = testState.mediaSources[0]
      mediaSource!.emit('sourceopen')

      expect(player.isLoadData).toBe(true)
      expect(player.cacheBuffers).toHaveLength(0)
      expect(mediaSource!.sourceBuffer.appendBuffer).toHaveBeenCalledTimes(1)
      const appendedAudioData = mediaSource!.sourceBuffer.appendBuffer.mock.calls[0]![0]
      expect(new Uint8Array(appendedAudioData)).toEqual(new TextEncoder().encode('hello'))
      await waitFor(() => {
        expect(audioContext!.resume).toHaveBeenCalledTimes(1)
        expect(audio!.play).toHaveBeenCalledTimes(1)
        expect(callback).toHaveBeenCalledWith('play')
      })
    })

    it('should skip playback when playAudioWithAudio is called with play=false', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]

      await player.playAudioWithAudio(Buffer.from('hello').toString('base64'), false, 'audio/mpeg')

      expect(player.isLoadData).toBe(false)
      expect(audioContext!.resume).not.toHaveBeenCalled()
      expect(audio!.play).not.toHaveBeenCalled()
      expect(callback).not.toHaveBeenCalledWith('play')
    })

    it('should combine automatic TTS chunks into a playable MP3 blob without MediaSource', async () => {
      MockMediaSourceCtor.isTypeSupported.mockReturnValue(false)
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]

      await player.playAudioWithAudio(Buffer.from([1, 2]).toString('base64'), true)
      await player.playAudioWithAudio(Buffer.from([3, 4]).toString('base64'), true)

      expect(audio!.play).not.toHaveBeenCalled()
      expect(player.cacheBuffers).toHaveLength(2)

      await player.playAudioWithAudio('', false)

      await waitFor(() => expect(audio!.play).toHaveBeenCalledTimes(1))
      expect(player.cacheBuffers).toHaveLength(0)
      expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(1)
      const audioBlob = vi.mocked(globalThis.URL.createObjectURL).mock.calls[0]![0] as Blob
      expect(audioBlob).toMatchObject({ type: 'audio/mpeg', size: 4 })
      expect(new Uint8Array(await audioBlob.arrayBuffer())).toEqual(new Uint8Array([1, 2, 3, 4]))
      expect(audio!.src).toBe('blob:mock-url')
      expect(callback).toHaveBeenCalledWith('play')
    })

    it('should combine automatic WAV TTS chunks into one playable blob', async () => {
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', vi.fn())
      const audio = testState.audios[0]

      await player.playAudioWithAudio(Buffer.from([1, 2]).toString('base64'), true, 'audio/wav')
      await player.playAudioWithAudio(Buffer.from([3, 4]).toString('base64'), true, 'audio/wav')

      expect(audio!.play).not.toHaveBeenCalled()
      await player.playAudioWithAudio('', false)

      await waitFor(() => expect(audio!.play).toHaveBeenCalledTimes(1))
      expect(player.mediaSource).toBeNull()
      expect(testState.mediaSources).toHaveLength(1)
      expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(2)
      const audioBlob = vi.mocked(globalThis.URL.createObjectURL).mock.calls[1]![0] as Blob
      expect(audioBlob).toMatchObject({ type: 'audio/wav', size: 4 })
      expect(new Uint8Array(await audioBlob.arrayBuffer())).toEqual(new Uint8Array([1, 2, 3, 4]))
    })

    it('should resume the audio context when WAV playback is requested while buffering', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]

      await player.playAudioWithAudio(Buffer.from([1, 2]).toString('base64'), true, 'audio/wav')
      audioContext!.state = 'suspended'
      player.playAudio()

      expect(audioContext!.resume).toHaveBeenCalledTimes(1)
      expect(audio!.play).not.toHaveBeenCalled()

      audio!.play.mockRejectedValueOnce(new DOMException('Not allowed', 'NotAllowedError'))
      await player.playAudioWithAudio('', false)

      await waitFor(() => expect(callback).toHaveBeenCalledWith('error'))
    })

    it('should not start fallback playback after it is paused while buffering', async () => {
      MockMediaSourceCtor.isTypeSupported.mockReturnValue(false)
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', vi.fn())
      const audio = testState.audios[0]

      await player.playAudioWithAudio(Buffer.from([1, 2]).toString('base64'), true)
      player.pauseAudio()
      await player.playAudioWithAudio('', false)

      expect(audio!.autoplay).toBe(false)
      expect(audio!.play).not.toHaveBeenCalled()
      expect(audio!.src).toBe('blob:mock-url')
    })

    it('should fall back to a complete MP3 when addSourceBuffer throws', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      await player.playAudioWithAudio(Buffer.from([1, 2]).toString('base64'), true, 'audio/mpeg')
      const mediaSource = testState.mediaSources[0]
      const audio = testState.audios[0]
      mediaSource!.addSourceBuffer.mockImplementationOnce(() => {
        throw new DOMException('Unsupported type', 'NotSupportedError')
      })

      mediaSource!.emit('sourceopen')
      await player.playAudioWithAudio('', false)

      await waitFor(() => expect(audio!.play).toHaveBeenCalledTimes(1))
      expect(player.mediaSource).toBeNull()
      expect(audio!.autoplay).toBe(false)
      expect(globalThis.URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock-url')
      expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(2)
    })

    it('should complete buffered fallback when addSourceBuffer throws after stream end', async () => {
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', vi.fn())
      await player.playAudioWithAudio(Buffer.from([1, 2]).toString('base64'), true, 'audio/mpeg')
      const mediaSource = testState.mediaSources[0]
      const audio = testState.audios[0]
      mediaSource!.addSourceBuffer.mockImplementationOnce(() => {
        throw new DOMException('Unsupported type', 'NotSupportedError')
      })
      await waitFor(() => expect(audio!.play).toHaveBeenCalledTimes(1))
      await player.playAudioWithAudio('', false)
      audio!.paused = true

      mediaSource!.emit('sourceopen')

      await waitFor(() => expect(audio!.play).toHaveBeenCalledTimes(2))
      expect(player.mediaSource).toBeNull()
      expect(player.cacheBuffers).toHaveLength(0)
      expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(2)
      const audioBlob = vi.mocked(globalThis.URL.createObjectURL).mock.calls[1]![0] as Blob
      expect(audioBlob).toMatchObject({ type: 'audio/mpeg', size: 2 })
      expect(new Uint8Array(await audioBlob.arrayBuffer())).toEqual(new Uint8Array([1, 2]))
    })

    it('should play immediately for ended audio in playAudioWithAudio', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]

      audio!.paused = false
      audio!.ended = true
      await player.playAudioWithAudio(Buffer.from('hello').toString('base64'), true, 'audio/mpeg')

      expect(audio!.play).toHaveBeenCalledTimes(1)
      await waitFor(() => expect(callback).toHaveBeenCalledWith('play'))
    })

    it('should not replay while the media element is already playing', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      const audio = testState.audios[0]

      audio!.paused = false
      audio!.ended = false
      await player.playAudioWithAudio(Buffer.from('hello').toString('base64'), true, 'audio/mpeg')

      expect(audio!.play).not.toHaveBeenCalled()
      expect(callback).not.toHaveBeenCalledWith('play')
    })

    it('should report a play failure and retry without requesting audio again', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const audio = testState.audios[0]
      const mediaSource = testState.mediaSources[0]
      mockTextToAudioStream.mockResolvedValue(
        makeAudioResponse(200, [{ value: undefined, done: true }]),
      )
      audio!.play.mockRejectedValueOnce(new DOMException('Playback aborted', 'AbortError'))

      mediaSource!.emit('sourceopen')
      player.playAudio()

      await waitFor(() => expect(callback).toHaveBeenCalledWith('error'))
      expect(callback).not.toHaveBeenCalledWith('play')
      expect(player.isLoadData).toBe(true)

      audio!.play.mockImplementationOnce(async () => {
        audio!.paused = false
      })
      player.playAudio()

      await waitFor(() => expect(callback).toHaveBeenCalledWith('play'))

      expect(audio!.play).toHaveBeenCalledTimes(2)
      expect(mockTextToAudioStream).toHaveBeenCalledTimes(1)
    })

    it('should report a resume failure and allow playback to be retried', async () => {
      const callback = vi.fn()
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', callback)
      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]
      const mediaSource = testState.mediaSources[0]
      mockTextToAudioStream.mockResolvedValue(
        makeAudioResponse(200, [{ value: undefined, done: true }]),
      )
      audioContext!.state = 'suspended'
      audioContext!.resume.mockRejectedValueOnce(new DOMException('Not allowed', 'NotAllowedError'))

      mediaSource!.emit('sourceopen')
      player.playAudio()

      await waitFor(() => expect(callback).toHaveBeenCalledWith('error'))
      expect(audio!.play).toHaveBeenCalledTimes(1)
      expect(player.isLoadData).toBe(true)

      audioContext!.resume.mockImplementationOnce(async () => {
        audioContext!.state = 'running'
      })
      player.playAudio()

      await waitFor(() => expect(callback).toHaveBeenCalledWith('play'))

      expect(audioContext!.resume).toHaveBeenCalledTimes(2)
      expect(audio!.play).toHaveBeenCalledTimes(1)
      expect(mockTextToAudioStream).toHaveBeenCalledTimes(1)
    })
  })

  describe('MSE buffering', () => {
    it('should preserve a chunk received before sourceopen', async () => {
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', null)

      await player.playAudioWithAudio(
        Buffer.from([1, 2, 3]).toString('base64'),
        false,
        'audio/mpeg',
      )
      const mediaSource = testState.mediaSources[0]

      expect(player.cacheBuffers).toHaveLength(1)
      expect(mediaSource!.sourceBuffer.appendBuffer).not.toHaveBeenCalled()

      mediaSource!.emit('sourceopen')

      expect(mediaSource!.sourceBuffer.appendBuffer).toHaveBeenCalledTimes(1)
      expect(new Uint8Array(mediaSource!.sourceBuffer.appendBuffer.mock.calls[0]![0])).toEqual(
        new Uint8Array([1, 2, 3]),
      )
      expect(player.cacheBuffers).toHaveLength(0)
    })

    it('should append queued chunks in order after updateend', async () => {
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', null)

      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const mediaSource = testState.mediaSources[0]
      mediaSource!.emit('sourceopen')
      mediaSource!.sourceBuffer.updating = true
      await player.playAudioWithAudio(Buffer.from([2]).toString('base64'), false, 'audio/mpeg')
      await player.playAudioWithAudio(Buffer.from([3]).toString('base64'), false, 'audio/mpeg')

      mediaSource!.sourceBuffer.updating = false
      mediaSource!.sourceBuffer.emit('updateend')
      mediaSource!.sourceBuffer.emit('updateend')

      expect(
        mediaSource!.sourceBuffer.appendBuffer.mock.calls.map(
          ([buffer]) => new Uint8Array(buffer)[0],
        ),
      ).toEqual([1, 2, 3])
    })

    it('should end MediaSource only after every queued chunk is appended', async () => {
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', null)

      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      await player.playAudioWithAudio(Buffer.from([2]).toString('base64'), false, 'audio/mpeg')
      await player.playAudioWithAudio('', false)
      const mediaSource = testState.mediaSources[0]

      mediaSource!.emit('sourceopen')
      expect(mediaSource!.endOfStream).not.toHaveBeenCalled()

      mediaSource!.sourceBuffer.emit('updateend')
      expect(mediaSource!.endOfStream).not.toHaveBeenCalled()

      mediaSource!.sourceBuffer.emit('updateend')
      expect(mediaSource!.endOfStream).toHaveBeenCalledTimes(1)
    })

    it('should release resources and stop pending buffering after destroy', async () => {
      const player = new AudioPlayer('/text-to-audio', true, 'msg-1', 'hello', 'en-US', null)
      await player.playAudioWithAudio(Buffer.from([1]).toString('base64'), false, 'audio/mpeg')
      const mediaSource = testState.mediaSources[0]
      const audio = testState.audios[0]
      const audioContext = testState.audioContexts[0]

      player.destroy()
      await player.playAudioWithAudio(Buffer.from([2]).toString('base64'), false, 'audio/mpeg')
      mediaSource!.emit('sourceopen')
      mediaSource!.sourceBuffer.emit('updateend')
      await Promise.resolve()

      expect(testState.mediaSources).toHaveLength(1)
      expect(globalThis.URL.createObjectURL).toHaveBeenCalledTimes(1)
      expect(mediaSource!.addSourceBuffer).not.toHaveBeenCalled()
      expect(mediaSource!.sourceBuffer.appendBuffer).not.toHaveBeenCalled()
      expect(audio!.pause).toHaveBeenCalledTimes(1)
      expect(audioContext!.close).toHaveBeenCalledTimes(1)
      expect(globalThis.URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock-url')
    })
  })
})
