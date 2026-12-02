/**
 * Distributes `Omit` across union members so discriminated-union invariants survive.
 */
export type DistributiveOmit<T, K extends PropertyKey> = T extends unknown ? Omit<T, K> : never

/**
 * Distributes `Pick` across union members so discriminated-union invariants survive.
 */
export type DistributivePick<T, K extends keyof T> = T extends unknown ? Pick<T, K> : never
