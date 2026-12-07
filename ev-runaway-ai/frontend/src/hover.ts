// Tiny store for the component the user is hovering (battery inspection)
import { useSyncExternalStore } from 'react'
let value: string | null = null
const subs = new Set<() => void>()
export const setHover = (v: string | null) => {
  if (v === value) return
  value = v
  subs.forEach((f) => f())
}
export const useHover = () =>
  useSyncExternalStore(
    (f) => (subs.add(f), () => subs.delete(f)),
    () => value,
  )
