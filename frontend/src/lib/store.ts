export const ROUTINE_KEY = "rt_routine";

export function rememberRoutine(id: number) {
  if (typeof window !== "undefined") window.localStorage.setItem(ROUTINE_KEY, String(id));
}
