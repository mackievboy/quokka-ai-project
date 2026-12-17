import type { NavigatorScreenParams } from '@react-navigation/native'

export type CustomerTabParamList = {
  CustomerHome: undefined
  CustomerMap: undefined
  CustomerSearchTab: undefined
  CustomerFavorites: undefined
  CustomerProfile: undefined
}

export type OwnerTabParamList = {
  OwnerDashboard: undefined
  OwnerTruck: undefined
  OwnerMenu: undefined
  OwnerAds: undefined
}

export type RootStackParamList = {
  SessionBootstrap: undefined
  Splash: undefined
  Onboarding: undefined
  CustomerTabs: NavigatorScreenParams<CustomerTabParamList> | undefined
  CustomerSearch: { initialCategory?: string; initialQuery?: string } | undefined
  PublicReadPreview: undefined
  TruckDetail: { truckId: string }
  CustomerInfo: { page: 'notifications' | 'notification-settings' | 'guide' | 'support' | 'app-info' | 'privacy' | 'terms' }
  AccountSettings: undefined
  PublicLanding: { truckId?: string; adId?: string; invalid?: boolean } | undefined
  OwnerLogin: { intent?: 'profile' | 'owner-application' | 'rc2-review' } | undefined
  OwnerRegistration: undefined
  OwnerApplicationStatus: undefined
  OwnerTabs: NavigatorScreenParams<OwnerTabParamList> | undefined
  OwnerSchedule: undefined
  OwnerAdCreator: undefined
  OwnerAdReview: { draft: import('../hooks/useAppState').AdvertisementDraft }
  OwnerAdGenerating: { draft: import('../hooks/useAppState').AdvertisementDraft; attempt?: number }
  BackendAdReview: { backendSelection: BackendAdSelection }
  BackendAdJob:
    | { backendSelection: BackendAdSelection; storeId?: undefined; storeName?: undefined; existingJob?: undefined }
    | { backendSelection?: undefined; storeId: string; storeName: string; existingJob: import('../api/ownerAdJobs').OwnerAdJob }
  BackendAdHistory: { initialStoreId?: string } | undefined
  BackendStoreManagement: { initialStoreId?: string } | undefined
  BackendMenuManagement: { initialStoreId?: string } | undefined
  BackendScheduleManagement: { initialStoreId?: string } | undefined
  OwnerAdResult: { draft: import('../hooks/useAppState').AdvertisementDraft; failed?: boolean; existingAdId?: string }
  OwnerArchiveReview: undefined
  OwnerRc2ResultReview: undefined
  SecretChristmasEvent: undefined
  OwnerAdDetail: { adId: string }
  OwnerProfileSettings: undefined
  UIStateGallery: undefined
  TrukuGallery: undefined
  TrukuHomeConcept: undefined
  ChristmasAssetGallery: undefined
  AdminDashboard: undefined
  AdminApplications: undefined
  AdminApplicationDetail: { applicationId: string }
  AdminAdReviews: undefined
  AdminAdReviewDetail: { reviewId: string }
}

export interface BackendAdSelection {
  storeId: string
  storeName: string
  input: import('../api/ownerAdJobs').OwnerAdJobCreateInput
  key: string
}
