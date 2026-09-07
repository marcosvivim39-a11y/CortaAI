export type ThemePreference = 'system' | 'light' | 'dark'

const STORAGE_KEY = 'cortaai-theme'

export function getThemePreference(): ThemePreference {
  const value = window.localStorage.getItem(STORAGE_KEY)
  return value === 'light' || value === 'dark' || value === 'system' ? value : 'system'
}

export function resolveTheme(preference: ThemePreference): 'light' | 'dark' {
  if (preference === 'light' || preference === 'dark') return preference
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function applyTheme(preference: ThemePreference) {
  const resolved = resolveTheme(preference)
  document.documentElement.dataset.themePreference = preference
  document.documentElement.dataset.theme = resolved
  document.documentElement.style.colorScheme = resolved
}

export function saveThemePreference(preference: ThemePreference) {
  window.localStorage.setItem(STORAGE_KEY, preference)
  applyTheme(preference)
}
