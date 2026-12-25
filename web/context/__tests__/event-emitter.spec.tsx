import type { EventEmitterValue } from '../event-emitter'
import { act, render, screen } from '@testing-library/react'
import { useEffect } from 'react'
import {
  EventEmitter,
  useEventEmitterContextContext,
  useEventEmitterSubscription,
} from '../event-emitter'
import { EventEmitterContextProvider } from '../event-emitter-provider'

describe('EventEmitter', () => {
  it('delivers emitted events to multiple subscribers in subscription order', () => {
    const emitter = new EventEmitter<EventEmitterValue>()
    const received: string[] = []

    const Subscriber = ({ name }: { name: string }) => {
      emitter.useSubscription((val) => {
        received.push(`${name}:${typeof val === 'string' ? val : val.type}`)
      })
      return null
    }

    render(
      <>
        <Subscriber name="first" />
        <Subscriber name="second" />
      </>,
    )

    const { emit } = emitter
    act(() => {
      emit('alpha')
      emit({ type: 'beta', payload: 42 })
    })

    expect(received).toEqual(['first:alpha', 'second:alpha', 'first:beta', 'second:beta'])
  })

  it('invokes the latest callback closure without re-subscribing', () => {
    const emitter = new EventEmitter<string>()
    const calls: string[] = []

    const FirstSubscriber = ({ version }: { version: number }) => {
      emitter.useSubscription((val) => {
        calls.push(`first-v${version}:${val}`)
      })
      return null
    }

    const SecondSubscriber = () => {
      emitter.useSubscription((val) => {
        calls.push(`second:${val}`)
      })
      return null
    }

    const { rerender } = render(
      <>
        <FirstSubscriber version={1} />
        <SecondSubscriber />
      </>,
    )

    act(() => {
      emitter.emit('event-1')
    })

    rerender(
      <>
        <FirstSubscriber version={2} />
        <SecondSubscriber />
      </>,
    )

    act(() => {
      emitter.emit('event-2')
    })

    // FirstSubscriber stays before SecondSubscriber in Set order (no re-subscription),
    // while using the updated version=2 closure via useEffectEvent.
    expect(calls).toEqual([
      'first-v1:event-1',
      'second:event-1',
      'first-v2:event-2',
      'second:event-2',
    ])
  })

  it('unsubscribes cleanly on unmount and stops firing for unmounted subscribers', () => {
    const emitter = new EventEmitter<string>()
    const onFirst = vi.fn()
    const onSecond = vi.fn()

    const Subscriber = ({ onEvent }: { onEvent: (val: string) => void }) => {
      emitter.useSubscription(onEvent)
      return null
    }

    const { rerender } = render(
      <>
        <Subscriber onEvent={onFirst} />
        <Subscriber onEvent={onSecond} />
      </>,
    )

    act(() => {
      emitter.emit('before-unmount')
    })

    rerender(<Subscriber onEvent={onSecond} />)

    act(() => {
      emitter.emit('after-unmount')
    })

    expect(onFirst).toHaveBeenCalledTimes(1)
    expect(onFirst).toHaveBeenCalledWith('before-unmount')
    expect(onSecond).toHaveBeenCalledTimes(2)
    expect(onSecond).toHaveBeenNthCalledWith(1, 'before-unmount')
    expect(onSecond).toHaveBeenNthCalledWith(2, 'after-unmount')
  })

  it('switches subscriptions when the emitter instance changes', () => {
    const emitterA = new EventEmitter<string>()
    const emitterB = new EventEmitter<string>()
    const onEvent = vi.fn()

    const Subscriber = ({ emitter }: { emitter: EventEmitter<string> }) => {
      emitter.useSubscription(onEvent)
      return null
    }

    const { rerender } = render(<Subscriber emitter={emitterA} />)

    act(() => {
      emitterA.emit('from-a-1')
    })

    rerender(<Subscriber emitter={emitterB} />)

    act(() => {
      emitterA.emit('from-a-2')
      emitterB.emit('from-b-1')
    })

    expect(onEvent).toHaveBeenCalledTimes(2)
    expect(onEvent).toHaveBeenNthCalledWith(1, 'from-a-1')
    expect(onEvent).toHaveBeenNthCalledWith(2, 'from-b-1')
  })

  it('does not deliver an in-flight event to a subscriber added during emit', () => {
    const emitter = new EventEmitter<string>()
    const lateCalls: string[] = []
    let unsubscribeLate: (() => void) | undefined

    const unsubscribeFirst = emitter.subscribe(() => {
      if (!unsubscribeLate) {
        unsubscribeLate = emitter.subscribe((val) => {
          lateCalls.push(val)
        })
      }
    })

    emitter.emit('first')
    emitter.emit('second')

    unsubscribeFirst()
    unsubscribeLate?.()

    expect(lateCalls).toEqual(['second'])
  })
})

describe('useEventEmitterSubscription', () => {
  it('subscribes safely with and without an EventEmitterContextProvider', () => {
    const received: EventEmitterValue[] = []
    let capturedEmitter: EventEmitter<EventEmitterValue> | null = null

    const Subscriber = () => {
      const { eventEmitter } = useEventEmitterContextContext()
      useEffect(() => {
        capturedEmitter = eventEmitter
      }, [eventEmitter])
      useEventEmitterSubscription((val) => {
        received.push(val)
      })
      return null
    }

    const { unmount } = render(<Subscriber />)
    expect(capturedEmitter).toBeNull()
    unmount()

    render(
      <EventEmitterContextProvider>
        <Subscriber />
      </EventEmitterContextProvider>,
    )

    expect(capturedEmitter).toBeInstanceOf(EventEmitter)
    act(() => {
      capturedEmitter?.emit('hello')
    })
    expect(received).toEqual(['hello'])
  })
})

describe('EventEmitterContextProvider', () => {
  it('provides a stable eventEmitter instance and context value across re-renders', () => {
    const observedContexts: ReturnType<typeof useEventEmitterContextContext>[] = []
    const received: EventEmitterValue[] = []

    const Probe = ({ label }: { label: string }) => {
      const ctx = useEventEmitterContextContext()
      useEffect(() => {
        observedContexts.push(ctx)
      }, [ctx, label])

      ctx.eventEmitter?.useSubscription((val) => {
        received.push(val)
      })

      return <div>{label}</div>
    }

    const { rerender } = render(
      <EventEmitterContextProvider>
        <Probe label="initial" />
      </EventEmitterContextProvider>,
    )

    rerender(
      <EventEmitterContextProvider>
        <Probe label="updated" />
      </EventEmitterContextProvider>,
    )

    expect(screen.getByText('updated')).toBeInTheDocument()
    expect(observedContexts).toHaveLength(2)
    expect(observedContexts[0]?.eventEmitter).toBeInstanceOf(EventEmitter)
    expect(observedContexts[1]).toBe(observedContexts[0])
    expect(observedContexts[1]?.eventEmitter).toBe(observedContexts[0]?.eventEmitter)

    act(() => {
      observedContexts[0]?.eventEmitter?.emit({ type: 'ping', payload: 'ok' })
    })

    expect(received).toEqual([{ type: 'ping', payload: 'ok' }])
  })
})
