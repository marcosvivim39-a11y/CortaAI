import { supabase } from '../lib/supabase'

export async function getCreditsBalance() {
  const { data: auth } = await supabase.auth.getUser()
  if (!auth.user) throw new Error('Usuário não autenticado.')

  const { data, error } = await supabase
    .from('profiles')
    .select('credits_balance, role, plan')
    .eq('id', auth.user.id)
    .single()

  if (error) throw error

  return {
    balance: Number(data.credits_balance || 0),
    unlimited: data.role === 'owner' || data.plan === 'unlimited',
    role: data.role,
    plan: data.plan,
  }
}

export async function spendCredits(amount: number, description: string) {
  const { data, error } = await supabase.rpc('spend_credits', {
    p_amount: Math.max(0, Math.floor(amount)),
    p_description: description,
  })

  if (error) throw error
  return data
}
