import { createContext, useCallback, useContext, useMemo, useState, type PropsWithChildren } from 'react'

/**
 * Presentation-only seasonal treatment. This never changes backend data,
 * authorization, mock/prod boundaries, or advertising workflow behavior.
 */
export type Season = 'default' | 'christmas'

interface SeasonalThemeContextValue {
  season: Season
  setSeason: (season: Season) => void
  toggleSeason: () => void
}

const fallback: SeasonalThemeContextValue = {
  season: 'christmas',
  setSeason: () => {},
  toggleSeason: () => {},
}

const SeasonalThemeContext = createContext<SeasonalThemeContextValue>(fallback)

export function SeasonalThemeProvider({ children }: PropsWithChildren) {
  const [season, setSeason] = useState<Season>('christmas')
  const toggleSeason = useCallback(() => {
    setSeason((previous) => previous === 'default' ? 'christmas' : 'default')
  }, [])
  const value = useMemo(() => ({ season, setSeason, toggleSeason }), [season, toggleSeason])
  return <SeasonalThemeContext.Provider value={value}>{children}</SeasonalThemeContext.Provider>
}

export function useSeasonalTheme() {
  return useContext(SeasonalThemeContext)
}
