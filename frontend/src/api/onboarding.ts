import { api } from './client'

export interface SampleLibrary {
  id: string
  name: string
  document_count: number
  question_count: number
}

export interface OnboardingStatus {
  onboarded: boolean
  models_ready: boolean
  library_ready: boolean
  waiting: boolean
  role: 'admin' | 'member'
  sample: SampleLibrary | null
}

export function onboardingStatus() {
  return api<OnboardingStatus>('/api/v1/onboarding')
}

export function finishOnboarding() {
  return api<OnboardingStatus>('/api/v1/onboarding/finish', 'POST', {})
}

export function importSample() {
  return api<SampleLibrary>('/api/v1/sample/import', 'POST', {})
}

export function deleteSample() {
  return api<null>('/api/v1/sample', 'DELETE')
}
