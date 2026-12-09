/**
 * Distributes `Omit` across union members so discriminated-union invariants survive.
 */
export type DistributiveOmit<T, K extends PropertyKey> = T extends unknown ? Omit<T, K> : never
