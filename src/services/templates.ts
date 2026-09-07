import { supabase } from '../lib/supabase'
import type { EditorTemplateRow, EditorTemplateSettings } from '../types/project'

async function currentUserId() {
  const { data, error } = await supabase.auth.getUser()
  if (error) throw error
  if (!data.user) throw new Error('Sessão expirada. Entre novamente.')
  return data.user.id
}

export async function getEditorTemplates() {
  const { data, error } = await supabase
    .from('editor_templates')
    .select('id,user_id,name,settings,created_at,updated_at')
    .order('updated_at', { ascending: false })

  if (error) throw error
  return (data || []) as EditorTemplateRow[]
}

export async function createEditorTemplate(name: string, settings: EditorTemplateSettings) {
  const userId = await currentUserId()
  const cleanName = name.trim().slice(0, 60)
  if (!cleanName) throw new Error('Digite um nome para o template.')

  const { data, error } = await supabase
    .from('editor_templates')
    .insert({ user_id: userId, name: cleanName, settings })
    .select('id,user_id,name,settings,created_at,updated_at')
    .single()

  if (error) throw error
  return data as EditorTemplateRow
}

export async function deleteEditorTemplate(templateId: string) {
  const { error } = await supabase.from('editor_templates').delete().eq('id', templateId)
  if (error) throw error
}
