export type UserRole = 'user' | 'admin' | 'owner'
export type UserPlan = 'free' | 'creator' | 'pro' | 'unlimited'

export interface Profile {
  id: string
  full_name: string | null
  avatar_url: string | null
  role: UserRole
  plan: UserPlan
  credits_balance: number
  is_active: boolean
  created_at: string
  updated_at: string
}
