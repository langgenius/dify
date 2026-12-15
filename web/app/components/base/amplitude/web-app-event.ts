import { useSyncExternalStore } from 'react'

export type WebAppEventProperties = {
  webapp_run: {
    app_mode: string
  }
  end_user_to_builder_cta: {
    entry_point: 'web_app' | 'personal_apps'
    has_workspace: boolean
  }
  end_user_auth_preflight: {
    action: 'shown' | 'connect_clicked' | 'start_app_clicked'
    app_id: string
    app_mode: string
  }
}

export type WebAppEventName = keyof WebAppEventProperties

export type WebAppEventTracker = <EventName extends WebAppEventName>(
  eventName: EventName,
  properties: WebAppEventProperties[EventName],
) => void | Promise<void>

let activeTracker: WebAppEventTracker | null = null
const trackerListeners = new Set<() => void>()

function subscribeToTracker(listener: () => void) {
  trackerListeners.add(listener)
  return () => trackerListeners.delete(listener)
}

function getTrackerReady() {
  return activeTracker !== null
}

const getServerTrackerReady = () => false

export function useWebAppEventTrackerReady() {
  return useSyncExternalStore(subscribeToTracker, getTrackerReady, getServerTrackerReady)
}

export function registerWebAppEventTracker(tracker: WebAppEventTracker) {
  activeTracker = tracker
  trackerListeners.forEach((listener) => listener())

  return () => {
    if (activeTracker !== tracker) return
    activeTracker = null
    trackerListeners.forEach((listener) => listener())
  }
}

export function trackWebAppEvent<EventName extends WebAppEventName>(
  eventName: EventName,
  properties: WebAppEventProperties[EventName],
) {
  void activeTracker?.(eventName, properties)
}
