// @vitest-environment node

import {
  cursorAt,
  demoCommentPosition,
  demoDuration,
  demoMessages,
  markerAt,
  replyAuthorAt,
  samViewingAt,
  typedLengthAt,
  typingMessageAt,
  visibleMessagesAt,
} from '../playback-script'

const [alexAsk, samReply] = demoMessages

describe('playback script', () => {
  it('places a new comment, types it, then turns it into a thread', () => {
    expect(markerAt(0)).toBeUndefined()
    expect(markerAt(1.2)).toBe('composing')
    expect(typingMessageAt(1.2)).toBeUndefined()
    expect(typingMessageAt(2.8)).toBe('alexAsk')
    expect(markerAt(alexAsk!.at)).toBe('thread')
    expect(typingMessageAt(alexAsk!.at)).toBeUndefined()
    expect(visibleMessagesAt(alexAsk!.at)).toBe(1)
  })

  it('types whole characters of the message being typed and none of the others', () => {
    const [from, to] = alexAsk!.typing
    const middle = (from + to) / 2
    expect(typedLengthAt(from, 'alexAsk', 20)).toBe(0)
    expect(typedLengthAt(middle, 'alexAsk', 20)).toBe(10)
    expect(typedLengthAt(middle + 0.001, 'alexAsk', 20)).toBe(10)
    expect(typedLengthAt(middle, 'samReply', 20)).toBe(0)
  })

  it('types each reply in the reply bar before it is sent', () => {
    expect(typingMessageAt(samReply!.typing[0])).toBe('samReply')
    expect(replyAuthorAt(samReply!.typing[0])).toBe('sam')
    expect(visibleMessagesAt(samReply!.typing[0])).toBe(1)
    expect(visibleMessagesAt(samReply!.at)).toBe(2)
    expect(visibleMessagesAt(demoDuration)).toBe(3)
  })

  it('moves the typing collaborator to the reply bar', () => {
    expect(cursorAt('sam', 12, false)).toMatchObject({ from: 'reply', to: 'reply' })
  })

  it('shows Sam on the nodes being changed', () => {
    expect(samViewingAt(6)).toBe('checkOrder')
    expect(samViewingAt(9)).toBe('generateReply')
    expect(samViewingAt(11)).toBeUndefined()
  })

  it('jumps cursors to their destination under reduced motion', () => {
    expect(cursorAt('alex', 0.5, false).progress).toBeLessThan(1)
    expect(cursorAt('alex', 0.5, true)).toMatchObject({ to: demoCommentPosition, progress: 1 })
  })
})
