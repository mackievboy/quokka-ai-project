import type { PublicLocation, PublicStoreListItem } from '../../api/publicReadModels.ts'

export type MappablePublicStore = PublicStoreListItem & {
  displayLocation: PublicLocation & { latitude: number; longitude: number }
}

export function hasMappablePublicLocation(store: PublicStoreListItem): store is MappablePublicStore {
  const location = store.displayLocation
  return location !== null
    && Number.isFinite(location.latitude)
    && Number.isFinite(location.longitude)
}
